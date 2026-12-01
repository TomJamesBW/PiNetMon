import pygame

from .. import theme as T
from ..theme import P
from ..widgets import Button, ellipsize, fit_font, register_overflow


class Screen:
    title = ""
    back = True

    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg
        self.W, self.H = app.W, app.H
        self.hdr = app.hdr_h
        self.m = P(4)
        self.portrait = self.H > self.W
        self.widgets = []
        self.captured = None
        self.accent = self._category_colour()
        if self.back:
            self.back_button = self.add(Button((P(4), P(4), P(48), self.hdr - P(8)), "‹ Back",
                                               self.go_back, style="back", font_size=14))
        self.build()

    def _category_colour(self):
        name = T.SCREEN_CATEGORY.get(type(self).__name__)
        if name:
            return T.CATEGORIES[name]
        stack = getattr(self.app, "stack", None) or []
        parent = stack[-1] if stack else None
        return getattr(parent, "accent", None) or T.CAT

    # --- lifecycle -------------------------------------------------------
    def build(self):
        pass

    def on_enter(self):
        pass

    def on_exit(self):
        pass

    def on_resume(self):
        pass

    # Frames per second while update() keeps returning True; None uses the normal
    # 25 fps cap and 50 ms input poll (enough for everything that isn't animated).
    fps = None

    def update(self):
        """Return True if the screen needs redrawing."""
        return False

    def go_back(self):
        self.app.pop()

    # --- helpers ---------------------------------------------------------
    def add(self, w):
        self.widgets.append(w)
        return w

    @property
    def iface(self):
        return self.app.iface

    def open_interfaces(self):
        from .interfaces import InterfaceScreen
        if not isinstance(self, InterfaceScreen):
            self.app.push(InterfaceScreen(self.app))

    def keyboard(self, title, value, on_done, **kw):
        from .keyboard import KeyboardScreen
        self.app.push(KeyboardScreen(self.app, title, value, on_done, **kw))

    # --- input -----------------------------------------------------------
    def touch_ev(self, ev):
        kind, x, y = ev[0], ev[1], ev[2]
        if kind == "down":
            self.captured = None
            for w in reversed(self.widgets):
                if w.visible and w.touch("down", x, y):
                    self.captured = w
                    break
            if self.captured is None and y < self.hdr and x > self.W * 0.45:
                self._hdr_tap = True       # tapping the status area opens the interface picker
            return
        if kind == "up" and getattr(self, "_hdr_tap", False):
            self._hdr_tap = False
            if y < self.hdr + P(10) and x > self.W * 0.4:
                self.open_interfaces()
            return
        if self.captured is not None:
            w = self.captured
            if kind == "up":
                self.captured = None
            w.touch(kind, x, y)

    # --- drawing ---------------------------------------------------------
    def draw(self, s):
        T.set_accent(self.accent)
        s.fill(T.BG)
        self.draw_header(s)
        self.draw_body(s)
        for w in self.widgets:
            if w.visible:
                w.draw(s)

    def draw_body(self, s):
        pass

    def draw_header(self, s):
        pygame.draw.rect(s, T.HEADER, (0, 0, self.W, self.hdr))
        x0 = P(60) if self.back else P(12)
        color, txt = self.app.status_text(short=True)
        status_w = P(112) if self.portrait else P(150)
        f = T.font(11)
        full_status = txt
        right = self.W - P(10)
        supply = self.app.supply_warning()
        if supply:
            pill = draw_supply_pill(s, right, self.hdr // 2, supply)
            right = pill.x - P(8)
            status_w += pill.w + P(8)
        txt = ellipsize(f, txt, status_w - P(16))
        img = f.render(txt, True, T.DIM)
        r = img.get_rect(midright=(right, self.hdr // 2))
        s.blit(img, r)
        if txt != full_status:
            register_overflow(s, r, full_status)
        pygame.draw.circle(s, color, (r.x - P(8), self.hdr // 2), P(4))
        draw_wire(s, pygame.Rect(x0, self.hdr // 2 - P(4), P(18), P(8)), self.accent)
        x0 += P(26)
        width = max(P(20), self.W - status_w - P(14) - x0)
        ft = fit_font(self.title, width, 16, True, min_size=11)
        title = ellipsize(ft, self.title, width)
        img = ft.render(title, True, T.FG)
        title_r = s.blit(img, img.get_rect(midleft=(x0, self.hdr // 2)))
        if title != self.title:
            register_overflow(s, title_r, self.title)


def draw_supply_pill(s, right, cy, warning):
    """Amber "Low power" marker for the header; returns its rectangle."""
    from ..icons import draw_glyph
    f = T.font(10, True)
    label = f.render(warning, True, T.INK_ON_ACCENT)
    w = label.get_width() + P(24)
    h = max(label.get_height() + P(2), P(18))
    r = pygame.Rect(right - w, cy - h // 2, w, h)
    pygame.draw.rect(s, T.WARN, r, border_radius=h // 2)
    draw_glyph(s, "⚡", pygame.Rect(r.x + P(5), r.centery - P(6), P(11), P(12)), T.INK_ON_ACCENT)
    s.blit(label, label.get_rect(midleft=(r.x + P(18), r.centery)))
    return r


def draw_wire(s, rect, colour, stripe=(240, 238, 232)):
    """Category marker drawn like T568B insulation: a solid colour with a white stripe."""
    rect = pygame.Rect(rect)
    pygame.draw.rect(s, colour, rect, border_radius=2)
    clip = s.get_clip()
    s.set_clip(rect.clip(clip) if clip else rect)
    h = rect.h
    t = P(3)
    for i in range(-h, rect.w + h, max(P(8), h + t)):
        x = rect.x + i
        pygame.draw.polygon(s, stripe, [(x, rect.bottom), (x + t, rect.bottom),
                                        (x + t + h, rect.y), (x + h, rect.y)])
    s.set_clip(clip)
