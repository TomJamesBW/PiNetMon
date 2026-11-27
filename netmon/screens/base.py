import pygame

from .. import theme as T
from ..widgets import Button, ellipsize, fit_font, register_overflow


class Screen:
    title = ""
    back = True

    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg
        self.W, self.H = app.W, app.H
        self.hdr = app.hdr_h
        self.m = 4
        self.portrait = self.H > self.W
        self.widgets = []
        self.captured = None
        if self.back:
            self.add(Button((3, 4, 64, self.hdr - 8), "‹ Back", self.go_back, style="chip",
                            font_size=14))
        self.build()

    # --- lifecycle -------------------------------------------------------
    def build(self):
        pass

    def on_enter(self):
        pass

    def on_exit(self):
        pass

    def on_resume(self):
        pass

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
            if y < self.hdr + 10 and x > self.W * 0.4:
                self.open_interfaces()
            return
        if self.captured is not None:
            w = self.captured
            if kind == "up":
                self.captured = None
            w.touch(kind, x, y)

    # --- drawing ---------------------------------------------------------
    def draw(self, s):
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
        pygame.draw.line(s, T.BORDER, (0, self.hdr - 1), (self.W, self.hdr - 1))
        x0 = 74 if self.back else 10
        color, txt = self.app.status_text(short=True)
        status_w = 112 if self.portrait else 154
        f = T.font(10)
        full_status=txt
        txt = ellipsize(f, txt, status_w-14)
        img = f.render(txt, True, T.DIM)
        r = img.get_rect(midright=(self.W-8,self.hdr//2))
        s.blit(img,r)
        if txt != full_status:
            register_overflow(s,r,full_status)
        pygame.draw.circle(s,color,(r.x-8,self.hdr//2),3)
        width = max(20,self.W-status_w-14-x0)
        ft = fit_font(self.title,width,15,True,min_size=11)
        title = ellipsize(ft,self.title,width)
        title_r=s.blit(ft.render(title,True,T.FG),(x0,(self.hdr-ft.get_height())//2))
        if title != self.title:
            register_overflow(s,title_r,self.title)
