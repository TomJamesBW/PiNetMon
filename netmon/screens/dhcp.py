from .resultviews import ResultViews
import time

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import dhcptest as DT
from ..widgets import Button, LogView, text
from .base import Screen


class DhcpScreen(ResultViews, Screen):
    result_kind = "dhcp"
    title = "DHCP Test"

    def build(self):
        m, W = self.m, self.W
        y = self.hdr + m
        self.ifaces = [d["name"] for d in netutil.list_ifaces() if d["kind"] in ("ethernet", "wifi")]
        self.ifc = self.app.iface if self.app.iface in self.ifaces else \
            (self.ifaces[0] if self.ifaces else self.app.iface)
        self.server = self.cfg.get("dhcp_server") or ""
        self.real_mac = False
        self.dora = False
        self.test = None
        self.idx = 0
        iw = P(110)
        self.b_iface = self.add(Button((m, y, iw, P(34)), "", self.cycle_iface, style="chip",
                                       font_size=14))
        self.b_server = self.add(Button((2 * m + iw, y, W - 3 * m - iw, P(34)), "", self.edit_server,
                                        style="field", align="left", font_size=14))
        y += P(34) + m
        bw = P(92)
        cw = (W - 4 * m - bw) // 2
        self.b_mac = self.add(Button((m, y, cw, P(34)), "", self.toggle_mac, style="chip", font_size=13))
        self.b_mode = self.add(Button((2 * m + cw, y, cw, P(34)), "", self.toggle_mode, style="chip",
                                      font_size=13))
        self.b_go = self.add(Button((W - m - bw, y, bw, P(34)), "▶ Test", self.toggle, style="primary",
                                    font_size=16))
        y += P(34) + m
        self.log = self.add(LogView((m, y, W - 2 * m, self.H - y - m), size=12, cont_indent=18))
        self.log.append("Blank server = broadcast and list every DHCP server that answers "
                        "(spots rogue servers). With a server IP, PiNetMon acts as a relay "
                        "agent and tests just that server.", T.DIM)
        self.refresh()

    def refresh(self):
        self.b_iface.label = f"{self.ifc} ▸"
        self.b_server.label = f"Server: {self.server}" if self.server else "Server: broadcast (all)"
        self.b_mac.label = "MAC: this Pi" if self.real_mac else "MAC: random"
        self.b_mode.label = "Full DORA" if self.dora else "Discover only"

    def cycle_iface(self):
        if self.ifaces and not self.busy():
            self.ifc = self.ifaces[(self.ifaces.index(self.ifc) + 1) % len(self.ifaces)] \
                if self.ifc in self.ifaces else self.ifaces[0]
            self.refresh()

    def edit_server(self):
        def done(v):
            v = v.strip()
            if v and not netutil.is_ip(v):
                self.log.append(f"✗ '{v}' is not an IP address", T.BAD)
                return
            self.server = v
            self.cfg.set("dhcp_server", v)
            self.refresh()
        self.keyboard("DHCP server IP (blank = broadcast)", self.server, done, allow_empty=True)

    def toggle_mac(self):
        self.real_mac = not self.real_mac
        self.refresh()
        if self.real_mac:
            self.log.append("Using the Pi's MAC tests its reservation, but a full DORA then "
                            "RELEASE may drop the Pi's own lease.", T.WARN)

    def toggle_mode(self):
        self.dora = not self.dora
        self.refresh()
        if self.dora:
            self.log.append("Full DORA briefly leases an address from the pool, then releases it.",
                            T.DIM)

    def busy(self):
        return self.test is not None and not self.test.finished

    def toggle(self):
        if self.busy():
            self.test.stop()
            return
        mac = netutil.link_info(self.ifc).get("mac") if self.real_mac else None
        self.log.clear()
        self.test = DT.DhcpTest(self.ifc, self.server or None, mac=mac, dora=self.dora)
        self.idx = 0
        self.test.start()

    def on_exit(self):
        if self.test:
            self.test.stop()

    def update(self):
        changed = False
        busy = self.busy()
        lbl, st = ("■ Stop", "stop") if busy else ("▶ Test", "primary")
        if lbl != self.b_go.label:
            self.b_go.label, self.b_go.style = lbl, st
            changed = True
        if self.test:
            new = self.test.lines[self.idx:]
            if new:
                self.idx += len(new)
                self.log.extend(new)
                changed = True
            if busy and int(time.time() * 2) != getattr(self, "_tick", 0):
                self._tick = int(time.time() * 2)
                changed = True
        return changed

    def draw_body(self, s):
        if self.busy():
            r = self.log.rect
            el = time.time() - self.test.t0 if self.test.t0 else 0
            img = T.font(11, True).render(f" waiting for replies… {el:.0f}s ", True, T.WHITE)
            b = img.get_rect(topright=(r.right - P(8), r.y + P(4)))
            pygame.draw.rect(s, T.ACCENT_DK, b, border_radius=P(4))
            s.blit(img, b)
        elif not self.ifaces:
            text(s, "No network interfaces", self.log.rect.center, 13, T.BAD, anchor="center")
