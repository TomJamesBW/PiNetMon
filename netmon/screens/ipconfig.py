import ipaddress

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import ipconfig as IPC
from ..widgets import Button, LogView, text
from .base import Screen

FIELDS = [("ip", "Address", "e.g. 10.100.12.50"),
          ("mask", "Subnet", "255.255.255.0 or /24"),
          ("gw", "Gateway", "optional"),
          ("dns", "DNS", "optional, space separated")]


class IpConfigScreen(Screen):
    title = "IP Settings"

    def build(self):
        m, W = self.m, self.W
        y = self.hdr + m
        self.ifaces = [d for d in netutil.list_ifaces() if d["kind"] == "ethernet"]
        names = [d["name"] for d in self.ifaces]
        self.ifc = self.app.iface if self.app.iface in names else (names[0] if names else None)
        half = (W - 3 * m) // 2
        self.b_iface = self.add(Button((m, y, half, P(30)), "", self.cycle_iface, style="chip",
                                       font_size=13))
        qw = (half - m) // 2
        self.b_dhcp = self.add(Button((2 * m + half, y, qw, P(30)), "DHCP",
                                      lambda: self.set_mode("dhcp"), style="chip", font_size=14))
        self.b_static = self.add(Button((3 * m + half + qw, y, W - 4 * m - half - qw, P(30)),
                                        "Static", lambda: self.set_mode("static"), style="chip",
                                        font_size=14))
        y += P(30) + m
        lw = P(78)
        self.fields = {}
        self.labels = []
        fh = P(30) if not self.portrait else P(36)
        for key, label, hint in FIELDS:
            self.labels.append((label, pygame.Rect(m, y, lw, fh)))
            self.fields[key] = self.add(Button((m + lw, y, W - 2 * m - lw, fh), "",
                                               lambda k=key: self.edit(k), style="field",
                                               align="left", font_size=14))
            y += fh + m
        aw = P(96)
        self.b_persist = self.add(Button((m, y, W - 3 * m - aw, P(34)), "", self.toggle_persist,
                                         style="chip", font_size=13))
        self.b_apply = self.add(Button((W - m - aw, y, aw, P(34)), "Apply", self.apply,
                                       style="primary", font_size=16))
        y += P(34) + m
        self.log = self.add(LogView((m, y, W - 2 * m, self.H - y - m), size=12, cont_indent=2))
        self.persistent = True
        self.job = None
        self.idx = 0
        self.vals = {"ip": "", "mask": "", "gw": "", "dns": ""}
        self.load()

    # ---------------------------------------------------------------- state
    def load(self):
        self.log.clear()
        if not self.ifc:
            self.mode = "dhcp"
            self.log.append("No Ethernet interface found.", T.BAD)
            self.refresh()
            return
        self.cur = IPC.current(self.ifc)
        self.mode = "static" if self.cur["method"] == "static" else "dhcp"
        saved = (self.cfg.get("ip_static") or {}).get(self.ifc)
        if self.cur["method"] == "static" or not saved:
            ci = self.cur["cidr"]
            if ci:
                itf = ipaddress.ip_interface(ci)
                self.vals = {"ip": str(itf.ip), "mask": str(itf.network.netmask),
                             "gw": self.cur["gw"], "dns": ", ".join(self.cur["dns"])}
            else:
                self.vals = {"ip": "", "mask": "255.255.255.0", "gw": "", "dns": ""}
        else:
            self.vals = dict(saved)
        if self.cur["persistent"] is not None and self.cur["method"] == "static":
            self.persistent = self.cur["persistent"]
        be = {"nm": "NetworkManager", "dhcpcd": "dhcpcd", "ip": "ip only (no persistence)"}
        meth = {"dhcp": "DHCP", "static": "Static", "unknown": "unknown"}[self.cur["method"]]
        extra = "" if self.cur["persistent"] is None or self.cur["method"] != "static" else \
            (" · permanent" if self.cur["persistent"] else " · until reboot")
        self.log.append(f"Now: {meth}{extra} · {self.cur['cidr'] or 'no IP'}"
                        + (f" · {self.cur['source']}" if self.cur["source"] else ""), T.HEAD)
        self.log.append(f"Managed by {be[self.cur['backend']]}", T.DIM)
        self.refresh()

    def refresh(self):
        d = next((d for d in self.ifaces if d["name"] == self.ifc), None)
        self.b_iface.label = f"{self.ifc} · {d['label'].replace(' Ethernet', '')} ▸" if d else "No Ethernet"
        self.b_iface.enabled = len(self.ifaces) > 1
        self.b_dhcp.style = "active" if self.mode == "dhcp" else "chip"
        self.b_static.style = "active" if self.mode == "static" else "chip"
        static = self.mode == "static"
        for key, label, hint in FIELDS:
            b = self.fields[key]
            b.enabled = static
            v = self.vals.get(key, "")
            b.label = v if v else (hint if static else "–")
        self.b_persist.label = ("Keep: permanently" if self.persistent else "Keep: until reboot") \
            if static else "Use DHCP (normal)"
        self.b_persist.enabled = static
        self.b_apply.label = "Apply" if static else "Use DHCP"
        self.b_apply.enabled = self.ifc is not None

    # ---------------------------------------------------------------- actions
    def cycle_iface(self):
        if self.busy() or len(self.ifaces) < 2:
            return
        names = [d["name"] for d in self.ifaces]
        self.ifc = names[(names.index(self.ifc) + 1) % len(names)]
        self.load()

    def set_mode(self, mode):
        if not self.busy():
            self.mode = mode
            self.refresh()

    def toggle_persist(self):
        self.persistent = not self.persistent
        self.refresh()

    def edit(self, key):
        label = dict((k, l) for k, l, _ in FIELDS)[key]
        hint = dict((k, h) for k, _, h in FIELDS)[key]

        def done(v):
            self.vals[key] = v.strip()
            if key == "ip" and self.vals["ip"] and not self.vals["gw"]:
                self._suggest_gateway()
            self.refresh()
        title = "IP address" if key == "ip" else label
        self.keyboard(f"{title} ({hint})", self.vals.get(key, ""), done,
                      allow_empty=key in ("gw", "dns"))

    def _suggest_gateway(self):
        try:
            net = ipaddress.ip_interface(f"{self.vals['ip']}/{IPC.parse_mask(self.vals['mask'])}").network
            if net.num_addresses > 4:
                self.vals["gw"] = str(net.network_address + 1)
                self.log.append(f"Gateway guessed as {self.vals['gw']}. Tap it to change.", T.DIM)
        except ValueError:
            pass

    def busy(self):
        return self.job is not None and self.job.running

    def apply(self):
        if self.busy() or not self.ifc:
            return
        c = None
        if self.mode == "static":
            try:
                c = IPC.validate(self.vals["ip"], self.vals["mask"], self.vals["gw"], self.vals["dns"])
            except ValueError as e:
                self.log.append(f"✗ {e}", T.BAD)
                return
        self.log.append("", None)
        self.job = netutil.ThreadJob(IPC.apply, self.ifc, c, self.persistent)
        self.idx = 0
        self._pending = c

    def update(self):
        busy = self.busy()
        lbl = "…" if busy else ("Apply" if self.mode == "static" else "Use DHCP")
        changed = lbl != self.b_apply.label
        self.b_apply.label = lbl
        if self.job:
            new = self.job.lines[self.idx:]
            if new:
                self.idx += len(new)
                self.log.extend(new)
                changed = True
            if not self.job.running:
                if self._pending and self.job.rc == 0 and any("✓ " in t for t, _ in self.job.lines):
                    saved = dict(self.cfg.get("ip_static") or {})
                    saved[self.ifc] = dict(self.vals)
                    self.cfg.set("ip_static", saved)
                self.job = None
                self.app.refresh_status()
                changed = True
        return changed

    def draw_body(self, s):
        for label, r in self.labels:
            text(s, label, (r.x + P(2), r.centery), 13, T.DIM if self.mode == "dhcp" else T.FG,
                 True, anchor="midleft")
