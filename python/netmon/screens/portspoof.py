"""Tests → Port Spoof: toggle TCP ports open or shut on this unit for firewall/VLAN tests."""
import socket
import time

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import portspoof as PSF
from ..widgets import Button, ListView, text
from .base import Screen

SYSTEM_REFRESH = 2.0


class PortSpoofScreen(Screen):
    title = "Port Spoof"

    def build(self):
        m, W = P(6), self.W
        self.sp = PSF.SPOOFER
        self.sp.label = self.banner_name()
        self.message = ("", T.DIM)
        self.system = set()
        self.system_at = 0.0
        self.seen = -1
        y = self.hdr + m
        self.sum_r = pygame.Rect(m, y, W - 2 * m, P(42))
        y += P(42) + m
        bh = P(38)
        self.list = self.add(ListView((m, y, W - 2 * m, self.H - y - bh - 2 * m), P(44),
                                      self.render_row, self.tap_port, "No ports"))
        by = self.H - bh - m
        bw = (W - 4 * m) // 3
        self.b_add = self.add(Button((m, by, bw, bh), "+ Add ports", self.add_ports, style="primary",
                                     font_size=14))
        self.b_clear = self.add(Button((2 * m + bw, by, bw, bh), "Clear added", self.clear_custom,
                                       style="chip", font_size=14))
        self.b_shut = self.add(Button((3 * m + 2 * bw, by, W - 4 * m - 2 * bw, bh), "Shut all",
                                      self.shut_all, style="danger", font_size=14))
        self.refresh_system(force=True)
        self.refresh()

    # ------------------------------------------------------------ data
    def banner_name(self):
        name = " ".join(str(self.cfg.get("device_name") or "").split())
        if not name:
            try:
                name = socket.gethostname()
            except OSError:
                name = ""
        return name or "PiNetMon"

    def custom(self):
        try:
            return PSF.parse_ports(self.cfg.get("portspoof_custom") or "")
        except ValueError:
            return []

    def rows(self):
        common = [p for p, _ in PSF.COMMON]
        extra = sorted((set(self.custom()) | set(self.sp.open_ports())) - set(common))
        return [{"port": p, "name": PSF.name(p), "added": True} for p in extra] + \
               [{"port": p, "name": n, "added": False} for p, n in PSF.COMMON]

    def refresh_system(self, force=False):
        now = time.monotonic()
        if force or now - self.system_at > SYSTEM_REFRESH:
            self.system_at = now
            found = PSF.system_listeners() - set(self.sp.open_ports())
            if found != self.system:
                self.system = found
                return True
        return False

    def refresh(self):
        self.list.set_items(self.rows())
        n = len(self.sp.open_ports())
        self.b_shut.enabled = n > 0
        self.b_clear.enabled = bool(self.custom())
        self.app.dirty = True

    def say(self, msg, colour=T.DIM):
        self.message = (msg, colour)
        self.app.dirty = True

    # ------------------------------------------------------------ actions
    def tap_port(self, row):
        port = row["port"]
        if not self.sp.is_open(port) and port in self.system:
            self.say(f"{port} is already open: another service on this unit listens there", T.WARN)
            return
        error = self.sp.toggle(port)
        if error:
            self.say(f"{port}: {error}", T.BAD)
        else:
            self.say(f"{port} {'open' if self.sp.is_open(port) else 'shut'}",
                     T.GOOD if self.sp.is_open(port) else T.DIM)
        self.refresh_system(force=True)
        self.refresh()

    def add_ports(self):
        self.keyboard("Ports to open, e.g. 8000,9000-9005", "", self.set_custom)

    def set_custom(self, value):
        try:
            ports = PSF.parse_custom(value)
        except ValueError as e:
            self.say(f"Invalid port list: {e}", T.BAD)
            return
        keep = sorted(set(self.custom()) | set(ports))
        if len(keep) > PSF.MAX_CUSTOM:
            self.say(f"Up to {PSF.MAX_CUSTOM} added ports: clear some first", T.BAD)
            return
        self.cfg.set("portspoof_custom", PSF.custom_to_text(keep))
        self.refresh_system(force=True)
        failed = []
        for port in ports:
            if port in self.system:
                failed.append(f"{port} in use")
                continue
            error = self.sp.open(port)
            if error:
                failed.append(f"{port} {error}")
        if failed:
            self.say("Not opened: " + "; ".join(failed[:3]) + (" …" if len(failed) > 3 else ""), T.WARN)
        else:
            self.say(f"Opened {len(ports)} port{'s' if len(ports) != 1 else ''}", T.GOOD)
        self.refresh()

    def clear_custom(self):
        common = {p for p, _ in PSF.COMMON}
        for port in self.custom():
            if port not in common:
                self.sp.shut(port)
        self.cfg.set("portspoof_custom", "")
        self.say("Added ports shut and removed")
        self.refresh()

    def shut_all(self):
        self.sp.shut_all()
        self.say("All ports shut")
        self.refresh_system(force=True)
        self.refresh()

    # ------------------------------------------------------------ loop
    def on_resume(self):
        self.refresh()

    def update(self):
        changed = self.refresh_system()
        if self.sp.version != self.seen:
            self.seen = self.sp.version
            self.refresh()
            changed = True
        return changed

    # ------------------------------------------------------------ drawing
    def render_row(self, s, r, row, pressed):
        port = row["port"]
        is_open = self.sp.is_open(port)
        info = self.sp.ports.get(port) if is_open else None
        error = self.sp.errors.get(port)
        busy = not is_open and port in self.system
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        if is_open:
            pill, col = "OPEN", T.GOOD
        elif busy:
            pill, col = "IN USE", T.WARN
        else:
            pill, col = "SHUT", T.FAINT
        pw = P(62)
        pr = pygame.Rect(r.right - pw - P(6), r.centery - P(12), pw, P(24))
        if is_open:
            pygame.draw.rect(s, T.tint(col, .30), pr, border_radius=P(12))
        pygame.draw.rect(s, col, pr, P(2), border_radius=P(12))
        text(s, pill, pr.center, 11, col if not is_open else T.FG, True, anchor="center")
        x = r.x + P(10)
        width = pr.x - x - P(8)
        head = f"{port}"
        hr = text(s, head, (x, r.y + P(4)), 16, T.FG, True, mono=True)
        label = " · ".join(x for x in (row["name"], "added" if row["added"] else "") if x)
        text(s, label, (hr.right + P(8), r.y + P(6)), 13,
             T.HEAD, max_w=max(P(20), width - hr.w - P(8)))
        if error and not is_open:
            sub, sc = error, T.BAD
        elif busy:
            sub, sc = "Another service listens here", T.WARN
        elif info and info["hits"]:
            ago = int(time.time() - info["last_at"])
            sub, sc = f"{info['hits']} hit{'s' if info['hits'] != 1 else ''} · last {info['last']} · {ago}s ago", T.GOOD
        elif is_open:
            sub, sc = "Listening · no connections yet", T.DIM
        else:
            sub, sc = "Tap to open", T.FAINT
        text(s, sub, (x, r.y + P(25)), 11, sc, max_w=width)

    def address(self):
        """IPv4 address to scan: the app's cached status, else a fresh lookup (cached for 5 s)."""
        st = getattr(self.app, "status", None) or {}
        if st.get("iface") == self.iface and st.get("ip"):
            return str(st["ip"]).split("/")[0]
        now = time.monotonic()
        cached = getattr(self, "_addr", None)
        if not cached or cached[0] != self.iface or now - cached[2] > 5:
            self._addr = (self.iface, (netutil.ipv4_cidr(self.iface) or "").split("/")[0], now)
        return self._addr[1]

    def draw_body(self, s):
        r = self.sum_r
        pygame.draw.rect(s, T.PANEL, r, border_radius=P(5))
        ip = self.address()
        n = len(self.sp.open_ports())
        where = f"Scan {ip} ({self.iface})" if ip else f"No IPv4 address on {self.iface}"
        if n:
            head, col = f"{n} open · {where}", T.GOOD
        else:
            head, col = f"All shut · {where}", T.FG
        text(s, head, (r.x + P(8), r.y + P(4)), 13, col, True, max_w=r.w - P(16))
        msg, mcol = self.message
        if not msg:
            if self.sp.last:
                lip, lport, at = self.sp.last
                msg, mcol = f"Last hit {lip} → {lport} · {int(time.time() - at)}s ago", T.DIM
            else:
                msg, mcol = "Tap a port to open or shut it. Open ports stay open when you leave.", T.DIM
        text(s, msg, (r.x + P(8), r.y + P(23)), 11, mcol, max_w=r.w - P(16))
