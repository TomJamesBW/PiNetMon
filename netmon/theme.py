"""Colours and font loading."""
import os
import pygame

BG = (9, 17, 28)
HEADER = (12, 22, 35)
PANEL = (18, 30, 45)
PANEL2 = (27, 43, 61)
LOG_BG = (10, 19, 30)
BORDER = (55, 80, 103)
BUTTON_BORDER = (103, 170, 187)
FG = (231, 239, 246)
DIM = (145, 164, 183)
ACCENT = (76, 218, 191)
ACCENT_DK = (19, 96, 87)
GOOD = (72, 204, 122)
WARN = (242, 182, 52)
BAD = (236, 84, 84)
HEAD = (118, 188, 242)
WHITE = (255, 255, 255)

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
_cache = {}
_paths = {}


def _path(bold, mono):
    key = (bold, mono)
    if key not in _paths:
        _paths[key] = None
        for d in FONT_DIRS:
            p = os.path.join(d, _FILES[key])
            if os.path.exists(p):
                _paths[key] = p
                break
    return _paths[key]


def font(size, bold=False, mono=False):
    key = (size, bold, mono)
    f = _cache.get(key)
    if f is None:
        p = _path(bold, mono)
        f = pygame.font.Font(p, size) if p else pygame.font.Font(None, int(size * 1.3))
        _cache[key] = f
    return f
