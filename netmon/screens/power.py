from .. import netutil as N, theme as T
from ..splash import render_splash
from ..widgets import Button, text
from .base import Screen


class PowerScreen(Screen):
    back = False

    def __init__(self, app, action):
        self.action = action
        self.error = None
        self.job = None
        super().__init__(app)

    def build(self):
        self.b_back = self.add(Button((20, self.H - 75, self.W - 40, 38), "Return to Settings",
                                      self.return_to_settings, style="chip", font_size=15))
        self.b_back.visible = False

    def on_enter(self):
        self.app.power_action = self.action
        # Paint before asking systemd to shut down the application.
        self.app.render()
        self.job = N.ThreadJob(self.request)

    def request(self, job):
        cmd = "reboot" if self.action == "reboot" else "poweroff"
        rc, out = N.sh(["systemctl", "--no-block", cmd], 8)
        if rc:
            self.error = out.strip() or f"systemctl exited {rc}"

    def update(self):
        if self.error and not self.b_back.visible:
            self.app.power_action = None
            self.b_back.visible = True
            return True
        return False

    def return_to_settings(self):
        self.app.power_action = None
        self.app.pop()

    def draw(self, s):
        render_splash(s, "restart" if self.action == "reboot" else "stopping")
        if self.error:
            import pygame
            pygame.draw.rect(s, T.BG, (12, self.H - 126, self.W - 24, 110))
            text(s, "Power request failed", (self.W // 2, self.H - 113), 14, T.BAD, True, anchor="center")
            text(s, self.error, (20, self.H - 96), 11, T.DIM, max_w=self.W - 40)
            self.b_back.draw(s)
