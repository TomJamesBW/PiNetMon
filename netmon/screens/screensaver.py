import math
import random
import time

import pygame

from .. import theme as T
from ..theme import P
from .base import Screen

COLOURS = [(0, 168, 232), (72, 204, 122), (242, 182, 52), (236, 84, 84), (170, 120, 255),
           (255, 140, 200), (90, 220, 220)]


class ScreensaverScreen(Screen):
    """Bouncing ball. Any touch wakes; that touch is not passed to the screen underneath.

    Kept deliberately small: only the rows the ball crosses change between frames, so
    even an SPI panel can redraw it at full speed. (The 1.2 RJ45-and-cable design
    changed most of the screen every frame and stuttered on SPI panels.)
    """
    back = False
    title = ""
    fps = 30
    TRAIL = 6

    def build(self):
        self.r = P(14) if not self.portrait else P(13)
        self.floor = self.H - P(20)              # keep clear of the footer text
        self.x = random.uniform(self.r, self.W - self.r)
        self.y = random.uniform(self.r, self.floor - self.r)
        ang = random.uniform(0.35, 1.2) + random.choice((0, math.pi / 2, math.pi, 1.5 * math.pi))
        speed = 150.0 * T.UI
        self.vx, self.vy = speed * math.cos(ang), speed * math.sin(ang)
        self.ci = 0
        self.trail = []
        self.seg = 10.0 * T.UI                   # trail spacing (px), independent of frame rate
        self.last = time.monotonic()
        self.waking = False
        self.started = time.time()
        self._footer_key = None
        self._footer = None

    def touch_ev(self, ev):
        if ev[0] == "down":
            self.waking = True
        elif ev[0] == "up" and self.waking:
            self.app.wake_from_screensaver()

    def update(self):
        now = time.monotonic()
        dt = min(0.1, now - self.last)
        self.last = now
        self.x += self.vx * dt
        self.y += self.vy * dt
        bounced = False
        if self.x < self.r:
            self.x, self.vx, bounced = self.r, abs(self.vx), True
        elif self.x > self.W - self.r:
            self.x, self.vx, bounced = self.W - self.r, -abs(self.vx), True
        if self.y < self.r:
            self.y, self.vy, bounced = self.r, abs(self.vy), True
        elif self.y > self.floor - self.r:
            self.y, self.vy, bounced = self.floor - self.r, -abs(self.vy), True
        if bounced:
            self.ci = (self.ci + 1) % len(COLOURS)
        tx, ty = self.trail[-1] if self.trail else (None, None)
        if tx is None or math.hypot(self.x - tx, self.y - ty) >= self.seg:
            self.trail = (self.trail + [(self.x, self.y)])[-self.TRAIL:]
        return True

    def _footer_surface(self):
        st = self.app.status
        ip = (st.get("ip") or "no IP").split("/")[0]
        wake = "press a key to wake" if self.app.profile.keyboard else "touch to wake"
        key = (time.strftime("%H:%M"), st.get("iface", ""), ip, wake)
        if key != self._footer_key:
            self._footer_key = key
            footer = f"{key[0]}  ·  {key[1]} {key[2]}  ·  {wake}"
            self._footer = T.font(11).render(footer, True, (70, 76, 90))
        return self._footer

    def draw(self, s):
        s.fill((0, 0, 0))
        col = COLOURS[self.ci]
        n = len(self.trail) + 1
        for i, (tx, ty) in enumerate(self.trail):
            k = (i + 1) / n
            c = tuple(int(v * k * 0.35) for v in col)
            pygame.draw.circle(s, c, (int(tx), int(ty)), max(2, int(self.r * k * 0.8)))
        pygame.draw.circle(s, col, (int(self.x), int(self.y)), self.r)
        pygame.draw.circle(s, tuple(min(255, v + 90) for v in col),
                           (int(self.x - self.r * 0.35), int(self.y - self.r * 0.35)),
                           max(2, self.r // 4))
        img = self._footer_surface()
        s.blit(img, img.get_rect(midbottom=(self.W // 2, self.H - P(4))))
