from ..widgets import clipped_text
import math
import time
import zlib

import pygame

from .. import theme as T
from ..theme import P
from ..tools import bluetooth as B
from ..widgets import Button, ListView, LogView, Widget, ellipsize, signal_bars, text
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
            self.btns.append(self.add(Button((int(m + i * (bw + m)), y, int(bw), P(30)), label, fn,
                                             style=st, font_size=13)))
        self.b_go, self.b_filter, self.b_sort, _ = self.btns
        y += P(30) + m
        cw = P(118) if not self.portrait else P(104)
        rw = P(62)
        self.sum_r = pygame.Rect(m, y + P(3), self.W - 4 * m - cw - rw, P(16))
        self.b_radar = self.add(Button((self.W - 2 * m - cw - rw, y, rw, P(22)), "Radar",
                                       self.open_radar, style="chip", font_size=12))
        self.b_adapter = self.add(Button((self.W - m - cw, y, cw, P(22)), "Adapter", self.cycle_adapter,
                                         style="chip", font_size=12))
        y += P(22) + m
        self.list = self.add(ListView((m, y, self.W - 2 * m, self.H - y - m), P(40), self.render_row,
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

    def open_radar(self):
        self.app.push(BtRadarScreen(self.app, self))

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
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        f1, f2, f3 = T.font(14, True), T.font(11), T.font(10, True)
        rssi = d.rssi
        img = f2.render(f"{rssi} dBm" if rssi is not None else "–", True, T.DIM)
        s.blit(img, img.get_rect(topright=(r.right - P(6), r.y + P(5))))
        signal_bars(s, r.right - P(26), r.y + P(22), None if stale else rssi, 12)
        name = d.name or "(no name)"
        col = T.DIM if stale or not d.name else T.FG
        x = r.x + P(8)
        name_r=clipped_text(s,f1,name,(x,r.y+P(3)),col,r.w*0.45)
        x += name_r.w + P(6)
        for tag in d.cls["tags"]:
            if tag == "tracker":
                continue
            ti = f3.render(tag, True, T.BG)
            tr = pygame.Rect(x, r.y + P(5), ti.get_width() + P(8), P(15))
            if tr.right > r.right - 70:
                break
            pygame.draw.rect(s, tag_color(tag), tr, border_radius=P(4))
            s.blit(ti, (tr.x + P(4), tr.y + P(1)))
            x = tr.right + P(4)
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
        clipped_text(s,f2," · ".join(bits),(r.x+P(8),r.y+P(22)),T.DIM,r.w-P(40))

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
        text(s, txt, (r.x + P(2), r.y), 12, col, True, max_w=r.w - P(4))


class BtDeviceScreen(Screen):
    def __init__(self, app, parent, address):
        self.parent = parent
        self.addr = address
        dev = parent.scanner.devices.get(address)
        self.title = (dev.name if dev and dev.name else address)
        super().__init__(app)

    def build(self):
        m = self.m
        self.card = pygame.Rect(m, self.hdr + m, self.W - 2 * m, P(74))
        y = self.card.bottom + m
        self.b_find = self.add(Button((m, y, self.W - 2 * m, P(30)), "Find this device", self.find,
                                      style="primary", font_size=14))
        y += P(30) + m
        self.log = self.add(LogView((m, y, self.W - 2 * m, self.H - y - m), size=12,
                                    cont_indent=15))
        self.next = 0
        self.seen_upd = -1

    def dev(self):
        sc = self.parent.scanner
        return sc.devices.get(self.addr) if sc else None

    def find(self):
        self.app.push(BtFindScreen(self.app, self.parent, self.addr))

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
        pygame.draw.rect(s, T.PANEL, r, border_radius=P(6))
        if d is None:
            text(s, "Device no longer in scan results", r.center, 13, T.DIM, anchor="center")
            return
        rssi = d.rssi
        stale = time.time() - d.last > STALE
        signal_bars(s, r.x + P(8), r.y + P(8), None if stale else rssi, 14)
        tags = ", ".join(t for t in d.cls["tags"] if t != "tracker") or \
            {"le": "BLE", "classic": "Classic", "dual": "Dual mode"}[d.cls["kind"]]
        text(s, tags, (r.x + P(30), r.y + P(6)), 13, T.WARN if d.cls["tracker"] else T.ACCENT, True,
             max_w=r.w - P(150))
        text(s, f"{rssi} dBm" if rssi is not None else "– dBm", (r.right - P(8), r.y + P(3)), 20,
             T.DIM if stale else T.FG, True, anchor="topright")
        dist = B.distance(rssi, B.tx_at_1m(d.props, d.cls))
        if dist is not None:
            text(s, f"≈ {dist} m (rough)", (r.right - P(8), r.y + P(27)), 11, T.DIM, anchor="topright")
        g = pygame.Rect(r.x + P(8), r.y + P(30), r.w - 110, r.h - P(36))
        pygame.draw.rect(s, T.LOG_BG, g)
        hist = [v for _, v in d.rssi_hist][-(g.w // P(3)):]
        if len(hist) > 1:
            lo, hi = -100, -30
            pts = [(g.x + i * P(3), g.bottom - (max(lo, min(hi, v)) - lo) / (hi - lo) * g.h)
                   for i, v in enumerate(hist)]
            pygame.draw.lines(s, T.ACCENT, False, pts, P(2))
        text(s, "RSSI history", (g.x + P(3), g.y + P(1)), 10, T.DIM)


# --------------------------------------------------------------------- radar view
# A single Bluetooth radio measures signal strength only, not direction. The radar therefore
# places each device at its estimated distance from the centre, and at a fixed angle derived
# from its address so it stays put between refreshes. The angle carries no meaning.
RADAR_NEAR, RADAR_FAR = 0.3, 30.0      # metres at the centre and at the outer ring (log scale)
RADAR_RINGS = (1, 3, 10)
DEFAULT_TX_1M = -59                    # typical BLE power at 1 m when a device does not say
SMOOTH_S = 8                           # median RSSI over this many seconds damps the jitter
SWEEP_S = 4.0                          # one revolution of the sweep line
RADAR_FPS = 12


def smoothed_rssi(d, now=None, window=SMOOTH_S):
    now = time.time() if now is None else now
    vals = sorted(v for t, v in d.rssi_hist if now - t <= window)
    return vals[len(vals) // 2] if vals else d.rssi


def radar_distance(d, now=None):
    """(metres|None, guessed). guessed is True when the device does not advertise its TX power
    and the typical BLE value was assumed instead."""
    rssi = smoothed_rssi(d, now)
    if rssi is None:
        return None, True
    tx = B.tx_at_1m(d.props, d.cls)
    return B.distance(rssi, DEFAULT_TX_1M if tx is None else tx), tx is None


def radar_fraction(metres):
    """0 at the centre .. 1 at the edge, on a log scale between RADAR_NEAR and RADAR_FAR."""
    if metres is None:
        return 1.0
    lo, hi = math.log10(RADAR_NEAR), math.log10(RADAR_FAR)
    return max(0.0, min(1.0, (math.log10(max(metres, 1e-3)) - lo) / (hi - lo)))


def bearing(address):
    """Stable pseudo-angle in degrees (0 = up, clockwise) for a device address."""
    return (zlib.crc32(str(address).upper().encode()) % 3600) / 10.0


def blip_kind(d):
    if d.cls["tracker"]:
        return "tracker"
    if d.cls["beacon"]:
        return "beacon"
    return "other"


BLIP_COLOURS = {"tracker": T.WARN, "beacon": T.ACCENT, "other": T.FG}


def mix(c, base, a):
    return tuple(round(b + (x - b) * a) for x, b in zip(c, base))


def draw_blip(s, kind, x, y, r, colour, hollow=False):
    """Shape as well as colour: diamond = tracker, square = beacon, circle = anything else."""
    w = 1 if hollow else 0
    x, y, r = int(x), int(y), max(2, int(P(r)))
    if kind == "tracker":
        r += 1
        pygame.draw.polygon(s, colour, [(x, y - r), (x + r, y), (x, y + r), (x - r, y)], w)
    elif kind == "beacon":
        pygame.draw.rect(s, colour, (x - r + 1, y - r + 1, 2 * r - 1, 2 * r - 1), w)
    else:
        pygame.draw.circle(s, colour, (x, y), r, w)


class RadarView(Widget):
    """Touch target for the radar disc: a tap opens the nearest blip within reach."""

    focusable = False            # D-pad users pick devices from the list beside it

    def __init__(self, rect, on_tap):
        super().__init__(rect)
        self.on_tap = on_tap
        self.blips = []          # (x, y, device)
        self.down = None

    def touch(self, kind, x, y):
        if kind == "down":
            if not self.rect.collidepoint(x, y):
                return False
            self.down = (x, y)
            return True
        if self.down is None:
            return False
        if kind == "up":
            dx, dy = x - self.down[0], y - self.down[1]
            self.down = None
            if dx * dx + dy * dy > P(12) ** 2:
                return True
            best, bd = None, P(26) ** 2
            for bx, by, dev in self.blips:
                dd = (bx - x) ** 2 + (by - y) ** 2
                if dd < bd:
                    best, bd = dev, dd
            if best is not None and self.on_tap:
                self.on_tap(best)
        return True


class BtRadarScreen(Screen):
    title = "Bluetooth radar"

    def __init__(self, app, parent):
        self.parent = parent
        super().__init__(app)

    def build(self):
        m = self.m
        y = self.hdr + m
        specs = [("■ Stop", self.toggle, "stop"),
                 ("Show: " + FILTERS[self.parent.f_i], self.cycle_filter, "chip"),
                 ("Labels: On", self.toggle_labels, "chip")]
        n = len(specs)
        bw = (self.W - m * (n + 1)) / n
        self.btns = [self.add(Button((int(m + i * (bw + m)), y, int(bw), P(30)), label, fn,
                                     style=st, font_size=13))
                     for i, (label, fn, st) in enumerate(specs)]
        self.b_go, self.b_filter, self.b_labels = self.btns
        self.labels = True
        y += P(30) + m
        if self.portrait:
            d = min(self.W - 2 * m, self.H - y - m - P(116))
            self.disc = pygame.Rect((self.W - d) // 2, y, d, d)
            side = pygame.Rect(m, self.disc.bottom + m, self.W - 2 * m, self.H - self.disc.bottom - 2 * m)
        else:
            d = self.H - y - m
            self.disc = pygame.Rect(m, y, d, d)
            side = pygame.Rect(self.disc.right + m, y, self.W - self.disc.right - 2 * m, d)
        self.legend_r = pygame.Rect(side.x, side.y, side.w, P(36))
        self.radar = self.add(RadarView(self.disc, self.open_dev))
        self.list = self.add(ListView((side.x, side.y + P(38), side.w, side.h - P(38)), P(36),
                                      self.render_row, self.open_dev, "Scanning…"))
        self.disp = {}           # address -> displayed radius fraction (eased)
        self.seen = -1
        self.next_list = 0
        self.next_frame = 0
        self.t0 = time.time()

    # ---------------------------------------------------------------- actions
    def toggle(self):
        self.parent.toggle()

    def cycle_filter(self):
        self.parent.cycle_filter()
        self.b_filter.label = "Show: " + FILTERS[self.parent.f_i]
        self.seen = -1

    def toggle_labels(self):
        self.labels = not self.labels
        self.b_labels.label = "Labels: " + ("On" if self.labels else "Off")

    def open_dev(self, dev):
        self.app.push(BtDeviceScreen(self.app, self.parent, dev.address))

    def on_resume(self):
        self.b_filter.label = "Show: " + FILTERS[self.parent.f_i]
        self.seen = -1

    # ---------------------------------------------------------------- data
    def devices(self):
        sc = self.parent.scanner
        if not sc:
            return []
        return self.parent.visible_devices()

    def update(self):
        sc = self.parent.scanner
        now = time.time()
        running = bool(sc and sc.is_alive())
        label, style = ("■ Stop", "stop") if running else ("▶ Scan", "primary")
        self.b_go.label, self.b_go.style = label, style
        if sc and (sc.version != self.seen or now >= self.next_list):
            self.seen = sc.version
            self.next_list = now + 1
            rows = []
            for d in self.devices():
                dist, guessed = radar_distance(d, now)
                rows.append((dist if dist is not None else 1e9, d, dist, guessed))
            rows.sort(key=lambda r: (now - r[1].last > STALE, r[0]))
            self.list.set_items([r[1:] for r in rows])
            if sc.error:
                self.list.empty = sc.error
            elif not sc.devices:
                self.list.empty = "Scanning…" if running else "No devices found"
            else:
                self.list.empty = f"No devices match '{FILTERS[self.parent.f_i]}'"
        if now >= self.next_frame:      # the sweep animates at a modest frame rate
            self.next_frame = now + 1 / RADAR_FPS
            return True
        return False

    # ---------------------------------------------------------------- drawing
    def render_row(self, s, r, item, pressed):
        d, dist, guessed = item
        stale = time.time() - d.last > STALE
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        kind = blip_kind(d)
        col = T.FAINT if stale else BLIP_COLOURS[kind]
        draw_blip(s, kind, r.x + P(11), r.y + P(11), 4, col, hollow=stale)
        f1, f2 = T.font(13, True), T.font(12)
        dtxt = "–" if dist is None else f"~{dist:g} m"
        img = f1.render(dtxt, True, T.DIM if stale else T.FG)
        s.blit(img, img.get_rect(topright=(r.right - P(6), r.y + P(2))))
        name = d.name or d.cls["vendor"] or d.cls["dev_type"] or d.address
        clipped_text(s, f1, name, (r.x + P(22), r.y + P(2)), T.DIM if stale or not d.name else T.FG,
                     r.w - P(32) - img.get_width())
        rssi = d.rssi
        sub = f"{rssi} dBm" if rssi is not None else "–"
        sub += " · " + ago(d.last)
        clipped_text(s, f2, sub, (r.x + P(22), r.y + P(19)), T.DIM, r.w - P(50))
        signal_bars(s, r.right - P(22), r.y + P(19), None if stale else rssi, 12)

    def draw_legend(self, s):
        r = self.legend_r
        f = T.font(13)
        x = r.x + P(4)
        for kind, word in (("tracker", "Tracker"), ("beacon", "Beacon"), ("other", "Other")):
            draw_blip(s, kind, x + 4, r.y + P(9), 4, BLIP_COLOURS[kind])
            img = f.render(word, True, T.DIM)
            s.blit(img, (x + P(12), r.y))
            x += P(12) + img.get_width() + P(10)
        text(s, "Distance is rough · angle is not measured", (r.x + P(4), r.y + P(18)), 13, T.FAINT,
             max_w=r.w - P(8))

    def draw_body(self, s):
        sc = self.parent.scanner
        r = self.disc
        cx, cy = r.center
        R = r.w // 2 - P(2)
        now = time.time()
        # disc, rings and cross-hairs
        pygame.draw.circle(s, T.LOG_BG, (cx, cy), R)
        ring_col = mix(self.accent, T.LOG_BG, 0.28)
        for m in RADAR_RINGS:
            rr = int(R * radar_fraction(m))
            pygame.draw.circle(s, ring_col, (cx, cy), rr, 1)
        pygame.draw.circle(s, mix(self.accent, T.LOG_BG, 0.5), (cx, cy), R, 1)
        pygame.draw.line(s, ring_col, (cx - R, cy), (cx + R, cy))
        pygame.draw.line(s, ring_col, (cx, cy - R), (cx, cy + R))
        f = T.font(12)
        for m in RADAR_RINGS + (int(RADAR_FAR),):
            rr = int(R * radar_fraction(m))
            img = f.render(f"{m} m" if m < RADAR_FAR else f"{m} m+", True, T.FAINT)
            s.blit(img, (cx + P(3), cy - rr + P(1)))
        # sweep with a short fading trail
        sweep = ((now - self.t0) % SWEEP_S) / SWEEP_S * 360.0
        for i in range(6, -1, -1):
            a = math.radians(sweep - i * 5)
            col = mix(self.accent, T.LOG_BG, 0.55 * (1 - i / 7))
            pygame.draw.line(s, col, (cx, cy), (cx + R * math.sin(a), cy - R * math.cos(a)),
                             P(2) if i == 0 else P(1))
        # centre: this unit
        pygame.draw.circle(s, self.accent, (cx, cy), P(3))
        # blips
        blips = []
        items = list(self.list.items)
        for d, dist, guessed in items:
            if dist is None:
                continue
            target = radar_fraction(dist)
            cur = self.disp.get(d.address, target)
            cur += (target - cur) * 0.2
            self.disp[d.address] = cur
            ang = bearing(d.address)
            a = math.radians(ang)
            x = cx + R * cur * math.sin(a)
            y = cy - R * cur * math.cos(a)
            stale = now - d.last > STALE
            kind = blip_kind(d)
            since = ((sweep - ang) % 360.0) / 360.0          # 0 just swept .. 1 about to be
            glow = 1.0 if since < 0.05 else max(0.55, 1.0 - since * 0.6)
            rssi = smoothed_rssi(d, now)
            size = 3 + (0 if rssi is None else max(0, min(3, (rssi + 95) / 15)))
            if stale:
                draw_blip(s, kind, x, y, size, T.FAINT, hollow=True)
            else:
                draw_blip(s, kind, x, y, size, mix(BLIP_COLOURS[kind], T.LOG_BG, glow))
            blips.append((x, y, d, stale))
        self.radar.blips = [(x, y, d) for x, y, d, _ in blips]
        if self.labels:
            fl = T.font(12)
            live = [b for b in blips if not b[3]]
            live.sort(key=lambda b: (b[0] - cx) ** 2 + (b[1] - cy) ** 2)
            placed = []
            for x, y, d, _ in live[:6]:
                name = d.name or d.cls["vendor"]
                if not name:
                    continue
                name = ellipsize(fl, name, R * 0.7)
                img = fl.render(name, True, T.DIM)
                lr = img.get_rect(midleft=(x + P(8), y))
                if lr.right > r.right - 2:
                    lr = img.get_rect(midright=(x - P(8), y))
                if any(lr.colliderect(p) for p in placed):
                    continue
                placed.append(lr)
                s.blit(img, lr)
        # status
        if sc and sc.error:
            text(s, "Bluetooth unavailable", (r.x + P(4), r.bottom - P(18)), 13, T.BAD, True)
        elif sc:
            n = len([b for b in blips if not b[3]])
            state = "Scanning" if sc.is_alive() else "Stopped"
            text(s, f"{state} · {n} live", (r.x + P(4), r.bottom - P(18)), 13,
                 T.ACCENT if sc.is_alive() else T.DIM, True)
        self.draw_legend(s)


# --------------------------------------------------------------------- find mode
# Hot/cold hunting for one device: a quick-reacting meter, a trend against the last few seconds
# and a pulse that quickens as the signal strengthens. Works with any adapter, and with a
# directional antenna if one is fitted (sweep it round and watch for the peak).
FIND_FAST = 2.0           # seconds averaged for the live reading
FIND_SLOW = 8.0           # ...compared against the seconds before that for warmer/colder
FIND_TREND_DB = 3         # change needed before we call it warmer or colder
FIND_STALE = 5
FIND_GRAPH_S = 60
FIND_FPS = 15


def find_stats(hist, now, fast=FIND_FAST, slow=FIND_SLOW):
    """(current, trend): mean RSSI over the last `fast` seconds, and its change against the mean
    of the `fast`..`slow` seconds before. Either may be None when there is too little data."""
    recent = [v for t, v in hist if now - t <= fast]
    older = [v for t, v in hist if fast < now - t <= slow]
    cur = sum(recent) / len(recent) if recent else None
    trend = cur - sum(older) / len(older) if cur is not None and older else None
    return cur, trend


def warmth(trend):
    """('warmer'|'colder'|'steady'|None, label)."""
    if trend is None:
        return None, "Listening…"
    if trend >= FIND_TREND_DB:
        return "warmer", "Warmer"
    if trend <= -FIND_TREND_DB:
        return "colder", "Colder"
    return "steady", "Steady"


def strength(rssi):
    """0 (far, -95 dBm) .. 1 (very close, -35 dBm)."""
    return 0.0 if rssi is None else max(0.0, min(1.0, (rssi + 95) / 60))


def strength_colour(rssi):
    return T.GOOD if rssi is not None and rssi >= -65 else (T.WARN if rssi is not None and rssi >= -78
                                                           else T.BAD)


def pulse_period(rssi):
    """Seconds per pulse: a slow 1.6 s far away down to 0.3 s right beside it."""
    return 1.6 - 1.3 * strength(rssi)


class BtFindScreen(Screen):
    def __init__(self, app, parent, address):
        self.parent = parent
        self.addr = address
        dev = parent.scanner.devices.get(address) if parent.scanner else None
        self.title = "Find " + (dev.name if dev and dev.name else address)
        super().__init__(app)

    def build(self):
        m = self.m
        bh = P(34)
        self.b_reset = self.add(Button((m, self.H - m - bh, self.W - 2 * m, bh), "Reset peak",
                                       self.reset_peak, style="chip", font_size=14))
        self.graph_r = pygame.Rect(m, self.b_reset.rect.y - m - P(58), self.W - 2 * m, P(58))
        self.meter_r = pygame.Rect(m + P(30), self.graph_r.y - m - P(22), self.W - 2 * m - P(60), P(18))
        top = self.hdr + m
        area_h = self.meter_r.y - 2 * m - top
        if self.portrait:
            d = min(self.W - 2 * m, area_h - P(140))
            self.pulse_r = pygame.Rect((self.W - d) // 2, top, d, d)
            self.info_r = pygame.Rect(m, self.pulse_r.bottom + m, self.W - 2 * m, area_h - d - m)
        else:
            self.pulse_r = pygame.Rect(m, top, area_h, area_h)
            self.info_r = pygame.Rect(self.pulse_r.right + 2 * m, top,
                                      self.W - self.pulse_r.right - 3 * m, area_h)
        self.peak = None
        self.t0 = time.time()
        self.phase = 0.0
        self.last_t = self.t0
        self.next_frame = 0

    # ---------------------------------------------------------------- lifecycle
    def on_enter(self):
        sc = self.parent.scanner
        if not (sc and sc.is_alive()):
            self.parent.start()
        self._focus(self.addr)

    def on_exit(self):
        self._focus(None)

    def on_resume(self):
        self._focus(self.addr)

    def _focus(self, addr):
        if self.parent.scanner:
            self.parent.scanner.focus = addr

    def reset_peak(self):
        self.peak = None

    def dev(self):
        sc = self.parent.scanner
        return sc.devices.get(self.addr) if sc else None

    def update(self):
        sc = self.parent.scanner
        if sc and sc.focus != self.addr:      # scanner restarted underneath us
            sc.focus = self.addr
        now = time.time()
        d = self.dev()
        if d is not None and now - d.last <= FIND_STALE:
            cur, _ = find_stats(d.rssi_hist, now)
            if cur is not None:
                self.peak = cur if self.peak is None else max(self.peak, cur)
        if now >= self.next_frame:
            self.next_frame = now + 1 / FIND_FPS
            return True
        return False

    # ---------------------------------------------------------------- drawing
    def draw_body(self, s):
        now = time.time()
        d = self.dev()
        sc = self.parent.scanner
        hist = d.rssi_hist if d else []
        stale = d is None or now - d.last > FIND_STALE
        cur, trend = find_stats(hist, now)
        if cur is None and d is not None:
            cur = d.rssi
        self.draw_pulse(s, cur, stale, now)
        self.draw_info(s, d, sc, cur, trend, stale, now)
        self.draw_meter(s, None if stale else cur)
        self.draw_graph(s, hist, now)

    def draw_pulse(self, s, cur, stale, now):
        r = self.pulse_r
        cx, cy = r.center
        R = r.w // 2 - P(2)
        pygame.draw.circle(s, T.LOG_BG, (cx, cy), R)
        inner = int(R * 0.45)
        num = max(22, min(40, int(T.U(inner) * 0.8)))     # reading sized to sit inside the core
        if stale or cur is None:
            pygame.draw.circle(s, T.PANEL2, (cx, cy), inner)
            text(s, "–", (cx, cy - P(6)), num, T.FAINT, True, anchor="center")
            text(s, "dBm", (cx, cy + P(num) // 2 + P(2)), 12, T.FAINT, anchor="center")
            self.last_t = now
            return
        col = strength_colour(cur)
        # phase advances at a rate set by signal strength, so speed changes are smooth
        self.phase = (self.phase + (now - self.last_t) / pulse_period(cur)) % 1.0
        self.last_t = now
        for k in (0.0, 0.5):
            p = (self.phase + k) % 1.0
            rr = int(inner + (R - inner) * p)
            pygame.draw.circle(s, mix(col, T.LOG_BG, 0.85 * (P(1) - p)), (cx, cy), rr, P(3))
        pygame.draw.circle(s, mix(col, T.LOG_BG, 0.35), (cx, cy), inner)
        pygame.draw.circle(s, col, (cx, cy), inner, P(2))
        text(s, f"{cur:.0f}", (cx, cy - P(6)), num, T.FG, True, anchor="center")
        text(s, "dBm", (cx, cy + P(num) // 2 + P(2)), 12, T.DIM, anchor="center")

    def draw_info(self, s, d, sc, cur, trend, stale, now):
        r = self.info_r
        x, y = r.x + P(4), r.y + P(4)
        if sc and sc.error:
            text(s, "Bluetooth unavailable", (x, y), 18, T.BAD, True, max_w=r.w - P(8))
            text(s, sc.error, (x, y + P(26)), 13, T.DIM, max_w=r.w - P(8))
            return
        if d is None:
            text(s, "Waiting for the device…", (x, y), 18, T.DIM, True, max_w=r.w - P(8))
            return
        if stale:
            text(s, f"Not heard for {ago(d.last)}", (x, y), 20, T.WARN, True, max_w=r.w - P(8))
            text(s, "Move around, or it may have", (x, y + P(28)), 13, T.DIM, max_w=r.w - P(8))
            text(s, "stopped advertising", (x, y + P(45)), 13, T.DIM, max_w=r.w - P(8))
            return
        kind, label = warmth(trend)
        col = {"warmer": T.GOOD, "colder": T.BAD, "steady": T.FG}.get(kind, T.DIM)
        big = T.font(30, True)
        img = big.render(label, True, col)
        ax = x
        if kind in ("warmer", "colder"):        # arrow as a shape, so it never relies on colour
            h = P(18)
            tx, ty = x + P(9), y + P(20)
            pts = ([(tx, ty - h // 2), (tx + P(9), ty + h // 2), (tx - P(9), ty + h // 2)] if kind == "warmer"
                   else [(tx, ty + h // 2), (tx + P(9), ty - h // 2), (tx - P(9), ty - h // 2)])
            pygame.draw.polygon(s, col, pts)
            ax = x + P(24)
        s.blit(img, (ax, y))
        y += P(44)
        lines = []
        if trend is not None:
            lines.append((f"{trend:+.0f} dB on the last few seconds", T.DIM))
        dist = B.distance(cur, B.tx_at_1m(d.props, d.cls) or DEFAULT_TX_1M) if cur is not None else None
        if dist is not None:
            lines.append((f"About {dist:g} m away (rough)", T.FG))
        if self.peak is not None:
            lines.append((f"Peak {self.peak:.0f} dBm", T.FG))
        lines.append((f"Heard {ago(d.last)}" + ("" if ago(d.last) == "now" else " ago"), T.DIM))
        for line, c in lines:
            if y + P(17) > r.bottom:
                break
            text(s, line, (x, y), 15 if c == T.FG else 13, c, c == T.FG, max_w=r.w - P(8))
            y += P(21)

    def draw_meter(self, s, cur):
        r = self.meter_r
        text(s, "Far", (r.x - P(4), r.centery), 12, T.FAINT, anchor="midright")
        text(s, "Near", (r.right + P(4), r.centery), 12, T.FAINT, anchor="midleft")
        pygame.draw.rect(s, T.LOG_BG, r, border_radius=P(4))
        if cur is not None:
            w = int(r.w * strength(cur))
            if w > 2:
                pygame.draw.rect(s, strength_colour(cur), (r.x, r.y, w, r.h), border_radius=P(4))
        if self.peak is not None:
            px = r.x + int(r.w * strength(self.peak))
            pygame.draw.line(s, T.FG, (px, r.y - P(3)), (px, r.bottom + P(2)), P(2))

    def draw_graph(self, s, hist, now):
        g = self.graph_r
        pygame.draw.rect(s, T.LOG_BG, g, border_radius=P(4))
        text(s, f"Last {FIND_GRAPH_S} s", (g.x + P(4), g.y + P(2)), 12, T.FAINT)
        lo, hi = -100, -30
        pts = [(g.right - P(3) - (now - t) / FIND_GRAPH_S * (g.w - P(6)),
                g.bottom - P(3) - (max(lo, min(hi, v)) - lo) / (hi - lo) * (g.h - P(6)))
               for t, v in hist if now - t <= FIND_GRAPH_S]
        if len(pts) > 1:
            pygame.draw.lines(s, self.accent, False, pts, P(2))
        if self.peak is not None:
            py = g.bottom - P(3) - (max(lo, min(hi, self.peak)) - lo) / (hi - lo) * (g.h - P(6))
            for xx in range(g.x + P(4), g.right - P(4), P(8)):
                pygame.draw.line(s, T.FAINT, (xx, py), (xx + P(3), py))
