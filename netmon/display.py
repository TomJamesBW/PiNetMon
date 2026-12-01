"""Output backends: Linux framebuffer (the LCD) and a desktop window for development."""
import fcntl
import glob
import mmap
import os
import struct
import time

import numpy as np
import pygame

from .netutil import readf

FBIOGET_VSCREENINFO = 0x4600
KDSETMODE = 0x4B3A
KD_TEXT, KD_GRAPHICS = 0, 1

LCD_HINTS = ("ili", "fbtft", "fb_", "mipi", "piscreen", "hx8357", "st77", "waveshare",
             "tft", "ssd", "pitft", "mi0283", "jbt", "ads7846")


def list_framebuffers():
    out = []
    for d in sorted(glob.glob("/sys/class/graphics/fb[0-9]*")):
        name = readf(d + "/name")
        try:
            w, h = (int(x) for x in readf(d + "/virtual_size", "0,0").split(","))
        except ValueError:
            w = h = 0
        out.append(("/dev/" + os.path.basename(d), name, w, h))
    return out


def find_framebuffer(lcd_only=False, panel=None):
    fbs = list_framebuffers()
    if panel:
        # A known built-in panel (PocketTerm35: HDMI, so the KMS framebuffer): match its
        # resolution, then any DRM framebuffer once the mode has been set.
        for dev, name, w, h in fbs:
            if (w, h) in (tuple(panel), tuple(panel)[::-1]):
                return dev
        for dev, name, w, h in fbs:
            if "drm" in name.lower():
                return dev
        if lcd_only:
            return None
    for dev, name, w, h in fbs:
        spi = "/spi" in os.path.realpath("/sys/class/graphics/" + os.path.basename(dev) + "/device")
        if any(k in name.lower() for k in LCD_HINTS) or spi:
            return dev
    if lcd_only:
        return None
    for dev, name, w, h in fbs:
        if 0 < max(w, h) <= 480 or (0 < max(w, h) <= 960 and min(w, h) <= 320):
            return dev
    return fbs[0][0] if fbs and not lcd_only else None


def resolve_rotation(rotation, size):
    """Choose portrait from either native panel orientation; preserve explicit angles."""
    if rotation == "landscape":
        return 90 if size[0] < size[1] else 0
    if rotation in (None, "portrait"):
        return 90 if size[0] > size[1] else 0
    angle = int(rotation) % 360
    if angle not in (0, 90, 180, 270):
        raise ValueError("rotation must be landscape, portrait, 0, 90, 180 or 270")
    return angle


def wait_framebuffer(preferred="auto", timeout=10, lcd_only=False, panel=None):
    """Wait for the SPI panel instead of choosing early HDMI while its driver loads."""
    deadline = time.monotonic() + max(0, timeout)
    automatic = not preferred or preferred == "auto"
    while True:
        dev = find_framebuffer(lcd_only=True, panel=panel) if automatic else preferred
        if dev and os.path.exists(dev):
            return dev
        if time.monotonic() >= deadline:
            if automatic and not lcd_only:
                dev = find_framebuffer(panel=panel)
                return dev if dev and os.path.exists(dev) else None
            return None
        time.sleep(0.2)


class FBDisplay:
    def __init__(self, dev, rotation=0):
        self.dev = dev
        self.fd = os.open(dev, os.O_RDWR)
        v = struct.unpack("20I", fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))[:80])
        self.fbw, self.fbh, self.xv, self.yv, self.xo, self.yo, self.bpp = v[:7]
        self.rotation = resolve_rotation(rotation, (self.fbw, self.fbh))
        self.roff, self.goff, self.boff = v[8], v[11], v[14]
        self.toff, self.tlen = v[17], v[18]
        sysd = "/sys/class/graphics/" + os.path.basename(dev)
        self.stride = int(readf(sysd + "/stride", "0") or 0) or self.xv * self.bpp // 8
        self.Bpp = self.bpp // 8
        self.base = self.yo * self.stride + self.xo * self.Bpp
        length = self.stride * max(self.yv, self.fbh + self.yo)
        try:
            self.mm = mmap.mmap(self.fd, length, mmap.MAP_SHARED,
                                mmap.PROT_READ | mmap.PROT_WRITE)
        except OSError:
            self.mm = None
        if self.rotation in (90, 270):
            self.size = (self.fbh, self.fbw)
        else:
            self.size = (self.fbw, self.fbh)
        self.last = None
        # An older PiNetMon process may have left a VT in KD_GRAPHICS, which
        # can prevent fbcon detachment. Release that mode before claiming it.
        self._console(KD_TEXT)
        from .console import ConsoleGuard
        self.console_guard = ConsoleGuard()
        self.console_guard.hold()
        self._console_revision = self.console_guard.revision
        self._console_check_at = 0
        if not self.console_guard.detached:
            self._console(KD_GRAPHICS)

    def describe(self):
        return f"{self.dev} {self.fbw}x{self.fbh} {self.bpp}bpp rot {self.rotation}"

    def _console(self, mode):
        for tty in ("/dev/tty0", "/dev/tty1"):
            fd = None
            try:
                fd = os.open(tty, os.O_RDWR)
                if mode == KD_GRAPHICS:
                    os.write(fd, b"\033[?25l")
                fcntl.ioctl(fd, KDSETMODE, mode)
                if mode == KD_TEXT:
                    os.write(fd, b"\033[?25h")
                return
            except OSError:
                continue
            finally:
                if fd is not None:
                    os.close(fd)

    def _convert(self, surf):
        rgb = pygame.surfarray.pixels3d(surf)
        a = np.asarray(rgb).transpose(1, 0, 2)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        if self.bpp == 16:
            out = (((r.astype(np.uint16) >> 3) << self.roff) |
                   ((g.astype(np.uint16) >> 2) << self.goff) |
                   ((b.astype(np.uint16) >> 3) << self.boff)).astype("<u2")
        else:
            n = self.Bpp
            out = np.full(a.shape[:2] + (n,), 255, np.uint8)
            out[..., self.roff // 8] = r
            out[..., self.goff // 8] = g
            out[..., self.boff // 8] = b
        del rgb
        return out

    def show(self, surf):
        if self.rotation:
            surf = pygame.transform.rotate(surf, self.rotation)
        out = self._convert(surf)
        h = out.shape[0]
        if self.last is not None and self.last.shape == out.shape:
            changed = np.flatnonzero((out != self.last).reshape(h, -1).any(axis=1))
            if changed.size == 0:
                return
            y0, y1 = int(changed[0]), int(changed[-1]) + 1
        else:
            y0, y1 = 0, h
        self.last = out
        rows = np.ascontiguousarray(out[y0:y1])
        rowbytes = self.fbw * self.Bpp
        if self.stride == rowbytes:
            self._write(self.base + y0 * self.stride, rows.tobytes())
        else:
            for i, y in enumerate(range(y0, y1)):
                self._write(self.base + y * self.stride, rows[i].tobytes())

    def _write(self, off, data):
        if self.mm is not None:
            self.mm[off:off + len(data)] = data
        else:
            os.pwrite(self.fd, data, off)

    def frame_bytes(self, surf):
        """Full raw framebuffer image for the dependency-free final shutdown hook."""
        if surf.get_size() != self.size:
            raise ValueError("frame dimensions do not match the display")
        if self.rotation:
            surf = pygame.transform.rotate(surf, self.rotation)
        out = self._convert(surf)
        data = bytearray(self.base + self.stride * (self.fbh - 1) + self.fbw * self.Bpp)
        for y in range(self.fbh):
            row = np.ascontiguousarray(out[y]).tobytes()
            start = self.base + y * self.stride
            data[start:start + len(row)] = row
        return data

    def poll(self, q):
        now = time.monotonic()
        if now >= self._console_check_at:
            self._console_check_at = now + .5
            changed = self.console_guard.hold()
            revision = self.console_guard.revision
            if changed or revision != self._console_revision:
                self._console_revision = revision
                # A late framebuffer driver may have rebound fbcon. Repaint every
                # row after detaching it, including unchanged cached image rows.
                self.last = None
                q.put(("redraw",))

    def close(self, restore_console=True):
        try:
            if self.mm is not None:
                self.mm.close()
                self.mm = None
        except Exception:
            pass
        if getattr(self, "fd", None) is not None:
            os.close(self.fd)
            self.fd = None
        if restore_console:
            self._console(KD_TEXT)
            if hasattr(self, "console_guard"):
                self.console_guard.restore()


class WindowDisplay:
    """Desktop window (development). Mouse acts as the touch screen."""

    def __init__(self, size, scale=1):
        pygame.display.init()
        self.size = size
        self.scale = scale
        self.screen = pygame.display.set_mode((size[0] * scale, size[1] * scale))
        pygame.display.set_caption("PiNetMon")

    def describe(self):
        return f"window {self.size[0]}x{self.size[1]}"

    def show(self, surf):
        if self.scale != 1:
            pygame.transform.scale(surf, self.screen.get_size(), self.screen)
        else:
            self.screen.blit(surf, (0, 0))
        pygame.display.flip()

    def poll(self, q):
        s = self.scale
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                q.put(("quit",))
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                q.put(("down", e.pos[0] // s, e.pos[1] // s, e.pos[0] // s, e.pos[1] // s))
            elif e.type == pygame.MOUSEMOTION and e.buttons[0]:
                q.put(("move", e.pos[0] // s, e.pos[1] // s, e.pos[0] // s, e.pos[1] // s))
            elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
                q.put(("up", e.pos[0] // s, e.pos[1] // s, e.pos[0] // s, e.pos[1] // s))
            elif e.type == pygame.KEYDOWN:
                from .keys import pygame_key_event
                ev = pygame_key_event(e)
                if ev:
                    q.put(ev)

    def close(self):
        pygame.display.quit()


class HeadlessDisplay:
    """No output; keeps the last frame (used by tests and screenshots)."""

    def __init__(self, size):
        self.size = size
        self.frame = None

    def describe(self):
        return "headless"

    def show(self, surf):
        self.frame = surf.copy()

    def poll(self, q):
        pass

    def close(self):
        pass
