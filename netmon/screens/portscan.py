from .resultviews import ResultViews
import time

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import portscan as PS
from ..widgets import LogView, text
from .ping import ToolScreen

TIMEOUTS = [0.8, 0.4, 1.5, 3.0]


class PortScanScreen(ResultViews, ToolScreen):
    result_kind = "portscan"
    title = "Port Scan"
    cfg_key = "portscan_target"
    go_label = "▶ Scan"

    def __init__(self, app, target=None):
        self._initial = target
        super().__init__(app)

    def build(self):
        m = self.m
        self.job = None
        self.scan = None
        self.set_i = 0
        self.to_i = 0
        self.banners = True
        self.custom = self.cfg.get("portscan_custom")
        y = self.make_target_row(self.hdr + m)
        if self._initial:
            self.set_target(self._initial)
        chips, y = self.make_chips(y, [("Ports: Common", self.cycle_set),
                                       ("Timeout 0.8s", self.cycle_timeout),
                                       ("Banners on", self.toggle_banners),
                                       ("GW", lambda: self.set_target("gateway"))])
        self.b_set, self.b_to, self.b_ban, _ = chips
        self.sum_r = pygame.Rect(m, y, self.W - 2 * m, P(30))
        y += P(30) + m
        self.log = self.add(LogView((m, y, self.W - 2 * m, self.H - y - m), size=12,
                                    cont_indent=16))
        self.log.append("Scans TCP ports with a full connect. Only scan hosts you manage.",
                        T.DIM)
        self.seen = -1

    # ---------------------------------------------------------------- options
    def cycle_set(self):
        self.set_i = (self.set_i + 1) % len(PS.PORT_SETS)
        name, val = PS.PORT_SETS[self.set_i]
        if val == "custom":
            self.keyboard("Ports, e.g. 22,80,443,8000-8100", self.custom, self.set_custom)
        self._set_label()

    def set_custom(self, v):
        try:
            PS.parse_ports(v)
        except ValueError:
            self.log.append(f"Invalid port list: {v}", T.BAD)
            return
        self.custom = v
        self.cfg.set("portscan_custom", v)
        self._set_label()

    def _set_label(self):
        name, val = PS.PORT_SETS[self.set_i]
        self.b_set.label = "Ports: " + (self.custom if val == "custom" and self.custom else name)

    def cycle_timeout(self):
        self.to_i = (self.to_i + 1) % len(TIMEOUTS)
        self.b_to.label = f"Timeout {TIMEOUTS[self.to_i]}s"

    def toggle_banners(self):
        self.banners = not self.banners
        self.b_ban.label = "Banners on" if self.banners else "Banners off"

    def ports(self):
        name, val = PS.PORT_SETS[self.set_i]
        if val is None:
            return PS.COMMON
        if val == "custom":
            return PS.parse_ports(self.custom or "1-1024")
        return list(range(val[0], val[1] + 1))

    # ---------------------------------------------------------------- run
    def running(self):
        return self.scan is not None and not self.scan.finished

    def toggle(self):
        if self.running():
            self.scan.stop()
            return
        try:
            ports = self.ports()
        except ValueError as e:
            self.log.append(str(e), T.BAD)
            return
        host = netutil.resolve_alias(self.target, self.iface)
        self.scan = PS.PortScan(host, ports, TIMEOUTS[self.to_i], banners=self.banners)
        self.scan.start()
        self.seen = -1

    def on_exit(self):
        if self.scan:
            self.scan.stop()

    def update(self):
        sc = self.scan
        changed = False
        run = self.running()
        label, style = ("■ Stop", "stop") if run else (self.go_label, "primary")
        if label != self.btn_go.label:
            self.btn_go.label, self.btn_go.style = label, style
            changed = True
        if sc and (sc.version != self.seen or run):
            if sc.version != self.seen:
                self.seen = sc.version
                self.log.set_lines(self.lines(sc))
            changed = True
        return changed

    def lines(self, sc):
        L = [(f"{sc.host}" + (f" ({sc.ip})" if sc.ip and sc.ip != sc.host else "") +
              f"  ·  {len(sc.ports)} ports", T.HEAD)]
        if sc.error:
            L.append((sc.error, T.BAD))
            return L
        for p in sorted(sc.open):
            o = sc.open[p]
            L.append((f"{p:>5}/tcp  open   {o['service']}", T.GOOD))
            if o["banner"]:
                L.append(("                 " + o["banner"], T.FG))
            for t in o["tls"]:
                col = T.BAD if "EXPIRED" in t else T.DIM
                L.append(("                 " + t, col))
        if sc.finished:
            L.append(("", None))
            if not sc.open:
                L.append(("No open ports found.", T.WARN))
            L.append((f"{sc.closed} closed (refused) · {sc.filtered} filtered (no reply)", T.DIM))
            if sc.filtered > len(sc.ports) * 0.9:
                L.append(("Mostly filtered: a firewall is silently dropping, or the host is "
                          "offline.", T.WARN))
            L.append((f"Finished in {sc.elapsed:.1f}s" +
                      (" (stopped early)" if sc.phase == "cancelled" else ""), T.DIM))
        return L

    def draw_body(self, s):
        r = self.sum_r
        sc = self.scan
        pygame.draw.rect(s, T.PANEL, r, border_radius=P(5))
        if not sc:
            text(s, f"{len(self.ports_safe())} ports selected", (r.x + P(8), r.centery), 13,
                 T.DIM, anchor="midleft")
            return
        n = len(sc.ports)
        frac = sc.done_count / n if n else 1
        el = time.time() - sc.started if not sc.finished else sc.elapsed
        if sc.error:
            msg, col = "Failed", T.BAD
        elif sc.phase == "banners":
            msg, col = "Reading banners / certificates…", T.ACCENT
        elif not sc.finished:
            eta = (el / frac - el) if frac > 0.02 else 0
            msg, col = f"{sc.done_count}/{n}  ·  {el:.0f}s" + (f"  ·  ~{eta:.0f}s left" if eta > 2 else ""), T.ACCENT
        else:
            msg, col = "Done", T.GOOD
        text(s, msg, (r.x + P(8), r.y + P(3)), 12, col, True, max_w=r.w - P(110))
        text(s, f"{len(sc.open)} open", (r.right - P(8), r.y + P(3)), 13,
             T.GOOD if sc.open else T.DIM, True, anchor="topright")
        bar = pygame.Rect(r.x + P(8), r.bottom - P(8), r.w - P(16), P(4))
        pygame.draw.rect(s, T.PANEL2, bar, border_radius=P(2))
        pygame.draw.rect(s, T.ACCENT if not sc.finished else T.GOOD,
                         (bar.x, bar.y, int(bar.w * frac), bar.h), border_radius=P(2))

    def ports_safe(self):
        try:
            return self.ports()
        except ValueError:
            return []
