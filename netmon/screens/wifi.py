from ..widgets import clipped_text
from .resultviews import ResultViews
import threading
import time
import zlib

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import wifi as W
from ..widgets import Button, ListView, LogView, ellipsize, signal_bars, text
from .base import Screen

PALETTE = [(0, 168, 232), (72, 204, 122), (242, 182, 52), (236, 84, 84), (170, 120, 255),
           (255, 140, 200), (90, 220, 220), (220, 220, 120)]


class WifiState:
    """Shared scan state so detail/channel screens see the same results."""

    def __init__(self):
        self.bss = []
        self.scanning = False
        self.error = None
        self.when = 0
        self.version = 0


class WifiScreen(ResultViews, Screen):
    result_kind = "wifi"
    title = "Wi-Fi"

    def build(self):
        m = self.m
        self.state = WifiState()
        self.wifs = W.wireless_ifaces()
        cur = self.app.iface
        self.wif = cur if cur in self.wifs else (self.wifs[0] if self.wifs else None)
        self.card = pygame.Rect(m, self.hdr + m, self.W - 2 * m, P(46))
        y = self.card.bottom + m
        specs = [("↻ Scan", self.scan), ("Channels", self.channels), ("Heat map", self.heatmap),
                 ("Hidden…", self.hidden), ("Disconnect", self.disconnect)]
        # Portrait is too narrow for five labels in one row: use rows of three.
        rows = [specs[:3], specs[3:]] if self.portrait else [specs]
        self.btns = {}
        for row in rows:
            n = len(row)
            bw = (self.W - m * (n + 1)) / n
            for i, (label, fn) in enumerate(row):
                self.btns[label] = self.add(Button((int(m + i * (bw + m)), y, int(bw), P(30)), label,
                                                   fn, style="chip", font_size=13))
            y += P(30) + m
        self.list = self.add(ListView((m, y, self.W - 2 * m, self.H - y - m), P(40), self.render_row,
                                      self.open_net, "Tap ↻ Scan to find networks"))
        self.enable_btn = self.add(Button((self.card.right - P(96), self.card.y + P(7), P(90), P(32)),
                                          "Enable", self.enable, style="primary", font_size=14))
        self.enable_btn.visible = False
        self.caps = W.adapter_caps(self.wif) if self.wif else {}
        self.lk = {}
        self.radio = "ok"
        self.msg = None
        self.next_poll = 0
        self.seen = -1
        self.busy = None

    # ---------------------------------------------------------------- actions
    def on_enter(self):
        self.poll()
        if self.wif and self.radio == "ok":
            self.scan()

    def on_resume(self):
        self.next_poll = 0

    def scan(self):
        if not self.wif or self.state.scanning:
            return
        st = self.state
        st.scanning = True
        st.version += 1
        iface = self.wif

        def run():
            bss, err = W.scan(iface)
            st.bss, st.error, st.when = bss, err, time.time()
            st.scanning = False
            st.version += 1
        threading.Thread(target=run, daemon=True).start()

    def enable(self):
        if self.busy:
            return
        self.msg = ("Enabling radio…", T.ACCENT)
        country = self.cfg.get("wifi_country")
        iface = self.wif

        def run(job):
            ok, m = W.enable_radio(iface, country)
            job.emit(m, T.GOOD if ok else T.BAD)
        self.busy = netutil.ThreadJob(run)

    def disconnect(self):
        if self.wif and self.lk.get("connected"):
            W.disconnect(self.wif)
            self.msg = ("Disconnected", T.WARN)
            self.next_poll = 0

    def hidden(self):
        if not self.wif:
            return

        def got_ssid(ssid):
            self.keyboard(f"Password for {ssid} (blank = open)", "",
                          lambda pw: self._connect(ssid, pw, True), allow_empty=True, secret=True)
        self.keyboard("Hidden network name (SSID)", "", got_ssid)

    def _connect(self, ssid, pw, hidden=False):
        self.app.push(WifiNetworkScreen(self.app, self, {"ssid": ssid, "label": ssid, "aps": [],
                                                          "security": "?", "signal": None,
                                                          "connected": False},
                                        autoconnect=(pw or None, hidden)))

    def channels(self):
        cs = ChannelScreen(self.app, self.state)
        cs.caps = self.caps
        self.app.push(cs)

    def heatmap(self):
        from .heatmap import HeatmapSetupScreen
        self.app.push(HeatmapSetupScreen(self.app, self.wif))

    def open_net(self, g):
        self.app.push(WifiNetworkScreen(self.app, self, g))

    # ---------------------------------------------------------------- polling
    def poll(self):
        if not self.wif:
            return
        self.radio = W.radio_state(self.wif)
        self.lk = W.link(self.wif) if self.radio == "ok" else {}
        self.lk["ip"] = netutil.ipv4_cidr(self.wif)

    def update(self):
        changed = False
        if time.time() >= self.next_poll:
            self.next_poll = time.time() + 2
            self.poll()
            changed = True
        if self.busy and not self.busy.running:
            if self.busy.lines:
                self.msg = self.busy.lines[-1]
            self.busy = None
            self.next_poll = 0
            if self.radio != "ok" or not self.state.bss:
                threading.Timer(1.0, self.scan).start()
            changed = True
        if self.state.version != self.seen:
            self.seen = self.state.version
            groups = W.group_by_ssid(self.state.bss, self.lk.get("bssid"))
            self.list.set_items(groups)
            if self.state.error and not self.state.bss:
                self.list.empty = "Scan failed: " + self.state.error
            elif self.state.scanning:
                self.list.empty = "Scanning…"
            else:
                self.list.empty = "No networks found"
            changed = True
        self.btns["↻ Scan"].label = "Scanning…" if self.state.scanning else "↻ Scan"
        self.btns["Disconnect"].enabled = bool(self.lk.get("connected"))
        self.enable_btn.visible = self.radio != "ok" and self.wif is not None
        if self.radio != "ok" and not self.state.bss:
            self.list.empty = "Radio is off — tap Enable to scan"
        return changed

    # ---------------------------------------------------------------- drawing
    def render_row(self, s, r, g, pressed):
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        if g["connected"]:
            pygame.draw.rect(s, T.GOOD, r, P(2), border_radius=P(5))
        f1, f2 = T.font(14, True), T.font(11)
        sig = g["signal"]
        right = f"{sig:.0f} dBm" if sig is not None else ""
        img = f2.render(right, True, T.DIM)
        s.blit(img, img.get_rect(topright=(r.right - P(6), r.y + P(6))))
        signal_bars(s, r.right - P(26), r.y + P(22), sig, 12)
        name = g["label"]
        col = T.FG if g["ssid"] else T.DIM
        clipped_text(s,f1,("✓ " if g["connected"] else "")+name,(r.x+P(8),r.y+P(3)),
                     T.GOOD if g["connected"] else col,r.w-90)
        ch = ",".join(map(str, g["channels"][:4]))
        sub = f"{g['security']} · ch {ch} · {'/'.join(b.split()[0] for b in g['bands'])} GHz"
        if g.get("std"):
            sub += f" · {g['std']}"
        if len(g["aps"]) > 1:
            sub += f" · {len(g['aps'])} APs"
        clipped_text(s,f2,sub,(r.x+P(8),r.y+P(22)),T.DIM,r.w-P(50))

    def draw_body(self, s):
        r = self.card
        pygame.draw.rect(s, T.PANEL, r, border_radius=P(6))
        if not self.wif:
            text(s, "No Wi-Fi adapter found", (r.x + P(10), r.y + P(6)), 15, T.BAD, True)
            text(s, "Plug in a USB Wi-Fi adapter or check the driver.", (r.x + P(10), r.y + P(26)),
                 12, T.DIM, max_w=r.w - P(20))
            return
        lk = self.lk
        tag = self.wif + (" · tap to switch adapter" if len(self.wifs) > 1 else "")
        if self.radio != "ok":
            text(s, "Radio is off" + (" (hardware switch)" if self.radio == "hard" else ""),
                 (r.x + P(10), r.y + P(5)), 15, T.WARN, True, max_w=r.w - P(110))
            text(s, f"Sets country {self.cfg.get('wifi_country')} & unblocks · {tag}",
                 (r.x + P(10), r.y + P(26)), 11, T.DIM, max_w=r.w - P(110))
        elif lk.get("connected"):
            signal_bars(s, r.x + P(8), r.y + P(8), lk.get("signal"), 14)
            text(s, lk.get("ssid", "?"), (r.x + P(30), r.y + P(4)), 16, T.GOOD, True, max_w=r.w - P(110))
            text(s, f"{lk.get('signal', '?')} dBm", (r.right - P(8), r.y + P(6)), 13, T.FG, True,
                 anchor="topright")
            std = f"{lk['std']} · " if lk.get("std") else ""
            sub = f"ch {lk.get('channel', '?')} {lk.get('band', '')} · {std}" \
                  f"{(lk.get('tx_rate') or '?').split(' MBit')[0]} Mb/s · {lk.get('ip') or 'no IP'}"
            if self.msg:
                sub, c = self.msg
            else:
                c = T.DIM
            text(s, sub, (r.x + P(8), r.y + P(26)), 12, c, max_w=r.w - P(16))
        else:
            text(s, f"Not connected · {tag}", (r.x + P(10), r.y + P(5)), 15, T.FG, True,
                 max_w=r.w - P(20))
            cap = self.caps.get("summary") or ""
            sub, c = self.msg or ((f"Adapter: {cap}" if cap else "Tap a network to connect or survey it"),
                                  T.DIM)
            text(s, sub, (r.x + P(10), r.y + P(26)), 12, c, max_w=r.w - P(20))

    def touch_ev(self, ev):
        # tapping the status card cycles between Wi-Fi adapters (e.g. onboard + USB dongle)
        if ev[0] == "down" and len(self.wifs) > 1 and self.card.collidepoint(ev[1], ev[2]) \
                and not (self.enable_btn.visible and self.enable_btn.rect.collidepoint(ev[1], ev[2])):
            self.wif = self.wifs[(self.wifs.index(self.wif) + 1) % len(self.wifs)]
            self.caps = W.adapter_caps(self.wif)
            self.state.bss = []
            self.state.version += 1
            self.msg = (f"Using adapter {self.wif}", T.ACCENT)
            self.next_poll = 0
            self.scan()
            return
        super().touch_ev(ev)


class WifiNetworkScreen(Screen):
    """Details for one SSID (every BSSID heard) plus connect / disconnect / forget."""

    def __init__(self, app, parent, group, autoconnect=None):
        self.parent = parent
        self.g = group
        self.title = group["label"]
        self.autoconnect = autoconnect
        super().__init__(app)

    def build(self):
        m = self.m
        y = self.hdr + m
        self.saved = self.g["ssid"] in W.saved_networks() if self.g["ssid"] else False
        specs = [("Connect", self.connect, "primary")]
        if self.g["connected"]:
            specs = [("Disconnect", self.disconnect, "stop")]
        specs.append(("Forget", self.forget, "chip"))
        specs.append(("Use for tests", self.use_for_tests, "chip"))
        n = len(specs)
        bw = (self.W - m * (n + 1)) / n
        self.btns = {}
        for i, (label, fn, st) in enumerate(specs):
            self.btns[label] = self.add(Button((int(m + i * (bw + m)), y, int(bw), P(34)), label, fn,
                                               style=st, font_size=14))
        self.btns["Forget"].enabled = self.saved
        y += P(34) + m
        self.log = self.add(LogView((m, y, self.W - 2 * m, self.H - y - m), size=12,
                                    cont_indent=4))
        self.job = None
        self.idx = 0
        self.fill()

    def on_enter(self):
        if self.autoconnect:
            pw, hidden = self.autoconnect
            self._start(pw, hidden)

    def fill(self):
        g = self.g
        L = self.log
        L.clear()
        sec = g["security"]
        L.append(f"Security: {sec}" + (f" · {g['std']}" if g.get("std") else "") +
                 ("   (saved)" if self.saved else ""), T.HEAD)
        caps = W.adapter_caps(self.parent.wif) if self.parent.wif else {}
        if caps.get("summary"):
            L.append(f"Your adapter: {caps['summary']}", T.DIM)
        bands = set(b["band"] for b in g["aps"])
        if bands == {"6 GHz"} and not caps.get("six_ghz_usable"):
            L.append("This network is 6 GHz only and this adapter can't use 6 GHz "
                     + ("(blocked by the Wi-Fi country setting)." if caps.get("six_ghz") else
                        "(needs a Wi-Fi 6E adapter)."), T.WARN)
        if "6 GHz" in bands:
            L.append("6 GHz requires WPA3 (or OWE); WPA2-only devices can't join it.", T.DIM)
        if sec.endswith("-Ent"):
            L.append("Enterprise (802.1X) login isn't supported from the touch UI.", T.WARN)
        if not g["aps"]:
            return
        L.append(f"{len(g['aps'])} access point(s) heard:", T.DIM)
        for ap in g["aps"]:
            vend = netutil.oui_vendor(ap["bssid"])
            col = T.GOOD if ap["associated"] else T.FG
            L.append(f"{'● ' if ap['associated'] else ''}{ap['bssid']}" +
                     (f"  {vend[:22]}" if vend else ""), col)
            bits = [f"{ap['signal']:.0f} dBm" if ap["signal"] is not None else "?",
                    f"ch {ap['channel']} ({ap['band']}, {ap['width']} MHz)"]
            if ap.get("std"):
                bits.append(ap["std"])
            if ap["stations"] is not None:
                bits.append(f"{ap['stations']} clients")
            if ap["util"] is not None:
                bits.append(f"util {ap['util']}%")
            L.append("    " + " · ".join(bits), T.DIM)
        if self.g["connected"] and self.parent.wif:
            L.append("", None)
            L.append("── Current link ──", T.HEAD)
            for k, v in W.station_info(self.parent.wif):
                L.append(f"{k:<15} {v}")

    def connect(self):
        if self.job and self.job.running:
            return
        sec = self.g["security"]
        if sec.endswith("-Ent"):
            return
        if sec == "Open" or self.saved:
            self._start(None)
        else:
            self.keyboard(f"Password for {self.g['ssid']}", "", lambda pw: self._start(pw),secret=True)

    def _start(self, pw, hidden=False):
        iface = self.parent.wif
        if not iface:
            return
        if pw is not None and 0 < len(pw) < 8 and self.g["security"] != "WEP":
            self.log.append("WPA passwords are at least 8 characters.", T.BAD)
            return
        self.job = netutil.ThreadJob(W.connect, iface, self.g["ssid"], pw, hidden)
        self.idx = 0
        self.log.append("", None)

    def disconnect(self):
        W.disconnect(self.parent.wif)
        self.log.append("Disconnected.", T.WARN)
        self.parent.next_poll = 0

    def forget(self):
        if W.forget(self.g["ssid"]):
            self.log.append("Saved network removed.", T.WARN)
            self.saved = False
            self.btns["Forget"].enabled = False

    def use_for_tests(self):
        self.cfg.set("interface", self.parent.wif)
        self.app.refresh_status()
        self.log.append(f"All tools now use {self.parent.wif}. (Interfaces screen → Auto to "
                        "switch back.)", T.GOOD)

    def update(self):
        if not self.job:
            return False
        new = self.job.lines[self.idx:]
        if new:
            self.idx += len(new)
            self.log.extend(new)
            if not self.job.running:
                self.parent.next_poll = 0
                self.parent.scan()
            return True
        return False


class ChannelScreen(Screen):
    """Classic Wi-Fi analyser: each AP drawn as a curve over the channels it occupies."""
    title = "Channels"

    def __init__(self, app, state):
        self.state = state
        super().__init__(app)

    def build(self):
        m = self.m
        self.band = "2.4 GHz"
        self.btn = self.add(Button((self.W - m - P(90), self.hdr + m, P(90), P(28)), "2.4 GHz",
                                   self.toggle, style="chip", font_size=13))
        self.plot = pygame.Rect(m + P(26), self.hdr + 2 * m + P(28), self.W - 2 * m - P(30),
                                self.H - self.hdr - 3 * m - P(28) - P(34))
        self.seen = -1

    BANDS = ["2.4 GHz", "5 GHz", "6 GHz"]

    def toggle(self):
        self.band = self.BANDS[(self.BANDS.index(self.band) + 1) % len(self.BANDS)]
        self.btn.label = self.band
        self.seen = -1

    def update(self):
        if self.state.version != self.seen:
            self.seen = self.state.version
            return True
        return False

    def draw_body(self, s):
        p = self.plot
        aps = [b for b in self.state.bss if b["band"] == self.band and b["signal"] is not None]
        counts = {}
        for b in aps:
            counts[b["channel"]] = counts.get(b["channel"], 0) + 1
        if self.band == "2.4 GHz":
            chans = list(range(1, 14))
            lo, hi = -1, 15
            span = 2            # 20 MHz ≈ ±2 channels
        else:
            chans = sorted(counts) or [36, 40, 44, 48]
            lo, hi = chans[0] - 4, chans[-1] + 4
            span = 2
        text(s, f"{len(aps)} APs on {self.band}  (×n = APs per channel)" +
             ("  (scanning…)" if self.state.scanning else ""), (self.m + P(2), self.hdr + P(10)), P(13),
             T.FG, True)
        pygame.draw.rect(s, T.LOG_BG, p)
        y_of = lambda dbm: p.bottom - (max(-95, min(-25, dbm)) + 95) / 70 * p.h
        x_of = lambda ch: p.x + (ch - lo) / (hi - lo) * p.w
        for dbm in (-30, -50, -70, -90):
            y = y_of(dbm)
            pygame.draw.line(s, T.PANEL, (p.x, y), (p.right, y))
            text(s, str(dbm), (p.x - P(3), y), 10, T.DIM, anchor="midright")
        for ch in chans if self.band == "2.4 GHz" else sorted(counts):
            x = x_of(ch)
            pygame.draw.line(s, T.PANEL, (x, p.y), (x, p.bottom))
            c = counts.get(ch, 0)
            text(s, str(ch), (x, p.bottom + P(3)), 11, T.FG if c else T.DIM, anchor="midtop")
            if c:
                text(s, f"×{c}", (x, p.bottom + P(16)), 10, T.WARN if c > P(3) else T.DIM,
                     anchor="midtop")
        clip = s.get_clip()
        s.set_clip(p)
        labels = []
        for i, b in enumerate(sorted(aps, key=lambda b: b["signal"])):
            col = PALETTE[zlib.crc32((b["ssid"] or b["bssid"]).encode()) % len(PALETTE)]
            w = span * (b["width"] // 20) if self.band != "2.4 GHz" else span * (2 if b["width"] >= 40 else 1)
            ch = b["channel"]
            pts = [(x_of(ch - w), p.bottom), (x_of(ch - w + 0.7), y_of(b["signal"])),
                   (x_of(ch + w - 0.7), y_of(b["signal"])), (x_of(ch + w), p.bottom)]
            pygame.draw.lines(s, col, False, pts, P(2))
            labels.append((b["ssid"] or "(hidden)", x_of(ch), y_of(b["signal"]) - P(2), col))
        placed = []
        for name, x, y, col in reversed(labels[-8:]):        # strongest first
            img = T.font(10, True).render(name[:14], True, col)
            r = img.get_rect(midtop=(x, max(p.y + P(1), y - P(12))))
            r.clamp_ip(p)
            while any(r.colliderect(q) for q in placed) and r.bottom < p.bottom - 12:
                r.y += P(11)
            placed.append(r)
            s.blit(img, r)
        s.set_clip(clip)
        if not aps:
            caps = getattr(self, "caps", None) or {}
            have = caps.get("bands", {}).get(self.band, {}).get("enabled")
            if caps.get("bands") and not have:
                why = ("blocked by the Wi-Fi country setting" if self.band in caps.get("bands", {})
                       else "not supported by this adapter")
                msg = f"{self.band}: {why}" + (" (needs a Wi-Fi 6E adapter)" if self.band == "6 GHz"
                                                 and "country" not in why else "")
            else:
                msg = "No APs on this band. Scan from the Wi-Fi screen."
            text(s, msg, p.center, 12, T.DIM, anchor="center", max_w=p.w - P(10))
