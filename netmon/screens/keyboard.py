import pygame

from .. import theme as T
from ..widgets import Button
from .base import Screen

LAYERS = {
    "abc": ["1234567890", "qwertyuiop", "asdfghjkl.", "zxcvbnm-:/"],
    "ABC": ["1234567890", "QWERTYUIOP", "ASDFGHJKL.", "ZXCVBNM-:/"],
    "sym": ["!@#$%^&*()", "_=+[]{};'\"", "\\|,<>?~`£€", "1234567890"],
}


class KeyboardScreen(Screen):
    back = False

    def __init__(self, app, title, value, on_done, allow_empty=False):
        self.title = title
        self.value = value or ""
        self.on_done = on_done
        self.allow_empty = allow_empty
        self.layer = "abc"
        super().__init__(app)

    def build(self):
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

    def apply_layer(self):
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
        self.app.pop()

    def ok(self):
        v = self.value if self.allow_empty else self.value.strip()
        self.app.pop()
        if v or self.allow_empty:
            self.on_done(v)

    def draw_body(self, s):
        r = self.field
        pygame.draw.rect(s, (6, 8, 12), r, border_radius=6)
        pygame.draw.rect(s, T.ACCENT, r, 2, border_radius=6)
        f = T.font(20, mono=True)
        txt = self.value.replace(" ", "␣") if self.value.strip() != self.value else self.value
        while txt and f.size(txt + "_")[0] > r.w - 16:
            txt = txt[1:]
        img = f.render(txt + "_", True, T.FG)
        s.blit(img, img.get_rect(midleft=(r.x + 8, r.centery)))
