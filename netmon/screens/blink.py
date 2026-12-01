from .. import netutil as N, theme as T
from ..theme import P
from ..tools.blink import blink
from ..widgets import Button, LogView
from .base import Screen


class BlinkScreen(Screen):
    title = "Blink Port"

    def __init__(self, app, iface):
        self.ifc = iface
        super().__init__(app)

    def build(self):
        self.job = None
        self.idx = 0
        m, y = self.m, self.hdr + self.m
        self.b_go = self.add(Button((m, y, self.W - 2 * m, P(36)), f"▶ Blink {self.ifc} · 10s",
                                    self.toggle, style="primary", font_size=15))
        y += P(40)
        self.log = self.add(LogView((m, y, self.W - 2 * m, self.H - y - m), size=12))
        self.log.append("Find the switch port by pulsing its activity LED with timed traffic bursts.", T.HEAD)
        self.log.append("Requires a wired link, an IPv4 address and a gateway on this interface. The switch must display traffic activity on its port LED.", T.DIM)
        self.log.append("Other traffic may hide the pattern. No switch management credentials are configured, so the switch's locate LED cannot be controlled directly.", T.DIM)

    def toggle(self):
        if self.job and self.job.running:
            self.job.stop()
        else:
            self.log.clear()
            self.idx = 0
            self.job = N.ThreadJob(blink, self.ifc)

    def update(self):
        if not self.job:
            return False
        new = self.job.lines[self.idx:]
        self.idx += len(new)
        for line, colour in new:
            self.log.append(line, colour)
        label = "■ Stop blinking" if self.job.running else f"▶ Blink {self.ifc} · 10s"
        changed = bool(new) or self.b_go.label != label
        self.b_go.label = label
        self.b_go.style = "stop" if self.job.running else "primary"
        return changed

    def on_exit(self):
        if self.job and self.job.running:
            self.job.stop()
