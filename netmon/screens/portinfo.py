from ..widgets import clipped_text
from .resultviews import ResultViews
import re
import time

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools.portinfo import PortScan
from ..widgets import Button, LogView, ellipsize, text
from .base import Screen

DURATIONS = [65, 35, 125, 300]


class PortInfoScreen(ResultViews, Screen):
    result_kind = "portinfo"
    title = "Port Info"

    def build(self):
        m, W = self.m, self.W
        y = self.hdr + m
        self.scan = None
        self.seen = -1
        self.last_build = 0
        pref = self.cfg.get("port_listen_seconds")
        self.dur_i = DURATIONS.index(pref) if pref in DURATIONS else 0
        bw = P(92)
        self.btn_go = self.add(Button((W - m - bw, y, bw, P(34)), "↻ Rescan", self.rescan,
                                      style="primary", font_size=15))
        self.btn_dur = self.add(Button((W - 2 * m - bw - P(74), y, P(74), P(34)), "", self.cycle_dur,
                                       style="chip", font_size=13))
        self.btn_blink = self.add(Button((m, y, P(68), P(34)), "Blink", self.blink,
                                         style="chip", font_size=14))
        y += P(34) + m
        self.status_r = pygame.Rect(m, y, W - 2 * m, P(32))
        y += P(32) + m
        # Result cards now carry the summary; avoid repeating it above the viewport.
        self.sum_r = pygame.Rect(m,y,W-2*m,0)
        self.log = self.add(LogView((m, y, W - 2 * m, self.H - y - m), size=12, cont_indent=17))
        self._dur_label()

    def _dur_label(self):
        self.btn_dur.label = f"{DURATIONS[self.dur_i]}s"

    def cycle_dur(self):
        self.dur_i = (self.dur_i + 1) % len(DURATIONS)
        self._dur_label()
        self.cfg.set("port_listen_seconds", DURATIONS[self.dur_i])

    def on_enter(self):
        self.rescan()

    def blink(self):
        from .blink import BlinkScreen
        self.app.push(BlinkScreen(self.app, self.scan.iface if self.scan else self.iface))

    def on_exit(self):
        if self.scan:
            self.scan.stop()

    def rescan(self):
        if self.scan:
            self.scan.stop()
        self.scan = PortScan(self.iface, DURATIONS[self.dur_i])
        self.scan.start()
        self.seen = -1
        self.log.set_lines([], keep_scroll=False)

    def update(self):
        self.btn_blink.enabled = not netutil.is_wireless(self.scan.iface if self.scan else self.iface)
        if not self.scan:
            return False
        now = time.time()
        changed = False
        if self.scan.version != self.seen and now - self.last_build > 0.4:
            self.seen = self.scan.version
            self.last_build = now
            self.log.set_lines(self.scan.lines(T))
            changed = True
        if self.scan.running and int(now * 2) != getattr(self, "_tick", None):
            self._tick = int(now * 2)
            changed = True
        return changed

    def draw_body(self, s):
        sc = self.scan
        sr = self.status_r
        if sc:
            sn = sc.sniffer
            if sc.running:
                el = int(sn.elapsed())
                l1 = f"Listening {el}/{sc.duration}s"
                col = T.ACCENT
                frac = min(1.0, sn.elapsed() / sc.duration)
                pygame.draw.rect(s, T.PANEL, (sr.x, sr.bottom - P(2), sr.w, P(3)))
                pygame.draw.rect(s, T.ACCENT, (sr.x, sr.bottom - P(2), int(sr.w * frac), P(3)))
            else:
                l1, col = "Scan complete", T.GOOD
            text(s, l1, (sr.x + P(2), sr.y + P(1)), 13, col, True, max_w=sr.w)
            flags = [("LLDP", bool(sn.lldp or any(n["via"] == "LLDP" for n in (sc.lldpd or [])))),
                     ("CDP", bool(sn.cdp or any("CDP" in n["via"] for n in (sc.lldpd or [])))),
                     ("STP", bool(sn.stp))]
            x = sr.x + P(2)
            for name, ok in flags:
                r = text(s, ("✓" if ok else "·") + name, (x, sr.y + P(16)), 11,
                         T.GOOD if ok else T.DIM, True)
                x = r.right + P(8)
        if self.sum_r.h == 0:
            return
        # summary card
        r = self.sum_r
        pygame.draw.rect(s, T.PANEL, r, border_radius=P(6))
        if not sc:
            return
        sm = sc.summary()
        li = netutil.link_info(self.iface)
        if sc.wireless:
            return self.draw_wifi_summary(s, r, sc, li)
        sw = sm["name"] or ("waiting for LLDP/CDP…" if sc.running else "not advertised")
        port = sm["port"] or ""
        if sm["port_descr"] and sm["port_descr"] != port:
            port = f"{port} ({sm['port_descr']})" if port else sm["port_descr"]
        if sm["vlan"]:
            vl = f"{sm['vlan']}" + (f" {sm['vlan_name']}" if sm["vlan_name"] else "")
            if sm["vlan_src"] == "STP":
                vl += " (from STP)"
        else:
            vl = "unknown yet" if sc.running else "not advertised"
        if sm["voice_vlan"]:
            vl += f"   Voice {sm['voice_vlan']}"
        if sm["tagged"]:
            vl += "   Tagged: " + ",".join(map(str, sm["tagged"][:8]))
        if li.get("carrier"):
            ln = f"{li.get('speed') or '?'} Mb/s {li.get('duplex', '').title()}"
            if sm["mau"]:
                m2 = re.match(r"(\d+)BASE\S*\s+(full|half)", sm["mau"], re.I)
                ln += f" · switch {m2.group(1)}/{m2.group(2).title()}" if m2 else f" · {sm['mau']}"
        else:
            ln = "no link"
        rows = [("Switch", sw, T.FG if sm["name"] else T.DIM), ("Port", port or "–", T.FG),
                ("VLAN", vl, T.FG if sm["vlan"] else T.DIM), ("Link", ln, T.FG)]
        if sm["poe"]:
            rows[3] = ("Link", ln + f" · PoE {sm['poe'].split(' (')[0].replace(' allocated', '')}", T.FG)
        if self.portrait:
            rows.append(("Mgmt IP", sm["mgmt"] or "–", T.FG))
        elif sm["mgmt"] and sm["name"]:
            rows[0] = ("Switch", f"{sw}  ({sm['mgmt']})", T.FG)
        f_lab = T.font(12, True)
        f_val = T.font(13, True)
        y = r.y + P(5)
        for lab, val, col in rows:
            s.blit(f_lab.render(lab, True, T.DIM), (r.x + P(8), y + P(1)))
            clipped_text(s,f_val,val,(r.x+P(68),y),col,r.w-P(76))
            y += P(17)

    def draw_wifi_summary(self, s, r, sc, li):
        lk = sc.wifi
        ip = netutil.ipv4_cidr(self.iface) or "no IP"
        gw = netutil.gateway_for(self.iface) or "–"
        if lk.get("connected"):
            vend = netutil.oui_vendor(lk.get("bssid", ""))
            rows = [("Wi-Fi", f"{lk.get('ssid', '?')}", T.GOOD),
                    ("AP", f"{lk.get('bssid', '?')}" + (f" {vend[:18]}" if vend else ""), T.FG),
                    ("Channel", f"{lk.get('channel', '?')} · {lk.get('band', '')} · "
                                + (f"{lk['std']} · " if lk.get("std") else "") +
                                f"{lk.get('signal', '?')} dBm · "
                                f"{(lk.get('tx_rate') or '?').split(' MBit')[0]} Mb/s", T.FG),
                    ("IP", f"{ip} · GW {gw}", T.FG)]
        else:
            rows = [("Wi-Fi", "reading link…" if not sc.sections else "not associated", T.DIM),
                    ("AP", "–", T.DIM), ("Channel", "–", T.DIM), ("IP", ip, T.FG)]
        f_lab, f_val = T.font(12, True), T.font(13, True)
        y = r.y + P(5)
        for lab, val, col in rows:
            s.blit(f_lab.render(lab, True, T.DIM), (r.x + P(8), y + P(1)))
            clipped_text(s,f_val,val,(r.x+P(68),y),col,r.w-P(76))
            y += P(17)
