import time

import numpy as np
import pygame

from .. import theme as T
from ..theme import P
from ..widgets import text
from .base import Screen


class CalibrateScreen(Screen):
    """Tap 5 crosshairs; solves an affine raw->screen transform (handles swap/flip/rotation)."""
    title = "Touch calibration"
    back = False

    def build(self):
        p = P(28)
        W, H = self.W, self.H
        self.targets = [(p, p), (W - p, p), (W - p, H - p), (p, H - p), (W // 2, H // 2)]
        self.idx = 0
        self.samples = []
        self.points = []
        self.state = "collect"  # collect | done | test
        self.msg = ""
        self.last_tap = None
        self.done_at = 0

    def touch_ev(self, ev):
        kind = ev[0]
        if len(ev) < 5:
            return
        rx, ry = ev[3], ev[4]
        if self.state == "collect":
            if kind in ("down", "move"):
                self.samples.append((rx, ry))
            elif kind == "up" and self.samples:
                s = self.samples[2:-2] if len(self.samples) > 6 else self.samples
                mx = float(np.median([a for a, _ in s]))
                my = float(np.median([b for _, b in s]))
                self.points.append((mx, my))
                self.samples = []
                self.idx += 1
                if self.idx == len(self.targets):
                    self.solve()
            return
        if kind == "down":
            self.last_tap = (ev[1], ev[2])
        elif kind == "up" and time.time() - self.done_at > 0.6:
            self.app.pop()

    def solve(self):
        A = np.array([[x, y, 1.0] for x, y in self.points])
        X = np.array([t[0] for t in self.targets], float)
        Y = np.array([t[1] for t in self.targets], float)
        cx, *_ = np.linalg.lstsq(A, X, rcond=None)
        cy, *_ = np.linalg.lstsq(A, Y, rcond=None)
        err = np.hypot(A @ cx - X, A @ cy - Y).max()
        if not np.isfinite(err) or err > 30:
            self.msg = f"Inconsistent taps (error {err:.0f}px) - try again"
            self.idx, self.points = 0, []
            return
        coeffs = [float(v) for v in (*cx, *cy)]
        self.cfg.set("calibration", coeffs)
        if self.app.touch:
            self.app.touch.set_calibration(coeffs)
        self.state = "done"
        self.done_at = time.time()
        self.msg = f"Saved (max error {err:.1f}px)"

    def update(self):
        return True

    def draw(self, s):
        s.fill(T.BG)
        W, H = self.W, self.H
        if self.state == "collect":
            tx, ty = self.targets[self.idx]
            pygame.draw.circle(s, T.ACCENT, (tx, ty), P(14), P(2))
            pygame.draw.line(s, T.WHITE, (tx - P(20), ty), (tx + P(20), ty), 1)
            pygame.draw.line(s, T.WHITE, (tx, ty - P(20)), (tx, ty + P(20)), 1)
            cy = H // 2 + (P(40) if self.idx == 4 else 0)
            text(s, "Touch calibration", (W // 2, cy - P(44)), 18, T.FG, True, anchor="center")
            text(s, f"Tap the crosshair precisely ({self.idx + 1}/5)", (W // 2, cy - P(20)), 14,
                 T.DIM, anchor="center")
            text(s, "A stylus works best", (W // 2, cy), 12, T.DIM, anchor="center")
            if self.msg:
                text(s, self.msg, (W // 2, cy + P(22)), 13, T.WARN, anchor="center")
        else:
            text(s, "Calibration complete", (W // 2, H // 2 - P(30)), 20, T.GOOD, True, anchor="center")
            text(s, self.msg, (W // 2, H // 2), 13, T.DIM, anchor="center")
            text(s, "Tap anywhere to continue", (W // 2, H // 2 + P(24)), 14, T.FG, anchor="center")
            text(s, "Hold the screen 6s at any time to recalibrate" if self.app.profile.calibrate else "Touch now uses this calibration", (W // 2, H - P(20)), 11,
                 T.DIM, anchor="center")
