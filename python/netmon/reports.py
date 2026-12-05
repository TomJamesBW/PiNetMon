"""Versioned JSON reports and a portable, self-contained offline USB reader."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import uuid

from . import __version__, netutil as N
from .storage import USB_IO_LOCK, EJECTED_PATHS

SCHEMA = "pinetmon.report"
READER_VERSION = 1
STATUSES = {"pass", "fail", "warning", "unknown", "skipped", "cancelled"}
MAX_REPORT_BYTES = 2 * 1024 * 1024
MAX_EMBEDDED_BYTES = 25 * 1024 * 1024
MAX_EMBEDDED_REPORTS = 500
TEMPLATE = Path(__file__).with_name("assets") / "reportreader.html"
LOCAL_ROOT = Path("/var/lib/netmon/report-library")
REPORT_DIR = Path("PiNetMon") / "reports"
PRIVATE_MOUNTS = Path("/run/netmon/report-usb")


def validate_report(report):
    if not isinstance(report, dict) or report.get("schema") != SCHEMA or type(report.get("schema_version")) is not int or report.get("schema_version") != 1:
        raise ValueError("Unsupported PiNetMon report format")
    for key in ("id", "site", "outlet", "started_at", "finished_at"):
        if not isinstance(report.get(key), str):
            raise ValueError("Missing report field: " + key)
    if not re.fullmatch(r"[a-f0-9]{32}", report["id"]):
        raise ValueError("Invalid report ID")
    for key in ("started_at", "finished_at"):
        if datetime.fromisoformat(report[key].replace("Z", "+00:00")).tzinfo is None:
            raise ValueError("Report timestamps require a timezone")
    if report.get("status") not in STATUSES or not isinstance(report.get("checks"), list):
        raise ValueError("Invalid report results")
    if not isinstance(report.get("device"), dict) or not isinstance(report.get("adapter"), dict):
        raise ValueError("Invalid device or adapter details")
    if not isinstance(report["adapter"].get("name"), str):
        raise ValueError("Missing adapter name")
    for key in ("profile", "notes", "technician", "local_timezone"):
        if not isinstance(report.get(key,""), str):
            raise ValueError("Invalid report field: " + key)
    for check in report["checks"]:
        if not isinstance(check, dict) or check.get("status") not in STATUSES or not isinstance(check.get("name"), str) or "value" not in check:
            raise ValueError("Invalid report check")
        for key in ("detail", "evidence"):
            if not isinstance(check.get(key,""), str):
                raise ValueError("Invalid check " + key)
    json.dumps(report, allow_nan=False)
    pending=[report]
    while pending:
        item=pending.pop()
        if isinstance(item,dict):
            if any(str(key).lower() in ("password","wifi_password","psk","passphrase","secret") for key in item):
                raise ValueError("Credential fields are not permitted in reports")
            pending.extend(item.values())
        elif isinstance(item,list):
            pending.extend(item)
    return report


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_report(site, outlet, device_name, adapter, profile, notes="", technician=""):
    return dict(schema=SCHEMA, schema_version=1, id=uuid.uuid4().hex, site=site, outlet=outlet,
                started_at=utc_now(), finished_at=utc_now(), duration_seconds=0, status="unknown",
                clock_synchronised=None, local_timezone=str(datetime.now().astimezone().tzinfo),
                device=dict(name=device_name or "PiNetMon", version=__version__),
                adapter=dict(adapter), profile=profile, notes=notes, technician=technician, checks=[])


def _inside(root, relative):
    root = Path(root).resolve()
    path = root / relative
    if not path.resolve().is_relative_to(root):
        raise OSError("Report path points outside the selected storage")
    return path


def _atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(prefix=".pinetmon-", dir=path.parent)
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def load_reports(root):
    directory = _inside(root, REPORT_DIR)
    reports, warnings, used = [], [], 0
    if not directory.exists():
        return reports, warnings
    # UUID-based exports sort by timestamp prefix; show the newest library first.
    for path in sorted(directory.glob("*.json"), reverse=True):
        try:
            if path.is_symlink() or path.stat().st_size > MAX_REPORT_BYTES:
                raise ValueError("symlink or file exceeds 2 MB")
            data = path.read_bytes()
            report = validate_report(json.loads(data))
            if len(reports) >= MAX_EMBEDDED_REPORTS or used + len(data) > MAX_EMBEDDED_BYTES:
                warnings.append("Reader snapshot limit reached. Open JSON files or the reports folder to read more.")
                break
            reports.append(report)
            used += len(data)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            warnings.append(path.name + ": " + str(error))
    return reports, warnings


def refresh_reader(root):
    """Refresh only reportreader.html; leave original JSON reports untouched."""
    root = Path(root)
    if not root.is_dir():
        raise OSError("Storage is not available")
    reports, warnings = load_reports(root)
    payload = json.dumps(dict(reader_version=READER_VERSION, reports=reports, warnings=warnings),
                         ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    document = TEMPLATE.read_text().replace("__PINETMON_DATA__", payload).encode("utf-8")
    target = _inside(root, Path("reportreader.html"))
    if target.is_symlink() or not target.exists() or target.read_bytes() != document:
        _atomic(target, document)
    return target


class ReaderUpdateError(OSError):
    def __init__(self, path, error):
        self.saved_path = str(path)
        super().__init__("JSON saved; reader refresh failed: " + str(error))


def save_report(root, report):
    validate_report(report)
    data = json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False).encode("utf-8")
    if len(data) > MAX_REPORT_BYTES:
        raise ValueError("Report exceeds 2 MB")
    site = re.sub(r"[^A-Za-z0-9_-]+", "-", report["site"]).strip("-")[:45] or "Site"
    outlet = re.sub(r"[^A-Za-z0-9_-]+", "-", report["outlet"]).strip("-")[:35] or "Outlet"
    stamp = re.sub(r"[^0-9TZ]", "", report["started_at"])
    path = _inside(root, REPORT_DIR / (stamp + "_" + site + "_" + outlet + "_" + report["id"] + ".json"))
    existing = list(path.parent.glob("*_" + report["id"] + ".json"))
    if existing:
        path = existing[0]
        if path.is_symlink() or len(existing) > 1:
            raise ValueError("Conflicting report ID in this library")
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("A different report already has this ID")
    else:
        _atomic(path, data)
    try:
        refresh_reader(root)
    except (OSError, ValueError) as error:
        raise ReaderUpdateError(path, error) from error
    return path


@contextmanager
def usb_volume(part):
    """Use an existing mount, or mount privately and unmount only our own mount."""
    from .tools import capture as C
    with USB_IO_LOCK:
        current = next((p for p in C.usb_partitions() if p["path"] == part["path"] and
                        p.get("label") == part.get("label") and p["fstype"] == part["fstype"]), None)
        if not current:
            raise OSError("Selected USB drive is no longer available")
        existing_mount = current.get("mountpoint")
        owned_mount = bool(existing_mount and str(existing_mount).startswith(str(PRIVATE_MOUNTS) + os.sep))
        if existing_mount and not owned_mount:
            yield Path(current["mountpoint"])
            return
        mount = Path(existing_mount) if owned_mount else PRIVATE_MOUNTS / Path(part["path"]).name
        if not owned_mount:
            mount.mkdir(parents=True, exist_ok=True)
            if os.path.ismount(mount):
                raise OSError("Report mount is already in use")
            opts = "nodev,nosuid,noexec"
            rc, output = N.sh(["mount", "-o", opts, part["path"], str(mount)], 10)
            if rc:
                raise OSError("USB mount failed: " + output.strip()[-150:])
        try:
            yield mount
        finally:
            rc, output = N.sh(["umount", str(mount)], 10)
            if rc:
                raise OSError("USB is still mounted; use Eject before removal: " + output.strip()[-100:])


def save_to_destination(report, destination):
    if destination.get("kind") == "usb":
        with usb_volume(destination) as root:
            return str(save_report(root, report))
    if destination.get("kind") != "local":
        raise ValueError("Select a report destination")
    root = LOCAL_ROOT
    try:
        root.mkdir(parents=True, exist_ok=True)
    except PermissionError:
        root = Path.home() / ".local/share/netmon/report-library"
        root.mkdir(parents=True, exist_ok=True)
    directory = _inside(root, REPORT_DIR)
    if directory.exists() and sum(p.stat().st_size for p in directory.glob("*.json") if not p.is_symlink()) >= 100 * 1024 * 1024:
        raise OSError("Local report library reached 100 MB. Copy/archive reports or choose USB.")
    return str(save_report(root, report))


class USBReaderWatcher(threading.Thread):
    """Install/refresh the reader once per insertion; retry failed writes later."""
    def __init__(self):
        super().__init__(daemon=True)
        self.stopped = threading.Event()
        self.seen = set()

    def poll(self):
        with USB_IO_LOCK:
            self._poll()

    def _poll(self):
        from .tools import capture as C
        parts = C.usb_partitions()
        EJECTED_PATHS.intersection_update(p["path"] for p in parts)
        present = {(p["path"], p.get("label", ""), p.get("size", 0)) for p in parts}
        self.seen.intersection_update(present)
        for part in parts:
            key = (part["path"], part.get("label", ""), part.get("size", 0))
            if key in self.seen or part["path"] in EJECTED_PATHS or part.get("mountpoint") == C.MOUNT_POINT:
                continue  # Do not maintain a drive currently owned by packet capture.
            if part["fstype"] not in ("vfat", "exfat", "ntfs", "ext2", "ext3", "ext4"):
                continue
            try:
                with usb_volume(part) as root:
                    refresh_reader(root)
                    # Keep heatmap.html current on drives that already hold Wi-Fi surveys.
                    from .tools import heatmap as HM
                    if HM.has_surveys(root):
                        HM.refresh_viewer(root)
                    # ...and capturereader.html on drives that hold packet captures.
                    from .tools import capreader as CR
                    if CR.has_captures(root):
                        CR.refresh_reader(root)
                self.seen.add(key)
            except (OSError, ValueError) as error:
                print("netmon: USB reader update:", error, flush=True)

    def run(self):
        while not self.stopped.is_set():
            try:
                self.poll()
            except Exception as error:
                print("netmon: USB reader watcher:", error, flush=True)
            self.stopped.wait(5)

    def stop(self):
        self.stopped.set()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare an offline PiNetMon report reader")
    parser.add_argument("directory", help="existing report-library or mounted USB directory")
    args = parser.parse_args(argv)
    print(refresh_reader(args.directory))


if __name__ == "__main__":
    main()
