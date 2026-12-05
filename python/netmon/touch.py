"""Resistive touch input via evdev (ADS7846 / XPT2046 and similar)."""
import threading
import time

try:
    import evdev
    from evdev import ecodes
except ImportError:  # dev machines without python3-evdev
    evdev = None
    ecodes = None

TOUCH_NAMES = ("ads7846", "xpt2046", "touch", "tsc", "stmpe", "goodix", "ft5")


def _abs_codes(caps):
    return [c[0] if isinstance(c, tuple) else c for c in caps.get(ecodes.EV_ABS, [])]


def find_touch(path="auto"):
    if evdev is None:
        return None
    if path and path != "auto":
        try:
            return evdev.InputDevice(path)
        except OSError:
            return None
    best = None
    for p in evdev.list_devices():
        try:
            d = evdev.InputDevice(p)
            caps = d.capabilities()
        except OSError:
            continue
        codes = _abs_codes(caps)
        if ecodes.ABS_X not in codes or ecodes.ABS_Y not in codes:
            continue
        score = 1
        if any(k in d.name.lower() for k in TOUCH_NAMES):
            score += 2
        if ecodes.BTN_TOUCH in caps.get(ecodes.EV_KEY, []):
            score += 1
        if best is None or score > best[0]:
            best = (score, d)
    return best[1] if best else None


class TouchInput:
    """Pushes ("down"|"move"|"up", x, y, raw_x, raw_y) tuples into a queue."""

    def __init__(self, dev, size, calibration, q):
        self.dev = dev
        self.path = dev.path
        self.name = dev.name
        self.W, self.H = size
        self.q = q
        self.calib = calibration
        ax = dev.absinfo(ecodes.ABS_X)
        ay = dev.absinfo(ecodes.ABS_Y)
        self.rx_range = (ax.min, ax.max if ax.max > ax.min else ax.min + 4095)
        self.ry_range = (ay.min, ay.max if ay.max > ay.min else ay.min + 4095)
        self.has_btn = ecodes.BTN_TOUCH in dev.capabilities().get(ecodes.EV_KEY, [])
        try:
            dev.grab()
        except OSError:
            pass
        threading.Thread(target=self._loop, daemon=True).start()

    def describe(self):
        return f"{self.name} ({self.path})"

    def raw_span(self):
        return max(self.rx_range[1] - self.rx_range[0], self.ry_range[1] - self.ry_range[0])

    def set_calibration(self, c):
        self.calib = c

    def map(self, rx, ry):
        if self.calib:
            a, b, c, d, e, f = self.calib
            x, y = a * rx + b * ry + c, d * rx + e * ry + f
        else:
            x = (rx - self.rx_range[0]) / (self.rx_range[1] - self.rx_range[0]) * self.W
            y = (ry - self.ry_range[0]) / (self.ry_range[1] - self.ry_range[0]) * self.H
        return (int(min(max(x, 0), self.W - 1)), int(min(max(y, 0), self.H - 1)))

    def _loop(self):
        while True:
            try:
                self._read()
            except OSError:
                time.sleep(1.0)
                try:
                    self.dev = evdev.InputDevice(self.path)
                    try:
                        self.dev.grab()
                    except OSError:
                        pass
                except OSError:
                    pass

    def _read(self):
        rx = ry = None
        pressed = was = False
        hist = []
        last = None
        for ev in self.dev.read_loop():
            if ev.type == ecodes.EV_ABS:
                if ev.code == ecodes.ABS_X:
                    rx = ev.value
                elif ev.code == ecodes.ABS_Y:
                    ry = ev.value
                elif ev.code == ecodes.ABS_PRESSURE and not self.has_btn:
                    pressed = ev.value > 0
            elif ev.type == ecodes.EV_KEY and ev.code == ecodes.BTN_TOUCH:
                pressed = ev.value != 0
            elif ev.type == ecodes.EV_SYN and ev.code == ecodes.SYN_REPORT:
                if pressed and rx is not None and ry is not None:
                    hist = (hist + [(rx, ry)])[-3:]
                    mx = sorted(h[0] for h in hist)[len(hist) // 2]
                    my = sorted(h[1] for h in hist)[len(hist) // 2]
                    x, y = self.map(mx, my)
                    last = (x, y, mx, my)
                    self.q.put(("move" if was else "down",) + last)
                    was = True
                elif not pressed and was:
                    self.q.put(("up",) + last)
                    was = False
                    hist = []
