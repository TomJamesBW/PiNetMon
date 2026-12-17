"""Colours, category accents and font loading.

The interface uses Barlow Semi Condensed (bundled, SIL OFL) for all proportional text: its
narrow, signage-derived letterforms fit more of an IP address or switch name across a
480 px panel while staying legible at arm's length. RAW evidence stays in DejaVu Sans Mono.
Symbols that Barlow does not contain are drawn as native line glyphs (see icons.py) or,
failing that, borrowed from DejaVu Sans, so labels never show missing-glyph boxes.
"""
import os
import pygame

# --- palette ---------------------------------------------------------------------------
# Graphite ground with flat surfaces: SPI panels band gradients and blur nothing well.
BG = (23, 26, 30)
HEADER = (23, 26, 30)
PANEL = (37, 41, 47)
PANEL2 = (50, 55, 63)
LOG_BG = (15, 17, 20)
BORDER = (64, 70, 80)
FG = (236, 238, 240)
DIM = (162, 170, 180)
FAINT = (112, 120, 131)
ACCENT = (112, 172, 240)       # neutral information blue (cards, highlights)
ACCENT_DK = (40, 62, 92)
GOOD = (84, 204, 132)
WARN = (242, 184, 56)
BAD = (238, 88, 78)
HEAD = (138, 186, 240)
WHITE = (255, 255, 255)
INK_ON_ACCENT = (24, 22, 20)   # text on filled accent buttons

# --- categories: T568B pair colours -----------------------------------------------------
ORANGE = (240, 140, 40)
GREEN = (86, 196, 112)
BLUE = (78, 148, 236)
BROWN = (198, 150, 104)
VIOLET = (164, 128, 232)        # Cloud: the four pair colours are taken
CATEGORIES = {"link": ORANGE, "tests": GREEN, "cloud": VIOLET, "discover": BLUE, "device": BROWN}
SCREEN_CATEGORY = {
    "AutoTestScreen": "link", "AutoTestResultsScreen": "link", "ProfileImportScreen": "link", "PortInfoScreen": "link",
    "CableScreen": "link", "DhcpScreen": "link", "DuplicateScreen": "link",
    "ConnectivityScreen": "link", "BlinkScreen": "link",
    "PingScreen": "tests", "TraceScreen": "tests", "DnsScreen": "tests",
    "SpeedScreen": "tests", "MtuScreen": "tests", "PortSpoofScreen": "tests",
    "NetScanScreen": "discover", "PortScanScreen": "discover", "CaptureScreen": "discover",
    "WolScreen": "device", "WifiScreen": "discover", "BluetoothScreen": "discover", "BtRadarScreen": "discover", "BtFindScreen": "discover",
    "HeatmapSetupScreen": "discover", "SurveyScreen": "discover", "SurveyPointScreen": "discover",
    "NtpScreen": "cloud", "NatScreen": "cloud", "M365Screen": "cloud",
    "MerakiScreen": "cloud", "ProxyScreen": "cloud", "EgressScreen": "cloud", "SnmpScreen": "discover",
    "InterfaceScreen": "device", "SettingsScreen": "device", "UpdateScreen": "device", "RotateScreen": "device", "IpConfigScreen": "device", "UsbPrepScreen": "device", "SmbShareScreen": "device",
}

# --- interface scale --------------------------------------------------------------------
# Layouts are written for the 3.5-inch 480 x 320 SPI panel. A denser panel (the
# PocketTerm35's 640 x 480) keeps the same physical sizes by scaling every length and
# font when it is drawn, so text is rendered natively rather than enlarged as a bitmap.
UI = 1.0


def set_ui_scale(scale):
    global UI
    scale = float(scale or 1.0)
    if abs(scale - UI) > 1e-6:
        UI = scale
        _cache.clear()


def P(value):
    """A layout length in design pixels, converted for the current panel."""
    if UI == 1.0:
        return value
    if isinstance(value, (tuple, list)):
        return type(value)(P(v) for v in value)
    return int(round(value * UI))


def U(value):
    """A measured length in panel pixels, converted back to design pixels."""
    return value if UI == 1.0 else value / UI


# The accent of the screen currently being drawn. Screens set it before drawing so shared
# widgets (primary buttons, selected chips, progress) pick up the category colour.
CAT = ORANGE


def set_accent(colour):
    global CAT
    CAT = colour or ORANGE


def tint(colour, amount=0.22, base=PANEL):
    return tuple(round(b * (1 - amount) + c * amount) for b, c in zip(base, colour))


def status_kind(colour):
    """Map a result colour to a verdict so cards can add a shape, not colour alone."""
    colour = tuple(colour[:3]) if colour is not None else None
    if colour == GOOD:
        return "pass"
    if colour == BAD:
        return "fail"
    if colour == WARN:
        return "warn"
    return None


# --- fonts ------------------------------------------------------------------------------
HERE = os.path.dirname(os.path.abspath(__file__))
UI_FONT_DIR = os.path.join(HERE, "assets", "fonts")
UI_FILES = {"regular": "BarlowSemiCondensed-Medium.ttf",
            "semibold": "BarlowSemiCondensed-SemiBold.ttf",
            "bold": "BarlowSemiCondensed-Bold.ttf"}
FONT_DIRS = [
    os.environ.get("NETMON_FONT_DIR", ""),
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "/usr/share/fonts/TTF",
]
_FILES = {
    (False, False): "DejaVuSans.ttf",
    (True, False): "DejaVuSans-Bold.ttf",
    (False, True): "DejaVuSansMono.ttf",
    (True, True): "DejaVuSansMono-Bold.ttf",
}
# Callers size text in the original DejaVu scale; Barlow is narrower, so it is set larger
# for the same width and never below a size that stays readable on a 3.5-inch panel.
SCALE = 1.18
MIN_PX = 13
_cache = {}
_paths = {}
_coverage = None


def _path(bold, mono):
    key = (bold, mono)
    if key not in _paths:
        _paths[key] = None
        for d in FONT_DIRS:
            if not d:
                continue
            p = os.path.join(d, _FILES[key])
            if os.path.exists(p):
                _paths[key] = p
                break
    return _paths[key]


def _covered():
    global _coverage
    if _coverage is None:
        ranges = []
        try:
            with open(os.path.join(UI_FONT_DIR, "coverage.txt")) as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        a, b = line.split("-")
                        ranges.append((int(a, 16), int(b, 16)))
        except OSError:
            ranges = [(0x20, 0x7E)]
        _coverage = ranges
    return _coverage


def _has(ch):
    o = ord(ch)
    return any(a <= o <= b for a, b in _covered())


class UIFont(pygame.font.Font):
    """Barlow with native drawn symbols and a DejaVu fallback for anything else."""

    def __init__(self, path, px, bold):
        super().__init__(path, px)
        self.px, self.ui_bold = px, bold
        self._ok = {}
        self._fallback = None

    def _char_ok(self, ch):
        ok = self._ok.get(ch)
        if ok is None:
            ok = self._ok[ch] = _has(ch)
        return ok

    def _fb(self):
        if self._fallback is None:
            p = _path(self.ui_bold, False)
            self._fallback = pygame.font.Font(p, max(8, round(self.px * 0.86))) if p else \
                pygame.font.Font(None, self.px)
        return self._fallback

    def _runs(self, txt):
        from .icons import GLYPHS
        runs, cur, kind = [], "", None
        for ch in txt:
            k = "ui" if self._char_ok(ch) else ("glyph" if ch in GLYPHS else "fb")
            if k == "glyph":
                if cur:
                    runs.append((kind, cur))
                runs.append(("glyph", ch))
                cur, kind = "", None
                continue
            if k != kind and cur:
                runs.append((kind, cur))
                cur = ""
            cur += ch
            kind = k
        if cur:
            runs.append((kind, cur))
        return runs

    def _plain(self, txt):
        return all(self._char_ok(ch) for ch in txt)

    def glyph_w(self):
        return max(8, round(self.px * 0.95))

    def size(self, txt):
        txt = str(txt)
        if self._plain(txt):
            return super().size(txt)
        w = 0
        for kind, run in self._runs(txt):
            if kind == "ui":
                w += super().size(run)[0]
            elif kind == "glyph":
                w += self.glyph_w()
            else:
                w += self._fb().size(run)[0]
        return w, self.get_height()

    def render(self, txt, antialias, color, background=None):
        txt = str(txt)
        if self._plain(txt):
            if background is None:
                return super().render(txt, antialias, color)
            return super().render(txt, antialias, color, background)
        from .icons import draw_glyph
        w, h = self.size(txt)
        out = pygame.Surface((max(1, w), h), pygame.SRCALPHA)
        if background is not None:
            out.fill(background)
        x, asc = 0, self.get_ascent()
        for kind, run in self._runs(txt):
            if kind == "ui":
                img = super().render(run, antialias, color)
                out.blit(img, (x, 0))
                x += img.get_width()
            elif kind == "glyph":
                gw = self.glyph_w()
                cap = round(self.px * 0.70)
                draw_glyph(out, run, pygame.Rect(x + 1, asc - cap, gw - 2, cap), color)
                x += gw
            else:
                fb = self._fb()
                img = fb.render(run, antialias, color)
                out.blit(img, (x, asc - fb.get_ascent()))
                x += img.get_width()
        return out


def fontpx(px, weight="regular"):
    """Barlow at a design pixel size; weight is regular, semibold or bold."""
    return _fontpx(P(px), weight)


def _fontpx(px, weight="regular"):
    key = ("px", px, weight)
    f = _cache.get(key)
    if f is None:
        p = os.path.join(UI_FONT_DIR, UI_FILES[weight])
        if os.path.exists(p):
            f = UIFont(p, px, weight != "regular")
        else:
            d = _path(weight != "regular", False)
            f = pygame.font.Font(d, px) if d else pygame.font.Font(None, int(px * 1.3))
        _cache[key] = f
    return f


def font(size, bold=False, mono=False):
    key = (size, bold, mono)
    f = _cache.get(key)
    if f is None:
        if mono:
            p = _path(bold, True)
            px = P(size)
            f = pygame.font.Font(p, px) if p else pygame.font.Font(None, int(px * 1.3))
        else:
            px = max(MIN_PX, round(size * SCALE))
            f = _fontpx(px if UI == 1.0 else int(round(px * UI)), "semibold" if bold else "regular")
        _cache[key] = f
    return f
