from ..widgets import clipped_text
import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import wol as W
from ..widgets import Button, ListView, LogView, ellipsize
from .base import Screen

DESTS = ["subnet", "global", "custom"]


class WolScreen(Screen):
    title = "Wake-on-LAN"

    def __init__(self, app, mac="", ip="", name=""):
        self._pre = (mac, ip, name)
        super().__init__(app)

    def build(self):
        m, W = self.m, self.W
        y = self.hdr + m
        self.mac, self.ip, self.name = self._pre
        self.ifaces = [d["name"] for d in netutil.list_ifaces() if d["kind"] in ("ethernet", "wifi")]
        self.ifc = self.app.iface if self.app.iface in self.ifaces else \
            (self.ifaces[0] if self.ifaces else self.app.iface)
        self.dest_i = 0
        self.custom = ""
        self.port = 9
        self.job = None
        self.idx = 0
        bw = P(96)
        self.b_mac = self.add(Button((m, y, W - 3 * m - bw, P(36)), "", self.edit_mac, style="field",
                                     align="left", font_size=15))
        self.b_go = self.add(Button((W - m - bw, y, bw, P(36)), "⚡ Wake", self.wake, style="primary",
                                    font_size=16))
        y += P(36) + m
        cw = (W - 4 * m) // 3
        self.b_iface = self.add(Button((m, y, cw, P(30)), "", self.cycle_iface, style="chip", font_size=13))
        self.b_dest = self.add(Button((2 * m + cw, y, cw, P(30)), "", self.cycle_dest, style="chip",
                                      font_size=13))
        self.b_port = self.add(Button((3 * m + 2 * cw, y, W - 4 * m - 2 * cw, P(30)), "", self.cycle_port,
                                      style="chip", font_size=13))
        y += P(30) + m
        self.b_ip = self.add(Button((m, y, W - 2 * m, P(30)), "", self.edit_ip, style="field",
                                    align="left", font_size=13))
        y += P(30) + m
        rest = self.H - y - m
        lh = rest * (55 if not self.portrait else 50) // 100
        self.list = self.add(ListView((m, y, W - 2 * m, lh - m), P(32), self.render_row, self.pick,
                                      "Woken machines are remembered here"))
        y += lh
        self.log = self.add(LogView((m, y, W - 2 * m, self.H - y - m), size=12, cont_indent=2))
        self.refresh()

    def refresh(self):
        self.b_mac.label = f"MAC: {self.mac}" if self.mac else "MAC: tap to enter (aa:bb:cc:dd:ee:ff)"
        self.b_iface.label = f"{self.ifc} ▸"
        d = DESTS[self.dest_i]
        bc = W.subnet_broadcast(self.ifc) or "no IP"
        self.b_dest.label = {"subnet": f"To {bc}", "global": "To 255.255.255.255",
                             "custom": f"To {self.custom or '…'}"}[d]
        self.b_port.label = f"UDP port {self.port}"
        self.b_ip.label = (f"Then ping: {self.ip} (shows when it's awake)" if self.ip
                           else "Then ping: tap to add IP (optional)")
        self.list.set_items(self.cfg.get("wol_targets") or [])

    def edit_mac(self):
        def done(v):
            try:
                self.mac = W.normalize_mac(v)
            except ValueError as e:
                self.log.append(f"✗ {e}", T.BAD)
                return
            self.refresh()
        self.keyboard("MAC address", self.mac, done)

    def edit_ip(self):
        def done(v):
            v = v.strip()
            if v and not netutil.is_ip(v):
                self.log.append(f"✗ '{v}' is not an IP address", T.BAD)
                return
            self.ip = v
            self.refresh()
        self.keyboard("IP to ping after waking (optional)", self.ip, done, allow_empty=True)

    def cycle_iface(self):
        if self.ifaces:
            self.ifc = self.ifaces[(self.ifaces.index(self.ifc) + 1) % len(self.ifaces)] \
                if self.ifc in self.ifaces else self.ifaces[0]
            self.refresh()

    def cycle_dest(self):
        self.dest_i = (self.dest_i + 1) % len(DESTS)
        if DESTS[self.dest_i] == "custom":
            def done(v):
                if netutil.is_ip(v):
                    self.custom = v.strip()
                else:
                    self.log.append("✗ enter an IP, e.g. 10.20.30.255 (directed broadcast "
                                    "for another subnet)", T.BAD)
                    self.dest_i = 0
                self.refresh()
            self.keyboard("Send to IP (e.g. remote subnet broadcast)", self.custom, done)
        self.refresh()

    def cycle_port(self):
        self.port = 7 if self.port == 9 else 9
        self.refresh()

    def pick(self, t):
        self.mac, self.ip, self.name = t.get("mac", ""), t.get("ip", ""), t.get("name", "")
        self.log.append(f"Loaded {t.get('name') or t['mac']}", T.DIM)
        self.refresh()

    def render_row(self, s, r, t, pressed):
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        f1, f2 = T.font(13, True), T.font(11)
        title = t.get("name") or t["mac"]
        clipped_text(s,f1,title,(r.x+P(8),r.y+P(8)),T.FG,r.w*0.5)
        sub = t["mac"] + (f" · {t['ip']}" if t.get("ip") else "")
        clipped_text(s,f2,sub,(r.right-P(8),r.centery),T.DIM,r.w*0.48,anchor="midright")

    def wake(self):
        if self.job is not None and self.job.running:
            self.job.stop()
            return
        if not self.mac:
            self.edit_mac()
            return
        d = DESTS[self.dest_i]
        dest = self.custom if d == "custom" else d
        mac, ip, ifc, port, name = self.mac, self.ip, self.ifc, self.port, self.name
        self._remember(mac, ip, name)

        def run(job):
            job.emit(f"Waking {name or mac} via {ifc}", T.HEAD)
            for line in W.send(mac, ifc, dest, port):
                job.emit(("  " + line) if not line.startswith("✗") else line,
                         T.BAD if line.startswith("✗") else T.GOOD)
            if ip:
                W.wait_awake(job, ip, ifc)
            else:
                job.emit("Magic packet sent. Add an IP to confirm the machine wakes.", T.DIM)
        self.job = netutil.ThreadJob(run)
        self.idx = 0

    def _remember(self, mac, ip, name):
        lst = [t for t in (self.cfg.get("wol_targets") or []) if t.get("mac") != mac]
        lst.insert(0, {"mac": mac, "ip": ip, "name": name})
        self.cfg.set("wol_targets", lst[:12])
        self.list.set_items(lst[:12])

    def on_exit(self):
        if self.job:
            self.job.stop()

    def update(self):
        changed = False
        running = self.job is not None and self.job.running
        lbl, st = ("■ Stop", "stop") if running else ("⚡ Wake", "primary")
        if lbl != self.b_go.label:
            self.b_go.label, self.b_go.style = lbl, st
            changed = True
        if self.job:
            new = self.job.lines[self.idx:]
            if new:
                self.idx += len(new)
                self.log.extend(new)
                changed = True
        return changed
