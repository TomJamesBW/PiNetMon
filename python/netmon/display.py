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
FBIO_WAITFORVSYNC = 0x40044620          # _IOW('F', 0x20, __u32); DRM/KMS framebuffers support it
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
    # Rows that differ by less than this are written as one block (fewer, larger copies).
    SPAN_GAP = 16
    # Assumed refresh when vsync works (HDMI/DPI panels run at 60 Hz).
    REFRESH = 60.0

    def __init__(self, dev, rotation=0, vsync=True):
        self.dev = dev
        self.fd = os.open(dev, os.O_RDWR)
        v = struct.unpack("20I", fcntl.ioctl(self.fd, FBIOGET_VSCREENINFO, bytes(160))[:80])
        self.fbw, self.fbh, self.xv, self.yv, self.xo, self.yo, self.bpp = v[:7]
        self.rotation = resolve_rotation(rotation, (self.fbw, self.fbh))
        self.roff, self.goff, self.boff = v[8], v[11], v[14]
        self.toff, self.tlen = v[17], v[18]
        self.rlen, self.glen, self.blen = v[9], v[12], v[15]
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
        self._target = None
        # Wait for vertical blank before writing, so a frame is never shown half old and
        # half new (tearing). SPI panels (fbtft) don't support it; the first failed
        # ioctl turns it off.
        self.vsync = bool(vsync)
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
        sync = "vsync" if getattr(self, "vsync", False) else "no vsync"
        return f"{self.dev} {self.fbw}x{self.fbh} {self.bpp}bpp rot {self.rotation} {sync}"

    @property
    def vsync_period(self):
        """Seconds between vertical blanks while vsync is in use, else None."""
        return 1.0 / self.REFRESH if getattr(self, "vsync", False) else None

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

    def _masks(self):
        lens = (getattr(self, "rlen", 0), getattr(self, "glen", 0), getattr(self, "blen", 0))
        if not all(lens):
            lens = (5, 6, 5) if self.bpp == 16 else (8, 8, 8)
        masks = [((1 << n) - 1) << o for n, o in zip(lens, (self.roff, self.goff, self.boff))]
        tlen = getattr(self, "tlen", 0)
        if tlen:
            masks.append(((1 << tlen) - 1) << self.toff)
        else:
            # Fill the padding byte of 32-bit pixels with 0xFF as before (opaque if a
            # driver reads it as alpha).
            masks.append(((1 << self.bpp) - 1) & ~(masks[0] | masks[1] | masks[2])
                         if self.bpp == 32 else 0)
        return masks

    def _convert(self, surf):
        """Pixels in the framebuffer's own format, as uint8 rows (h, w * bytes per pixel).

        SDL converts on a blit into a surface with the panel's pixel layout, in C. This
        is several times faster than the numpy path, which stays as a fallback for
        layouts SDL can't describe."""
        w, h = surf.get_size()
        t = getattr(self, "_target", None)
        if t is not False:
            try:
                if t is None or t.get_size() != (w, h):
                    t = self._target = pygame.Surface((w, h), 0, self.bpp, self._masks())
                t.blit(surf, (0, 0))
                raw = np.frombuffer(t.get_buffer().raw, np.uint8).reshape(h, t.get_pitch())
                return raw[:, :w * self.Bpp]
            except (pygame.error, ValueError, TypeError):
                self._target = False
        return self._convert_numpy(surf)

    def _convert_numpy(self, surf):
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
        h = out.shape[0]
        return np.ascontiguousarray(out).view(np.uint8).reshape(h, -1)

    def _spans(self, out):
        """Row ranges that changed since the last frame, merged when close together."""
        h = out.shape[0]
        if self.last is None or self.last.shape != out.shape:
            return [(0, h)]
        rows = np.flatnonzero((out != self.last).any(axis=1))
        if rows.size == 0:
            return []
        cut = np.flatnonzero(np.diff(rows) > self.SPAN_GAP)
        starts = np.concatenate(([rows[0]], rows[cut + 1]))
        ends = np.concatenate((rows[cut], [rows[-1]])) + 1
        return [(int(a), int(b)) for a, b in zip(starts, ends)]

    def _wait_vsync(self):
        if not getattr(self, "vsync", False):
            return
        t = time.monotonic()
        try:
            fcntl.ioctl(self.fd, FBIO_WAITFORVSYNC, struct.pack("I", 0))
        except OSError:
            self.vsync = False                 # not supported (SPI/fbtft panels)
            return
        if time.monotonic() - t > 0.1:
            # Display blanked or the driver only times out: don't stall every frame.
            self.vsync = False

    def show(self, surf):
        if self.rotation:
            surf = pygame.transform.rotate(surf, self.rotation)
        out = self._convert(surf)
        spans = self._spans(out)
        if not spans:
            return
        self.last = out
        # Prepare every byte first; after the vblank only the copies remain. Copying is
        # much faster than the panel scans, so the write stays ahead of the beam.
        rowbytes = out.shape[1]
        blocks = []
        for y0, y1 in spans:
            rows = np.ascontiguousarray(out[y0:y1])
            if self.stride == rowbytes:
                blocks.append((self.base + y0 * self.stride, rows.tobytes()))
            else:
                blocks.extend((self.base + y * self.stride, rows[i].tobytes())
                              for i, y in enumerate(range(y0, y1)))
        self._wait_vsync()
        for off, data in blocks:
            self._write(off, data)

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
