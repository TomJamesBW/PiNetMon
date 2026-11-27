from ..widgets import clipped_text
import time

import pygame

from .. import theme as T
from ..tools import bluetooth as B
from ..widgets import Button, ListView, LogView, ellipsize, signal_bars, text
from .base import Screen

FILTERS = ["All", "Beacons", "Trackers", "BLE", "Classic", "Named"]
SORTS = ["Signal", "Name", "Newest", "Address"]
STALE = 30


def ago(t):
    s = int(time.time() - t)
    return "now" if s < 2 else (f"{s}s" if s < 120 else f"{s // 60}m")


def tag_color(tag):
    if tag == "tracker" or "Find My" in tag or "Tile" in tag or "SmartTag" in tag:
        return T.WARN
    if tag.startswith(("iBeacon", "Eddystone", "AltBeacon")):
        return T.ACCENT
    return T.DIM


class BluetoothScreen(Screen):
    title = "Bluetooth"

    def build(self):
        m = self.m
        y = self.hdr + m
        self.scanner = None
        self.f_i = 0
        self.s_i = 0
        specs = [("■ Stop", self.toggle, "stop"), ("Show: All", self.cycle_filter, "chip"),
                 ("Sort: Signal", self.cycle_sort, "chip"), ("Clear", self.clear, "chip")]
        n = len(specs)
        bw = (self.W - m * (n + 1)) / n
        self.btns = []
        for i, (label, fn, st) in enumerate(specs):
            self.btns.append(self.add(Button((int(m + i * (bw + m)), y, int(bw), 30), label, fn,
                                             style=st, font_size=13)))
        self.b_go, self.b_filter, self.b_sort, _ = self.btns
        y += 30 + m
        cw = 118 if not self.portrait else 104
        self.sum_r = pygame.Rect(m, y + 3, self.W - 3 * m - cw, 16)
        self.b_adapter = self.add(Button((self.W - m - cw, y, cw, 22), "Adapter", self.cycle_adapter,
                                         style="chip", font_size=12))
        y += 22 + m
        self.list = self.add(ListView((m, y, self.W - 2 * m, self.H - y - m), 40, self.render_row,
                                      self.open_dev, "Starting Bluetooth scan…"))
        self.seen = -1
        self.next = 0

    # ---------------------------------------------------------------- lifecycle
    def on_enter(self):
        self.start()

    def on_exit(self):
        if self.scanner:
            self.scanner.stop()

    def start(self, keep=True):
        if self.scanner and self.scanner.is_alive():
            return
        old = self.scanner.devices if (self.scanner and keep) else {}
        self.scanner = B.BtScanner(adapter_pref=self.cfg.get("bt_adapter"))
        self.scanner.devices = old
        self.scanner.start()
        self.seen = -1

    def cycle_adapter(self):
        """Auto -> each adapter (by MAC) -> Auto. Restarts the scan on the chosen radio."""
        adapters = (self.scanner.adapters if self.scanner and self.scanner.adapters
                    else B.list_adapters())
        opts = ["auto"] + [a["address"] for a in adapters]
        cur = self.cfg.get("bt_adapter")
        nxt = opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else "auto"
        self.cfg.set("bt_adapter", nxt)
        was_running = self.scanner is not None and self.scanner.is_alive()
        if self.scanner:
            self.scanner.stop()
            self.scanner.join(2)       # let it StopDiscovery before the new scan starts
        if was_running or self.scanner is None:
            self.start(keep=False)
        else:
            self.scanner.devices = {}
        self.seen = -1

    def adapter_text(self):
        sc = self.scanner
        auto = self.cfg.get("bt_adapter") == "auto"
        if sc and sc.adapter and sc.adapter.get("label"):
            return ("Auto: " if auto else "") + sc.adapter["label"]
        return "Auto" if auto else self.cfg.get("bt_adapter")[-8:]

    def toggle(self):
        if self.scanner and self.scanner.is_alive():
            self.scanner.stop()
        else:
            self.start()

    def clear(self):
        if self.scanner:
            self.scanner.devices = {}
            self.scanner.started = time.time()
            self.seen = -1

    def cycle_filter(self):
        self.f_i = (self.f_i + 1) % len(FILTERS)
        self.b_filter.label = "Show: " + FILTERS[self.f_i]
        self.seen = -1

    def cycle_sort(self):
        self.s_i = (self.s_i + 1) % len(SORTS)
        self.b_sort.label = "Sort: " + SORTS[self.s_i]
        self.seen = -1

    def open_dev(self, dev):
        self.app.push(BtDeviceScreen(self.app, self, dev.address))

    # ---------------------------------------------------------------- data
    def visible_devices(self):
        devs = list(self.scanner.devices.values()) if self.scanner else []
        f = FILTERS[self.f_i]
        if f == "Beacons":
            devs = [d for d in devs if d.cls["beacon"]]
        elif f == "Trackers":
            devs = [d for d in devs if d.cls["tracker"]]
        elif f == "BLE":
            devs = [d for d in devs if d.cls["kind"] in ("le", "dual")]
        elif f == "Classic":
            devs = [d for d in devs if d.cls["kind"] in ("classic", "dual")]
        elif f == "Named":
            devs = [d for d in devs if d.name]
        srt = SORTS[self.s_i]
        if srt == "Signal":
            devs.sort(key=lambda d: (time.time() - d.last > STALE, -(d.rssi if d.rssi is not None else -200)))
        elif srt == "Name":
            devs.sort(key=lambda d: (not d.name, (d.name or d.address).lower()))
        elif srt == "Newest":
            devs.sort(key=lambda d: -d.first)
        else:
            devs.sort(key=lambda d: d.address)
        return devs

    def update(self):
        sc = self.scanner
        if sc is None:
            return False
        running = sc.is_alive()
        al = self.adapter_text() + " ▸"
        if al != self.b_adapter.label:
            self.b_adapter.label = al
        label, style = ("■ Stop", "stop") if running else ("▶ Scan", "primary")
        changed = label != self.b_go.label
        self.b_go.label, self.b_go.style = label, style
        now = time.time()
        if sc.version != self.seen or now >= self.next:
            self.seen = sc.version
            self.next = now + 1
            self.list.set_items(self.visible_devices())
            if sc.error:
                self.list.empty = sc.error
            elif not sc.devices:
                self.list.empty = "Scanning… (devices appear as they advertise)" if running \
                    else "No devices found"
            else:
                self.list.empty = f"No devices match '{FILTERS[self.f_i]}'"
            changed = True
        return changed

    # ---------------------------------------------------------------- drawing
    def render_row(self, s, r, d, pressed):
        stale = time.time() - d.last > STALE
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=5)
        f1, f2, f3 = T.font(14, True), T.font(11), T.font(10, True)
        rssi = d.rssi
        img = f2.render(f"{rssi} dBm" if rssi is not None else "–", True, T.DIM)
        s.blit(img, img.get_rect(topright=(r.right - 6, r.y + 5)))
        signal_bars(s, r.right - 26, r.y + 22, None if stale else rssi, 12)
        name = d.name or "(no name)"
        col = T.DIM if stale or not d.name else T.FG
        x = r.x + 8
        name_r=clipped_text(s,f1,name,(x,r.y+3),col,r.w*0.45)
        x += name_r.w + 6
        for tag in d.cls["tags"]:
            if tag == "tracker":
                continue
            ti = f3.render(tag, True, T.BG)
            tr = pygame.Rect(x, r.y + 5, ti.get_width() + 8, 15)
            if tr.right > r.right - 70:
                break
            pygame.draw.rect(s, tag_color(tag), tr, border_radius=4)
            s.blit(ti, (tr.x + 4, tr.y + 1))
            x = tr.right + 4
        c = d.cls
        bits = [d.address]
        if c["vendor"]:
            bits.append(c["vendor"])
        elif c["dev_type"]:
            bits.append(c["dev_type"])
        dist = B.distance(rssi, B.tx_at_1m(d.props, c))
        if dist is not None:
            bits.append(f"~{dist} m")
        bits.append(ago(d.last))
        clipped_text(s,f2," · ".join(bits),(r.x+8,r.y+22),T.DIM,r.w-40)

    def draw_body(self, s):
        sc = self.scanner
        r = self.sum_r
        if not sc:
            return
        devs = list(sc.devices.values())
        n_b = sum(1 for d in devs if d.cls["beacon"])
        n_t = sum(1 for d in devs if d.cls["tracker"])
        el = int(time.time() - sc.started)
        if sc.error:
            txt, col = "Bluetooth unavailable", T.BAD
        elif sc.is_alive():
            txt, col = f"Scanning {el // 60}:{el % 60:02d}", T.ACCENT
        else:
            txt, col = "Stopped", T.DIM
        if not sc.error:
            txt += f" · {len(devs)} devices · {n_b} beacons · {n_t} trackers"
        if sc.note:
            txt, col = sc.note, T.WARN
        text(s, txt, (r.x + 2, r.y), 12, col, True, max_w=r.w - 4)


class BtDeviceScreen(Screen):
    def __init__(self, app, parent, address):
        self.parent = parent
        self.addr = address
        dev = parent.scanner.devices.get(address)
        self.title = (dev.name if dev and dev.name else address)
        super().__init__(app)

    def build(self):
        m = self.m
        self.card = pygame.Rect(m, self.hdr + m, self.W - 2 * m, 74)
        y = self.card.bottom + m
        self.log = self.add(LogView((m, y, self.W - 2 * m, self.H - y - m), size=12,
                                    cont_indent=15))
        self.next = 0
        self.seen_upd = -1

    def dev(self):
        sc = self.parent.scanner
        return sc.devices.get(self.addr) if sc else None

    def update(self):
        d = self.dev()
        if d is None:
            return False
        now = time.time()
        if d.updates != self.seen_upd or now >= self.next:
            self.seen_upd = d.updates
            self.next = now + 1
            kv = B.details(d.props, d.cls)
            kv[2:2] = [("First seen", f"{time.strftime('%H:%M:%S', time.localtime(d.first))}"),
                       ("Last seen", ("just now" if ago(d.last) == "now" else f"{ago(d.last)} ago")
                        + f" · {d.updates} updates")]
            lines = []
            for k, v in kv:
                if k.startswith("──"):
                    lines.append((k + " ──", T.HEAD))
                elif not k and not v:
                    lines.append(("", None))
                else:
                    lines.append((f"{k:<14} {v}", None))
            self.log.set_lines(lines)
            return True
        return False

    def draw_body(self, s):
        d = self.dev()
        r = self.card
        pygame.draw.rect(s, T.PANEL, r, border_radius=6)
        if d is None:
            text(s, "Device no longer in scan results", r.center, 13, T.DIM, anchor="center")
            return
        rssi = d.rssi
        stale = time.time() - d.last > STALE
        signal_bars(s, r.x + 8, r.y + 8, None if stale else rssi, 14)
        tags = ", ".join(t for t in d.cls["tags"] if t != "tracker") or \
            {"le": "BLE", "classic": "Classic", "dual": "Dual mode"}[d.cls["kind"]]
        text(s, tags, (r.x + 30, r.y + 6), 13, T.WARN if d.cls["tracker"] else T.ACCENT, True,
             max_w=r.w - 150)
        text(s, f"{rssi} dBm" if rssi is not None else "– dBm", (r.right - 8, r.y + 3), 20,
             T.DIM if stale else T.FG, True, anchor="topright")
        dist = B.distance(rssi, B.tx_at_1m(d.props, d.cls))
        if dist is not None:
            text(s, f"≈ {dist} m (rough)", (r.right - 8, r.y + 27), 11, T.DIM, anchor="topright")
        g = pygame.Rect(r.x + 8, r.y + 30, r.w - 110, r.h - 36)
        pygame.draw.rect(s, T.LOG_BG, g)
        hist = [v for _, v in d.rssi_hist][-(g.w // 3):]
        if len(hist) > 1:
            lo, hi = -100, -30
            pts = [(g.x + i * 3, g.bottom - (max(lo, min(hi, v)) - lo) / (hi - lo) * g.h)
                   for i, v in enumerate(hist)]
            pygame.draw.lines(s, T.ACCENT, False, pts, 2)
        text(s, "RSSI history", (g.x + 3, g.y + 1), 10, T.DIM)
