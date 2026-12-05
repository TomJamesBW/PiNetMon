from ..widgets import clipped_text
import time

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..widgets import Button, ListView, ellipsize, text
from .base import Screen

KIND_ICON = {"ethernet": "⇄", "wifi": "≋", "other": "·"}


def describe(d):
    """Build (title, subtitle, dot colour) for one interface dict from list_ifaces()."""
    n = d["name"]
    li = netutil.link_info(n)
    ip = netutil.ipv4_cidr(n)
    title = f"{n}  ·  {d['label']}"
    if d["product"]:
        title += f" ({d['product']})"
    if d["kind"] == "wifi":
        from ..tools import wifi as Wf
        caps = Wf.adapter_caps(n)
        if caps.get("std"):
            title += f" · {caps['std']}"
    if not li.get("carrier"):
        state = "down" if li.get("oper") == "down" else "no link"
        return title, f"{state}" + (f" · {d['driver']}" if d["driver"] else ""), T.BAD
    bits = []
    if li.get("speed"):
        bits.append(f"{li['speed']} Mb/s {li.get('duplex', '')}".strip())
    if d["kind"] == "wifi":
        from ..tools import wifi
        lk = wifi.link(n)
        if lk.get("ssid"):
            bits.append(f"{lk['ssid']} {lk.get('signal', '')} dBm".strip())
    bits.append(ip or "no IP")
    return title, " · ".join(bits), T.GOOD if ip else T.WARN


class InterfaceScreen(Screen):
    title = "Interfaces"

    def build(self):
        m = self.m
        bh = P(36)
        y_btn = self.H - m - bh
        self.list = self.add(ListView((m, self.hdr + m, self.W - 2 * m, y_btn - self.hdr - 3 * m - P(16)),
                                      P(46), self.render_row, self.select, "No interfaces found"))
        self.msg_r = pygame.Rect(m, y_btn - m - P(16), self.W - 2 * m, P(16))
        w = (self.W - 4 * m) // 3
        self.add(Button((m, y_btn, w, bh), "IP settings…", self.ipsettings, style="primary",
                        font_size=14))
        self.add(Button((2 * m + w, y_btn, w, bh), "↻ Renew DHCP", self.renew, font_size=14))
        self.add(Button((3 * m + 2 * w, y_btn, self.W - 4 * m - 2 * w, bh), "≋ Wi-Fi…", self.wifi,
                        font_size=14))
        self.msg = ("Auto uses any wired port with link (onboard first, then USB).", T.DIM)
        self.next = 0
        self.job = None

    def update(self):
        changed = False
        if self.job is not None and not self.job.running and self.job.lines:
            t, c = self.job.lines[-1]
            self.msg = (t, c)
            self.job = None
            self.next = 0
            changed = True
        if time.time() >= self.next:
            self.next = time.time() + 2
            self.refresh()
            changed = True
        return changed

    def refresh(self):
        cur = self.cfg.get("interface")
        auto_now = netutil.pick_auto() if cur == "auto" else None
        items = [{"key": "auto", "title": "Auto  ·  any Ethernet with link",
                  "sub": f"using {auto_now}" if auto_now else "picks onboard or USB Ethernet",
                  "dot": T.ACCENT, "icon": "★", "sel": cur == "auto"}]
        for d in netutil.list_ifaces():
            title, sub, dot = describe(d)
            items.append({"key": d["name"], "title": title, "sub": sub, "dot": dot,
                          "icon": KIND_ICON[d["kind"]], "sel": cur == d["name"]})
        self.list.set_items(items)

    def render_row(self, s, r, it, pressed):
        bg = T.PANEL2 if pressed else T.PANEL
        pygame.draw.rect(s, bg, r, border_radius=P(5))
        if it["sel"]:
            pygame.draw.rect(s, T.CAT, r, P(2), border_radius=P(6))
        text(s, it["icon"], (r.x + P(14), r.centery), 18, it["dot"], True, anchor="center")
        f1, f2 = T.font(14, True), T.font(12)
        clipped_text(s,f1,it["title"],(r.x+P(30),r.y+P(5)),T.FG,r.w-P(40))
        clipped_text(s,f2,it["sub"],(r.x+P(30),r.y+P(24)),T.DIM,r.w-P(40))
        if it["sel"]:
            text(s, "✓", (r.right - P(8), r.y + P(4)), 14, T.ACCENT, True, anchor="topright")

    def select(self, it):
        self.cfg.set("interface", it["key"])
        self.app.refresh_status()
        self.msg = (f"Tools now use {self.app.iface}" +
                    (" (auto)" if it["key"] == "auto" else ""), T.GOOD)
        self.refresh()

    def renew(self):
        if self.job is not None:
            return
        iface = self.app.iface
        self.msg = (f"Renewing DHCP on {iface}…", T.ACCENT)

        def run(job):
            ok, out = netutil.renew_dhcp(iface)
            time.sleep(2)
            ip = netutil.ipv4_cidr(iface)
            job.emit(f"{iface}: {ip or 'no IP yet'} — {out}"[:120], T.GOOD if ok and ip else T.WARN)
        self.job = netutil.ThreadJob(run)

    def ipsettings(self):
        from .ipconfig import IpConfigScreen
        self.app.push(IpConfigScreen(self.app))

    def on_resume(self):
        self.next = 0

    def wifi(self):
        from .wifi import WifiScreen
        self.app.push(WifiScreen(self.app))

    def draw_body(self, s):
        t, c = self.msg
        text(s, t, (self.msg_r.x + P(2), self.msg_r.y), 12, c, max_w=self.msg_r.w - P(4))
