from .resultviews import ResultViews
import ipaddress
import time

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import netscan as NS
from ..tools.portscan import service
from ..widgets import Button, ListView, LogView, ellipsize, text
from .base import Screen

SORTS = ["IP", "Name", "Vendor", "Newest"]
PHASES = {"starting": "Starting…", "sweep": "Finding hosts", "names": "Looking up names",
          "ports": "Probing common ports", "done": "Done", "cancelled": "Stopped"}


class NetScanScreen(ResultViews, Screen):
    result_kind = "netscan"
    title = "Network Scan"

    def build(self):
        m, W = self.m, self.W
        y = self.hdr + m
        bw = P(92)
        self.scan = None
        self.sort_i = 0
        self.quick = True
        self.target = self.cfg.get("netscan_target")
        self.b_target = self.add(Button((m, y, W - 3 * m - bw, P(38)), "", self.edit_target,
                                        style="field", align="left", font_size=15))
        self.b_go = self.add(Button((W - m - bw, y, bw, P(38)), "▶ Scan", self.toggle,
                                    style="primary", font_size=16))
        y += P(38) + m
        specs = [("My subnet", self.use_auto), ("Sort: IP", self.cycle_sort),
                 ("Ports on", self.toggle_ports)]
        n = len(specs)
        cw = (W - m * (n + 1)) / n
        chips = [self.add(Button((int(m + i * (cw + m)), y, int(cw), P(30)), l, f, style="chip",
                                 font_size=13)) for i, (l, f) in enumerate(specs)]
        self.b_sort, self.b_ports = chips[1], chips[2]
        y += P(30) + m
        self.sum_r = pygame.Rect(m, y, W - 2 * m, P(30))
        y += P(30) + m
        self.list = self.add(ListView((m, y, W - 2 * m, self.H - y - m), P(68), self.render_row,
                                      self.open_host, "Tap ▶ Scan to discover hosts"))
        self.seen = -1
        self._target_label()

    # ---------------------------------------------------------------- options
    def _target_label(self):
        if self.target == "auto":
            cidr = netutil.ipv4_cidr(self.iface)
            net = str(ipaddress.ip_interface(cidr).network) if cidr else "no IP"
            self.b_target.label = f"Auto: {net} ({self.iface})"
        else:
            self.b_target.label = self.target

    def edit_target(self):
        cur = "" if self.target == "auto" else self.target
        self.keyboard("Subnet (10.0.0.0/24) or range (10.0.0.10-50)", cur, self.set_target)

    def set_target(self, v):
        try:
            NS.target_network(self.iface, v)
        except ValueError as e:
            self.list.empty = f"Invalid target: {e}"
            return
        self.target = v
        self.cfg.set("netscan_target", v)
        self._target_label()

    def use_auto(self):
        self.target = "auto"
        self.cfg.set("netscan_target", "auto")
        self._target_label()

    def cycle_sort(self):
        self.sort_i = (self.sort_i + 1) % len(SORTS)
        self.b_sort.label = "Sort: " + SORTS[self.sort_i]
        self.seen = -1

    def toggle_ports(self):
        self.quick = not self.quick
        self.b_ports.label = "Ports on" if self.quick else "Ports off"

    # ---------------------------------------------------------------- run
    def running(self):
        return self.scan is not None and not self.scan.finished

    def toggle(self):
        if self.running():
            self.scan.stop()
            return
        self._target_label()
        self.scan = NS.NetScan(self.iface, self.target, self.quick)
        self.scan.start()
        self.seen = -1

    def on_exit(self):
        if self.scan:
            self.scan.stop()

    def on_resume(self):
        self._target_label()

    def open_host(self, h):
        self.app.push(HostScreen(self.app, h))

    def sorted_hosts(self):
        hs = list(self.scan.hosts.values()) if self.scan else []
        key = SORTS[self.sort_i]
        if key == "IP":
            hs.sort(key=lambda h: ipaddress.ip_address(h["ip"]))
        elif key == "Name":
            hs.sort(key=lambda h: (not h.get("name"), (h.get("name") or h["ip"]).lower()))
        elif key == "Vendor":
            hs.sort(key=lambda h: (not h.get("vendor"), (h.get("vendor") or "").lower(),
                                   ipaddress.ip_address(h["ip"])))
        else:
            hs.sort(key=lambda h: -h["first"])
        return hs

    def update(self):
        sc = self.scan
        changed = False
        run = self.running()
        label, style = ("■ Stop", "stop") if run else ("▶ Scan", "primary")
        if label != self.b_go.label:
            self.b_go.label, self.b_go.style = label, style
            changed = True
        if sc and (sc.version != self.seen or run):
            if sc.version != self.seen:
                self.seen = sc.version
                for h in sc.hosts.values():       # provisional names/hints while running
                    h.setdefault("hints", [])
                    h["name"] = h["names"].get("dns") or h["names"].get("netbios") or \
                        h["names"].get("mdns") or ""
                    if run:
                        h["hints"] = NS.hints_for(h)
                self.list.set_items(self.sorted_hosts())
                if sc.error:
                    self.list.empty = sc.error
                elif not sc.hosts:
                    self.list.empty = "Searching…" if run else "No hosts answered"
            changed = True
        return changed

    # ---------------------------------------------------------------- drawing
    def render_row(self, s, r, h, pressed):
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        hints = h.get("hints", [])
        badge = "GW" if h.get("is_gateway") else "PI" if h.get("is_self") else "PRN" if "printer" in hints else "CAM" if "camera/RTSP" in hints else "PC" if "Windows/RDP" in hints else "HOST"
        col = T.ACCENT if h.get("is_gateway") else T.GOOD if h.get("is_self") else T.HEAD
        icon = pygame.Rect(r.x + P(6), r.y + P(9), P(44), P(44))
        pygame.draw.rect(s, T.PANEL2, icon, border_radius=P(7))
        pygame.draw.rect(s, col, icon, P(2), border_radius=P(7))
        text(s, badge, icon.center, 11, col, True, anchor="center")
        x, width = icon.right + P(8), r.right - icon.right - P(14)
        text(s, h["ip"], (x, r.y + P(4)), 15, T.FG, True, max_w=width)
        text(s, h.get("name") or "Name unknown", (x, r.y + P(23)), 12, T.HEAD, max_w=width)
        vendor = h.get("vendor") or h.get("mac") or "Vendor unknown"
        text(s, vendor, (x, r.y + P(40)), 11, T.DIM, max_w=width)
        tags = " · ".join(hints[:3]) or ("Ports: " + ", ".join(map(str, h.get("ports", []))) if h.get("ports") else "Tap for device details")
        text(s, tags, (x, r.y + P(53)), 10, col, max_w=width)

    def draw_body(self, s):
        r = self.sum_r
        sc = self.scan
        pygame.draw.rect(s, T.PANEL, r, border_radius=P(5))
        if not sc:
            text(s, "ARP sweep on the local subnet; ping sweep for routed ranges.",
                 (r.x + P(8), r.centery), 12, T.DIM, anchor="midleft", max_w=r.w - P(16))
            return
        el = (time.time() - sc.started) if not sc.finished else sc.elapsed
        if sc.error:
            msg, col = "Scan failed", T.BAD
        elif sc.note and sc.phase == "sweep":
            msg, col = sc.note, T.WARN
        else:
            msg = PHASES.get(sc.phase, sc.phase)
            if sc.method:
                msg += f" · {sc.method}"
            if sc.net_label:
                msg += f" · {sc.net_label}"
            col = T.GOOD if sc.finished else T.ACCENT
        text(s, msg, (r.x + P(8), r.y + P(3)), 12, col, True, max_w=r.w - P(100))
        text(s, f"{len(sc.hosts)} hosts · {el:.0f}s", (r.right - P(8), r.y + P(3)), 12, T.FG, True,
             anchor="topright")
        frac = {"sweep": 0.6 * (sc.sent / max(1, sc.total * 1.0)), "names": 0.75,
                "ports": 0.9}.get(sc.phase, 1.0 if sc.finished else 0.02)
        bar = pygame.Rect(r.x + P(8), r.bottom - P(8), r.w - P(16), P(4))
        pygame.draw.rect(s, T.PANEL2, bar, border_radius=P(2))
        pygame.draw.rect(s, T.GOOD if sc.finished else T.ACCENT,
                         (bar.x, bar.y, int(bar.w * min(1.0, frac)), bar.h), border_radius=P(2))


class HostScreen(Screen):
    def __init__(self, app, host):
        self.h = host
        self.title = host.get("name") or host["ip"]
        super().__init__(app)

    def build(self):
        m = self.m
        y = self.hdr + m
        specs = [("Port scan", self.portscan, "primary"), ("Ping", self.ping, "chip"),
                 ("Trace", self.trace, "chip")]
        if self.h.get("mac") and not self.h.get("is_self"):
            specs.append(("Wake", self.wake, "chip"))
        n = len(specs)
        bw = (self.W - m * (n + 1)) / n
        for i, (l, f, st) in enumerate(specs):
            self.add(Button((int(m + i * (bw + m)), y, int(bw), P(34)), l, f, style=st, font_size=14))
        y += P(34) + m
        self.log = self.add(LogView((m, y, self.W - 2 * m, self.H - y - m), size=12,
                                    cont_indent=14))
        self.fill()

    def fill(self):
        h = self.h
        L = []
        kv = lambda k, v, c=None: L.append((f"{k:<13} {v}", c))
        kv("IP address", h["ip"] + ("  (gateway)" if h.get("is_gateway") else "") +
           ("  (this Pi)" if h.get("is_self") else ""), T.FG)
        names = h.get("names", {})
        for src, label in (("dns", "DNS name"), ("netbios", "NetBIOS"), ("mdns", "mDNS")):
            if names.get(src):
                kv(label, names[src])
        if h.get("workgroup"):
            kv("Workgroup", h["workgroup"])
        if h.get("nb_user"):
            kv("Logged-on", h["nb_user"])
        if h.get("mac"):
            kv("MAC", h["mac"])
            mac_note = "locally administered (randomised / virtual)" \
                if int(h["mac"][:2], 16) & 2 else ""
            kv("Vendor", h.get("vendor") or mac_note or "unknown")
        if h.get("rtt") is not None:
            kv("Response", f"{h['rtt']:.1f} ms")
        if h.get("hints"):
            kv("Looks like", ", ".join(h["hints"]), T.ACCENT)
        L.append(("", None))
        L.append(("── Open ports (quick check) ──", T.HEAD))
        if h.get("ports"):
            for p in h["ports"]:
                L.append((f"{p:>5}/tcp  {service(p)}", T.GOOD))
        else:
            L.append(("none of: " + " ".join(map(str, NS.QUICK_PORTS)), T.DIM))
        L.append(("Tap Port scan for a full scan of this host.", T.DIM))
        self.log.set_lines(L, keep_scroll=False)

    def portscan(self):
        from .portscan import PortScanScreen
        self.app.push(PortScanScreen(self.app, self.h["ip"]))

    def wake(self):
        from .wol import WolScreen
        self.app.push(WolScreen(self.app, self.h["mac"], self.h["ip"], self.h.get("name", "")))

    def ping(self):
        from .ping import PingScreen
        s = PingScreen(self.app)
        s.set_target(self.h["ip"])
        self.app.push(s)
        s.start()

    def trace(self):
        from .trace import TraceScreen
        s = TraceScreen(self.app)
        s.set_target(self.h["ip"])
        self.app.push(s)
        s.start()
