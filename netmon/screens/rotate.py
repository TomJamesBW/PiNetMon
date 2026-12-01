"""Rotate screen: tap the arrow that points up as the unit is held, confirm, restart.

The framebuffer shows the app's logical surface rotated counter-clockwise by `rotation`
degrees. An arrow at logical edge E (counter-clockwise angle from the current top: up 0,
left 90, down 180, right 270) sits at panel edge rotation+E, so making it the new top means
new rotation = (rotation + E) % 360.

Touch calibration maps raw touch readings to logical coordinates. It is carried across the
rotation by composing it with the same turn, so touch keeps working after the restart
without recalibrating.
"""
import pygame

from .. import theme as T
from ..theme import P
from ..widgets import Button, Widget, text
from .base import Screen

EDGES = {"up": 0, "left": 90, "down": 180, "right": 270}


def current_rotation(app):
    rot = getattr(app.display, "rotation", None)
    if rot is None:
        rot = app.cfg.get("rotation")
    try:
        return int(rot) % 360
    except (TypeError, ValueError):
        return 0                     # "landscape"/"portrait" without a framebuffer (window mode)


def new_rotation(current, edge):
    return (int(current) + EDGES[edge]) % 360


def rotate_calibration(calib, size, turn):
    """Re-express an affine raw->logical calibration after the picture is turned clockwise by
    `turn` degrees (new_rotation - old_rotation). size = the old logical (W, H)."""
    if not calib:
        return calib
    a, b, c, d, e, f = calib
    W, H = size
    turn %= 360
    if turn == 0:
        return list(calib)
    if turn == 90:          # x' = H - y, y' = x
        return [-d, -e, H - f, a, b, c]
    if turn == 180:         # x' = W - x, y' = H - y
        return [-a, -b, W - c, -d, -e, H - f]
    if turn == 270:         # x' = y, y' = W - x
        return [d, e, f, -a, -b, W - c]
    raise ValueError("turn must be a multiple of 90")


def orientation_label(rotation, size_now, current):
    """'Portrait' / 'Landscape' for a target rotation, given the current logical size."""
    portrait_now = size_now[1] > size_now[0]
    quarter = (rotation - current) % 180 == 90
    return "Landscape" if portrait_now == quarter else "Portrait"


class ArrowButton(Widget):
    def __init__(self, rect, edge, on_tap):
        super().__init__(rect)
        self.edge = edge
        self.on_tap = on_tap
        self.pressed = False
        self.selected = False
        self.current = False

    def draw(self, s):
        r = self.rect
        if self.selected:
            bg, fg = T.CAT, T.INK_ON_ACCENT
        elif self.pressed:
            bg, fg = T.PANEL2, T.FG
        else:
            bg, fg = T.PANEL, T.FG
        pygame.draw.rect(s, bg, r, border_radius=10)
        cx, cy = r.center
        k = min(r.w, r.h) * 0.32
        # arrow pointing up, then turned to its edge
        pts = [(0, -1.0), (0.85, -0.05), (0.32, -0.05), (0.32, 0.95), (-0.32, 0.95),
               (-0.32, -0.05), (-0.85, -0.05)]
        turn = {"up": lambda x, y: (x, y), "down": lambda x, y: (-x, -y),
                "left": lambda x, y: (y, -x), "right": lambda x, y: (-y, x)}[self.edge]
        poly = [(cx + k * px, cy + k * py) for px, py in (turn(x, y) for x, y in pts)]
        pygame.draw.polygon(s, fg, poly)

    def touch(self, kind, x, y):
        if kind == "down":
            if self.rect.collidepoint(x, y):
                self.pressed = True
                return True
            return False
        if not self.pressed:
            return False
        if kind == "up":
            self.pressed = False
            if self.rect.inflate(16, 16).collidepoint(x, y):
                self.on_tap(self.edge)
        return True


class RotateScreen(Screen):
    title = "Rotate screen"

    def build(self):
        m, W, H = 6, self.W, self.H
        top = self.hdr + m
        a = 64                                   # arrow button size
        mid_y = top + (H - top) // 2
        self.arrows = {
            "up": self.add(ArrowButton((W // 2 - a // 2, top, a, a), "up", self.pick)),
            "down": self.add(ArrowButton((W // 2 - a // 2, H - m - a, a, a), "down", self.pick)),
            "left": self.add(ArrowButton((m, mid_y - a // 2, a, a), "left", self.pick)),
            "right": self.add(ArrowButton((W - m - a, mid_y - a // 2, a, a), "right", self.pick)),
        }
        inner_l, inner_r = m + a + m, W - m - a - m
        self.panel = pygame.Rect(inner_l, top + a + m, inner_r - inner_l, H - m - a - m - (top + a + m))
        bw = (self.panel.w - 3 * m) // 2
        by = self.panel.bottom - 40 - m
        self.b_cancel = self.add(Button((self.panel.x + m, by, bw, 40), "Cancel", self.cancel,
                                        style="normal", font_size=15))
        self.b_ok = self.add(Button((self.panel.x + 2 * m + bw, by, bw, 40), "Rotate", self.confirm,
                                    style="primary", font_size=15))
        self.current = current_rotation(self.app)
        self.choice = None
        self.refresh()

    def pick(self, edge):
        self.choice = edge
        self.refresh()

    def cancel(self):
        if self.choice is None:
            self.app.pop()
        else:
            self.choice = None
            self.refresh()

    def refresh(self):
        for edge, b in self.arrows.items():
            b.selected = edge == self.choice
        changing = self.choice not in (None, "up")
        self.b_ok.visible = changing
        self.b_cancel.visible = self.choice is not None
        self.target = new_rotation(self.current, self.choice) if self.choice else self.current

    def confirm(self):
        if self.choice in (None, "up"):
            return
        old_size = (self.W, self.H)
        turn = (self.target - self.current) % 360
        self.cfg.set("calibration", rotate_calibration(self.cfg.get("calibration"), old_size, turn),
                     save=False)
        self.cfg.set("rotation", self.target)          # saves both settings
        self.app.quit(3)                                # service restarts the app in the new orientation

    def draw_body(self, s):
        r = self.panel
        pygame.draw.rect(s, T.PANEL, r, border_radius=8)
        cx = r.centerx
        y = r.y + 10
        w = r.w - 16
        if self.choice is None:
            text(s, "Hold the unit the way", (cx, y), 15, T.FG, True, anchor="midtop", max_w=w)
            text(s, "you want to use it,", (cx, y + 20), 15, T.FG, True, anchor="midtop", max_w=w)
            text(s, "then tap the arrow", (cx, y + 40), 15, T.FG, True, anchor="midtop", max_w=w)
            text(s, "pointing up.", (cx, y + 60), 15, T.FG, True, anchor="midtop", max_w=w)
            text(s, f"Now: {self.current}°", (cx, r.bottom - 26), 13, T.DIM, anchor="midtop", max_w=w)
        elif self.choice == "up":
            text(s, "That's already the top.", (cx, y + 10), 15, T.FG, True, anchor="midtop", max_w=w)
            text(s, "Nothing to change.", (cx, y + 32), 13, T.DIM, anchor="midtop", max_w=w)
        else:
            label = orientation_label(self.target, (self.W, self.H), self.current)
            text(s, "Make this the top?", (cx, y), 16, T.FG, True, anchor="midtop", max_w=w)
            text(s, f"{label} · {self.target}°", (cx, y + 23), 14, T.ACCENT, True, anchor="midtop",
                 max_w=w)
            text(s, "The app will restart", (cx, y + 45), 13, T.DIM, anchor="midtop", max_w=w)
