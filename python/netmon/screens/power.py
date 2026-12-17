from .. import netutil as N, theme as T
from ..theme import P
from ..splash import render_splash
from ..widgets import Button, text
from .base import Screen


SHELL_UNIT = "netmon-shell.service"


class PowerScreen(Screen):
    """Reboot, shut down, or (action "shell") leave PiNetMon for the text console."""
    back = False

    def __init__(self, app, action):
        self.action = action
        self.error = None
        self.job = None
        super().__init__(app)

    def build(self):
        self.b_back = self.add(Button((P(20), self.H - P(75), self.W - P(40), P(38)), "Return to Settings",
                                      self.return_to_settings, style="chip", font_size=15))
        self.b_back.visible = False

    def on_enter(self):
        self.app.power_action = self.action
        # Paint before asking systemd to shut down the application.
        self.app.render()
        self.job = N.ThreadJob(self.request)

    def request(self, job):
        if self.action == "shell":
            # The unit conflicts with netmon.service: systemd stops this app, shows the tty1
            # login on the panel, and starts PiNetMon again when the user types exit.
            rc, out = N.sh(["systemctl", "--no-block", "start", SHELL_UNIT], 8)
            if rc and "not found" in out:
                out = f"{SHELL_UNIT} is not installed - run update or install.sh again."
        else:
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
        if self.action == "shell":
            draw_shell_notice(s, self.W, self.H)
        else:
            render_splash(s, "restart" if self.action == "reboot" else "stopping")
        if self.error:
            import pygame
            pygame.draw.rect(s, T.BG, (P(12), self.H - P(126), self.W - P(24), P(110)))
            title = "Console request failed" if self.action == "shell" else "Power request failed"
            text(s, title, (self.W // 2, self.H - P(113)), 14, T.BAD, True, anchor="center")
            text(s, self.error, (P(20), self.H - P(96)), 11, T.DIM, max_w=self.W - P(40))
            self.b_back.draw(s)


def draw_shell_notice(s, w, h):
    """Shown while systemd swaps PiNetMon for the login prompt."""
    s.fill(T.BG)
    cy = h // 2 - P(40)
    text(s, "Opening the console", (w // 2, cy), 20, T.FG, True, anchor="center")
    text(s, "Log in at the prompt.", (w // 2, cy + P(34)), 14, T.DIM, anchor="center")
    text(s, "Type  exit  to come back to PiNetMon.", (w // 2, cy + P(56)), 14, T.DIM, anchor="center",
         max_w=w - P(24))
    text(s, "No login within 2 minutes returns automatically.", (w // 2, cy + P(86)), 11, T.FAINT,
         anchor="center", max_w=w - P(24))
