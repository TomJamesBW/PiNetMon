"""Wi-Fi heat map survey: repeated scans at each point, saved as JSON with an offline viewer.

The unit cannot know where it is, so each point is either numbered in walk order or
assigned to a grid cell chosen on the unit. heatmap.html (copied to the drive root with
every save) places the points on a grid over an optional floor plan and interpolates
the signal between them.
"""
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .. import __version__
from .. import reports as R
from . import wifi as W

SCHEMA = "pinetmon.wifisurvey"
SURVEY_DIR = Path("PiNetMon") / "surveys"
VIEWER = Path(__file__).resolve().parents[1] / "assets" / "heatmap.html"
VIEWER_NAME = "heatmap.html"
MAX_SURVEY_BYTES = 4 * 1024 * 1024
MAX_EMBEDDED_BYTES = 25 * 1024 * 1024
MAX_POINTS = 400
MAX_GRID = 26                       # rows are lettered A-Z (viewer limit)
MAX_ROWS, MAX_COLS = 12, 16          # largest grid that stays tappable on the unit
SAMPLE_CHOICES = (1, 2, 3, 5)
ORDERS = ("rows", "snake")
AUTOSAVE = Path("/var/lib/netmon/survey-autosave.json")
READING_KEYS = ("bssid", "ssid", "freq", "channel", "band", "security", "std", "width")


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- grid helpers
def cell_label(cell):
    """[row, col] (0-based) -> "B3"; None -> ""."""
    if not cell:
        return ""
    return f"{chr(ord('A') + cell[0])}{cell[1] + 1}"


def parse_grid(text):
    """'4x6', '4 x 6', '4×6' -> (4, 6); blank -> None. Raises ValueError otherwise."""
    text = (text or "").strip().lower().replace("×", "x").replace("*", "x")
    if not text:
        return None
    m = re.fullmatch(r"(\d{1,2})\s*x\s*(\d{1,2})", text)
    if not m:
        raise ValueError("Enter rows x columns, for example 4x6")
    rows, cols = int(m.group(1)), int(m.group(2))
    if not (1 <= rows <= MAX_ROWS and 1 <= cols <= MAX_COLS) or rows * cols < 2:
        raise ValueError(f"Use up to {MAX_ROWS} rows and {MAX_COLS} columns")
    return rows, cols


def walk_cells(rows, cols, order="rows"):
    """Cells in walking order: row by row, or snake (alternate rows reversed)."""
    out = []
    for r in range(rows):
        cs = range(cols)
        if order == "snake" and r % 2:
            cs = reversed(range(cols))
        out.extend([r, c] for c in cs)
    return out


def next_cell(survey, after=None):
    """The next cell in walk order that has no reading yet, starting after `after`."""
    grid = survey.get("grid")
    if not grid:
        return None
    cells = walk_cells(grid["rows"], grid["cols"], survey.get("order", "rows"))
    done = {tuple(p["cell"]) for p in survey["points"] if p.get("cell")}
    start = cells.index(list(after)) + 1 if after and list(after) in cells else 0
    for cell in cells[start:] + cells[:start]:
        if tuple(cell) not in done:
            return cell
    return None


# --------------------------------------------------------------------------- measuring
def aggregate(scans):
    """Average several scans into one reading per BSSID (signal in dBm)."""
    seen = {}
    for bss in scans:
        for b in bss:
            if b.get("signal") is None or not b.get("bssid"):
                continue
            r = seen.setdefault(b["bssid"], dict({k: b.get(k) for k in READING_KEYS},
                                                  _sig=[]))
            r["_sig"].append(float(b["signal"]))
            if b.get("ssid") and not r.get("ssid"):
                r["ssid"] = b["ssid"]
    out = []
    for r in seen.values():
        sig = r.pop("_sig")
        r["signal"] = round(sum(sig) / len(sig), 1)
        r["signal_min"] = min(sig)
        r["signal_max"] = max(sig)
        r["seen"] = len(sig)
        out.append(r)
    out.sort(key=lambda r: -r["signal"])
    return out


def measure(job, iface, samples, scan=None, link=None, pause=0.5):
    """Scan `samples` times and return a point (without number or cell)."""
    scan = scan or (lambda: W.scan(iface, flush=True))
    link = link or (lambda: W.link(iface))
    scans, errors = [], []
    job.progress = (0, samples)
    for i in range(samples):
        if getattr(job, "cancel", False):
            raise InterruptedError("Survey point cancelled")
        bss, err = scan()
        if err and not bss:
            errors.append(err)
        else:
            scans.append(bss)
        job.progress = (i + 1, samples)
        if pause and i + 1 < samples:
            time.sleep(pause)
    if not scans:
        raise OSError("Wi-Fi scan failed: " + (errors[-1] if errors else "no results"))
    connected = None
    try:
        lk = link() or {}
        if lk.get("connected"):
            connected = {k: lk.get(k) for k in ("bssid", "ssid", "signal", "freq", "tx_rate")}
    except OSError:
        pass
    return dict(at=utc_now(), scans=len(scans), connected=connected,
                readings=aggregate(scans))


# --------------------------------------------------------------------------- survey model
def new_survey(name, device_name, iface, samples=3, grid=None, order="rows", adapter=None):
    if samples not in SAMPLE_CHOICES:
        raise ValueError("Unsupported samples per point")
    if order not in ORDERS:
        raise ValueError("Unsupported walk order")
    return dict(schema=SCHEMA, schema_version=1, id=uuid.uuid4().hex,
                name=" ".join(str(name or "").split())[:60] or "Wi-Fi survey",
                device_name=device_name or "", app_version=__version__,
                created_at=utc_now(), updated_at=utc_now(),
                adapter=dict(adapter, iface=iface) if adapter else dict(iface=iface),
                samples_per_point=samples, order=order,
                grid=dict(rows=grid[0], cols=grid[1]) if grid else None, points=[])


def add_point(survey, point, cell=None):
    if len(survey["points"]) >= MAX_POINTS:
        raise ValueError(f"A survey holds up to {MAX_POINTS} points")
    # Numbers follow the order readings were taken, even when a cell is re-recorded.
    n = max([p["n"] for p in survey["points"]], default=0) + 1
    if cell is not None:
        survey["points"] = [p for p in survey["points"] if p.get("cell") != list(cell)]
    point = dict(point, n=n, cell=list(cell) if cell is not None else None)
    survey["points"].append(point)
    survey["updated_at"] = utc_now()
    return point


def remove_last(survey):
    if survey["points"]:
        survey["points"].pop()
        survey["updated_at"] = utc_now()


def ssids(survey):
    """Network names seen anywhere in the survey, strongest first."""
    best = {}
    for p in survey["points"]:
        for r in p["readings"]:
            if r.get("ssid"):
                best[r["ssid"]] = max(best.get(r["ssid"], -200), r["signal"])
    return sorted(best, key=lambda s: -best[s])


def best_signal(point, ssid=None):
    """Strongest averaged signal at a point, for one SSID or for any network."""
    values = [r["signal"] for r in point["readings"] if ssid is None or r.get("ssid") == ssid]
    return max(values) if values else None


def scan_gap_note(adapter):
    """One line when the scanning adapter could not hear some 5 GHz channels, else ''."""
    blocked = W.blocked_channels(adapter, "5 GHz")
    if not blocked:
        return ""
    country = (adapter or {}).get("country") or "?"
    why = "radio firmware skips them" if adapter.get("unscannable_reason") == "firmware" \
        else f"country {country}"
    return (f"{adapter.get('iface', 'Adapter')} cannot scan 5 GHz ch "
            f"{W.channel_ranges(blocked)} ({why}): APs there will be missed")


def validate_survey(survey):
    if not isinstance(survey, dict) or survey.get("schema") != SCHEMA or \
            survey.get("schema_version") != 1:
        raise ValueError("Unsupported PiNetMon survey format")
    if not re.fullmatch(r"[0-9a-f]{32}", str(survey.get("id", ""))):
        raise ValueError("Survey ID is invalid")
    if not isinstance(survey.get("points"), list) or len(survey["points"]) > MAX_POINTS:
        raise ValueError("Survey points are invalid")
    grid = survey.get("grid")
    if grid is not None and not (isinstance(grid, dict) and
                                 1 <= int(grid.get("rows", 0)) <= MAX_GRID and
                                 1 <= int(grid.get("cols", 0)) <= MAX_GRID):
        raise ValueError("Survey grid is invalid")
    for p in survey["points"]:
        if not isinstance(p.get("readings"), list) or type(p.get("n")) is not int:
            raise ValueError("Survey point is invalid")
    return survey


# --------------------------------------------------------------------------- storage
def _filename(survey):
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", survey["name"]).strip("-")[:45] or "Survey"
    stamp = re.sub(r"[^0-9TZ]", "", survey["created_at"])
    return f"{stamp}_{name}_{survey['id']}.json"


def load_surveys(root):
    directory = R._inside(root, SURVEY_DIR)
    surveys, warnings, used = [], [], 0
    if not directory.exists():
        return surveys, warnings
    for path in sorted(directory.glob("*.json"), reverse=True):
        try:
            if path.is_symlink() or path.stat().st_size > MAX_SURVEY_BYTES:
                raise ValueError("symlink or file exceeds 4 MB")
            data = path.read_bytes()
            if used + len(data) > MAX_EMBEDDED_BYTES:
                warnings.append("Viewer snapshot limit reached. Open the other JSON files directly.")
                break
            surveys.append(validate_survey(json.loads(data)))
            used += len(data)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            warnings.append(path.name + ": " + str(error))
    return surveys, warnings


def refresh_viewer(root):
    """Write heatmap.html at the drive root with every survey on the drive embedded."""
    root = Path(root)
    if not root.is_dir():
        raise OSError("Storage is not available")
    surveys, warnings = load_surveys(root)
    payload = json.dumps(dict(viewer_version=1, surveys=surveys, warnings=warnings),
                         ensure_ascii=True, separators=(",", ":"),
                         allow_nan=False).replace("<", "\\u003c")
    document = VIEWER.read_text().replace("__PINETMON_SURVEYS__", payload).encode("utf-8")
    target = R._inside(root, Path(VIEWER_NAME))
    if target.is_symlink() or not target.exists() or target.read_bytes() != document:
        R._atomic(target, document)
    return target


def save_survey(root, survey):
    """Write (or replace) the survey's JSON, then refresh heatmap.html beside it."""
    validate_survey(survey)
    data = json.dumps(survey, ensure_ascii=True, indent=1, allow_nan=False).encode("utf-8")
    if len(data) > MAX_SURVEY_BYTES:
        raise ValueError("Survey exceeds 4 MB")
    directory = R._inside(root, SURVEY_DIR)
    existing = [p for p in directory.glob("*_" + survey["id"] + ".json")] if directory.exists() else []
    if any(p.is_symlink() for p in existing) or len(existing) > 1:
        raise ValueError("Conflicting survey ID on this drive")
    path = existing[0] if existing else R._inside(root, SURVEY_DIR / _filename(survey))
    R._atomic(path, data)
    viewer = refresh_viewer(root)
    return path, viewer


def local_root():
    root = R.LOCAL_ROOT
    try:
        root.mkdir(parents=True, exist_ok=True)
    except PermissionError:
        root = Path.home() / ".local/share/netmon/report-library"
        root.mkdir(parents=True, exist_ok=True)
    return root


def save_to_destination(survey, destination):
    if destination.get("kind") == "usb":
        with R.usb_volume(destination) as root:
            path, viewer = save_survey(root, survey)
            return str(path), str(viewer)
    if destination.get("kind") != "local":
        raise ValueError("Select where to save the survey")
    path, viewer = save_survey(local_root(), survey)
    return str(path), str(viewer)


def has_surveys(root):
    try:
        directory = R._inside(root, SURVEY_DIR)
        return directory.is_dir() and any(directory.glob("*.json"))
    except OSError:
        return False


# --------------------------------------------------------------------------- autosave
def autosave_path():
    try:
        AUTOSAVE.parent.mkdir(parents=True, exist_ok=True)
        return AUTOSAVE
    except PermissionError:
        path = Path.home() / ".local/share/netmon/survey-autosave.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


def autosave(survey, path=None):
    """Keep the survey in progress safe across a crash or an app restart."""
    R._atomic(path or autosave_path(), json.dumps(survey, separators=(",", ":")).encode())


def load_autosave(path=None):
    try:
        survey = validate_survey(json.loads(Path(path or autosave_path()).read_text()))
        return survey if survey["points"] else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def clear_autosave(path=None):
    try:
        Path(path or autosave_path()).unlink()
    except OSError:
        pass
