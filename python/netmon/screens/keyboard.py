import pygame

from .. import theme as T
from ..theme import P
from ..widgets import Button
from .base import Screen

LAYERS = {
    "abc": ["1234567890", "qwertyuiop", "asdfghjkl.", "zxcvbnm-:/"],
    "ABC": ["1234567890", "QWERTYUIOP", "ASDFGHJKL.", "ZXCVBNM-:/"],
    "sym": ["!@#$%^&*()", "_=+[]{};'\"", "\\|,<>?~`£€", "1234567890"],
}


class KeyboardScreen(Screen):
    back = False

    def __init__(self, app, title, value, on_done, allow_empty=False, secret=False):
        self.title = title
        self.value = value or ""
        self.on_done = on_done
        self.allow_empty = allow_empty
        self.secret = secret
        self.layer = "abc"
        super().__init__(app)

    def build(self):
        self.physical = self.app.profile.keyboard
        if self.physical:
            return self.build_physical()
        m, W, H = 3, self.W, self.H
        y = self.hdr + m
        self.field = pygame.Rect(m, y, W - 2 * m, 40)
        y += 40 + m
        kh = (H - y - m) // 5 - m
        self.keys = []
        for r, row in enumerate(LAYERS["abc"]):
            kw = (W - m * (len(row) + 1)) / len(row)
            for i in range(len(row)):
                x = m + i * (kw + m)
                b = Button((int(x), y, int(kw), kh), "", None, style="key", font_size=18)
                b.on_tap = lambda b=b: self.key(b.label)
                b.pos = (r, i)
                self.keys.append(self.add(b))
            y += kh + m
        bottom = [("Cancel", self.cancel, 1.25, "danger"), ("⇧", self.shift, 0.8, "key"),
                  ("#+=", self.sym, 0.95, "key"), ("space", lambda: self.key(" "), 1.5, "key"),
                  ("Clr", self.clear, 0.85, "key"), ("⌫", self.bksp, 0.9, "key"),
                  ("OK", self.ok, 1.35, "primary")]
        total = sum(b[2] for b in bottom)
        avail = W - m * (len(bottom) + 1)
        x = m
        self.mod = {}
        for label, fn, wt, st in bottom:
            w = int(avail * wt / total)
            self.mod[label] = self.add(Button((x, y, w, kh), label, fn, style=st, font_size=15))
            x += w + m
        self.apply_layer()

    def build_physical(self):
        """Built-in keyboard: a large field to type into, with Cancel and OK below it."""
        m, W = P(8), self.W
        y = self.hdr + m
        self.field = pygame.Rect(m, y, W - 2 * m, P(48))
        self.keys, self.mod = [], {}
        bh, bw = P(40), (W - 4 * m) // 3
        y = self.H - m - bh
        self.mod["Cancel"] = self.add(Button((m, y, bw, bh), "Cancel", self.cancel,
                                             style="danger", font_size=15))
        self.mod["Clr"] = self.add(Button((2 * m + bw, y, bw, bh), "Clear", self.clear,
                                          style="key", font_size=15))
        self.mod["OK"] = self.add(Button((W - m - bw, y, bw, bh), "OK", self.ok,
                                         style="primary", font_size=15))
        self._focus_key = ("w", id(self.mod["OK"]))

    def key_input(self, ev):
        """Typing goes into the field; Start/Enter saves and Select/Esc cancels."""
        _, name, char = ev
        if name in ("enter", "pause"):
            self.ok()
        elif name in ("esc", "sysrq"):
            self.cancel()
        elif name == "backspace":
            self.bksp()
        elif name == "delete":
            self.clear()
        elif char:
            self.key(char)
        else:
            return False          # arrows move between Cancel, Clear and OK
        return True

    def apply_layer(self):
        if not self.keys:
            return
        rows = LAYERS[self.layer]
        for b in self.keys:
            r, i = b.pos
            b.label = rows[r][i]
        self.mod["⇧"].style = "active" if self.layer == "ABC" else "key"
        self.mod["#+="].label = "abc" if self.layer == "sym" else "#+="
        self.mod["#+="].style = "active" if self.layer == "sym" else "key"

    def shift(self):
        self.layer = "abc" if self.layer == "ABC" else "ABC"
        self.apply_layer()

    def sym(self):
        self.layer = "abc" if self.layer == "sym" else "sym"
        self.apply_layer()

    def key(self, c):
        if len(self.value) < 80:
            self.value += c

    def bksp(self):
        self.value = self.value[:-1]

    def clear(self):
        self.value = ""

    def cancel(self):
        if self.secret:
            self.value = ""
        self.app.pop()

    def ok(self):
        v = self.value if self.allow_empty or self.secret else self.value.strip()
        if self.secret:
            self.value = ""
        self.app.pop()
        if v or self.allow_empty:
            self.on_done(v)

    def draw_body(self, s):
        r = self.field
        pygame.draw.rect(s, T.LOG_BG, r, border_radius=P(7))
        pygame.draw.rect(s, T.CAT, r, P(2), border_radius=P(7))
        f = T.font(20, mono=True)
        txt = ("•" * len(self.value)) if self.secret else (
            self.value.replace(" ", "␣") if self.value.strip() != self.value else self.value)
        while txt and f.size(txt + "_")[0] > r.w - P(16):
            txt = txt[1:]
        img = f.render(txt + "_", True, T.FG)
        s.blit(img, img.get_rect(midleft=(r.x + P(8), r.centery)))
        if self.physical:
            from ..widgets import text
            y = r.bottom + P(14)
            for line, colour in (("Type on the keyboard.", T.FG),
                                 ("Start or Enter saves · Select or Esc cancels", T.DIM),
                                 ("Backspace deletes · Del clears", T.DIM)):
                text(s, line, (r.x + P(4), y), 13, colour, max_w=r.w - P(8))
                y += P(22)
            if self.secret:
                text(s, "Hidden as you type; never saved in profiles or reports.",
                     (r.x + P(4), y + P(6)), 12, T.FAINT, max_w=r.w - P(8))
