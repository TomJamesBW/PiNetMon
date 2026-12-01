import math
import random
import time

import pygame

from .. import theme as T
from ..theme import P
from .base import Screen

# The plug's cable cycles through the four T568B pairs, one per wall bounce.
COLOURS = [T.ORANGE, T.GREEN, T.BLUE, T.BROWN]
STRIPE = (236, 234, 228)
GOLD = (214, 178, 96)
GROUND = (12, 13, 16)


class ScreensaverScreen(Screen):
    """An RJ45 plug trailing its cable around a dimmed clock.

    Any touch wakes; that touch is not passed to the screen underneath.
    """
    back = False
    title = ""
    TRAIL = 64
    fps = 30          # every second refresh on a 60 Hz panel; SPI panels cap lower

    def build(self):
        self.r = P(20) if not self.portrait else P(19)
        self.x = random.uniform(self.r, self.W - self.r)
        self.y = random.uniform(self.r, self.H - self.r - 20)
        ang = random.uniform(0.35, 1.2) + random.choice((0, math.pi / 2, math.pi, 1.5 * math.pi))
        speed = 150.0 * T.UI
        self.vx, self.vy = speed * math.cos(ang), speed * math.sin(ang)
        self.ci = 0
        self.trail = []
        self.seg = 11.0 * T.UI                 # cable point spacing (px)
        self.last = time.monotonic()
        self.waking = False
        self.started = time.time()
        self._clock_key = None
        self._clock = None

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
        floor = self.H - P(20)                # keep clear of the footer text
        bounced = False
        if self.x < self.r:
            self.x, self.vx, bounced = self.r, abs(self.vx), True
        elif self.x > self.W - self.r:
            self.x, self.vx, bounced = self.W - self.r, -abs(self.vx), True
        if self.y < self.r:
            self.y, self.vy, bounced = self.r, abs(self.vy), True
        elif self.y > floor - self.r:
            self.y, self.vy, bounced = floor - self.r, -abs(self.vy), True
        if bounced:
            self.ci = (self.ci + 1) % len(COLOURS)
        # Space trail points by distance, not by frame, so the cable keeps the same
        # length whatever the frame rate. Bounces always add a point (sharp corners).
        tx, ty = self.trail[-1][:2] if self.trail else (None, None)
        if bounced or tx is None or math.hypot(self.x - tx, self.y - ty) >= self.seg:
            self.trail = (self.trail + [(self.x, self.y, self.ci)])[-self.TRAIL:]
        return True

    # --- drawing ---------------------------------------------------------
    def _clock_surface(self):
        st = self.app.status
        ip = (st.get("ip") or "no IP").split("/")[0]
        key = (time.strftime("%H:%M"), st.get("iface", ""), ip)
        if key != self._clock_key:
            self._clock_key = key
            big = T.fontpx(96 if not self.portrait else 84, "semibold").render(key[0], True, (52, 57, 66))
            small = T.fontpx(16).render(f"{key[1]}  {key[2]}".strip(), True, (70, 76, 88))
            surf = pygame.Surface((max(big.get_width(), small.get_width()),
                                   big.get_height() + small.get_height() - P(8)), pygame.SRCALPHA)
            surf.blit(big, big.get_rect(midtop=(surf.get_width() // 2, 0)))
            surf.blit(small, small.get_rect(midbottom=(surf.get_width() // 2, surf.get_height())))
            self._clock = surf
        return self._clock

    def _cable(self, s):
        pts = self.trail + [(self.x, self.y, self.ci)]    # always reach the plug
        n = len(pts)
        for i in range(1, n):
            (x0, y0), (x1, y1) = pts[i - 1][:2], pts[i][:2]
            ci = pts[i][2] if len(pts[i]) > 2 else self.ci
            k = 0.25 + 0.75 * i / n                     # older cable fades into the ground
            base = COLOURS[ci]
            col = tuple(round(g + (c - g) * k) for g, c in zip(GROUND, base))
            if i % 4 == 0:
                col = tuple(round(g + (c - g) * k) for g, c in zip(GROUND, STRIPE))
            pygame.draw.line(s, col, (round(x0), round(y0)), (round(x1), round(y1)), P(9))
            pygame.draw.circle(s, col, (round(x1), round(y1)), P(4))

    def _plug(self, s):
        a = math.atan2(self.vy, self.vx)
        ux, uy = math.cos(a), math.sin(a)               # forward
        vx, vy = -uy, ux                                # across
        cx, cy = self.x, self.y

        k = 1.3 * T.UI

        def P(f, c):
            f, c = f * k, c * k
            return (round(cx + ux * f + vx * c), round(cy + uy * f + vy * c))

        body = [P(-12, -9), P(12, -9), P(12, 9), P(-12, 9)]
        pygame.draw.polygon(s, (196, 214, 228), body)          # clear plastic shell
        pygame.draw.polygon(s, (120, 136, 150), body, 2)
        boot = [P(-18, -6), P(-12, -7), P(-12, 7), P(-18, 6)]
        pygame.draw.polygon(s, COLOURS[self.ci], boot)
        for c in (-6.75, -4.8, -2.9, -1, 1, 2.9, 4.8, 6.75):       # eight gold contacts
            pygame.draw.line(s, GOLD, P(8, c), P(12, c), 1)
        latch = [P(-4, 9), P(8, 9), P(6, 12), P(-4, 12)]
        pygame.draw.polygon(s, (150, 166, 180), latch)

    def draw(self, s):
        s.fill(GROUND)
        clock = self._clock_surface()
        s.blit(clock, clock.get_rect(center=(self.W // 2, self.H // 2 - P(10))))
        self._cable(s)
        self._plug(s)
        wake = "Touch or press a key to wake" if self.app.profile.keyboard else "Touch to wake"
        hint = T.fontpx(13).render(wake, True, (70, 76, 88))
        s.blit(hint, hint.get_rect(midbottom=(self.W // 2, self.H - P(4))))
