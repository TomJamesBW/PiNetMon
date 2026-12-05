from .resultviews import ResultViews
import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import speedtest as ST
from ..widgets import Button, LogView, text
from .base import Screen

MODES = [("inet", "Internet"), ("lan", "LAN iperf3"), ("srv", "Be server")]
PHASE_TXT = {"init": "Connecting…", "ping": "Measuring latency…", "down": "Testing download…",
             "up": "Testing upload…", "done": "Complete", "error": "Failed",
             "cancelled": "Cancelled"}


class SpeedScreen(ResultViews, Screen):
    result_kind = "speed"
    title = "Speed Test"

    def build(self):
        m, W = self.m, self.W
        self.mode = "inet"
        self.task = None
        self.job = None          # iperf3 server job
        self.idx = 0
        self.seen = -1
        y = self.hdr + m
        w = (W - m * 4) / 3
        self.mode_btns = {}
        for i, (k, label) in enumerate(MODES):
            self.mode_btns[k] = self.add(Button((int(m + i * (w + m)), y, int(w), P(30)), label,
                                                lambda k=k: self.set_mode(k), style="chip",
                                                font_size=13))
        y += P(30) + m
        bw = P(92)
        self.row2 = pygame.Rect(m, y, W - 3 * m - bw, P(36))
        self.btn_opt = self.add(Button(self.row2, "", self.tap_option, style="field",
                                       align="left", font_size=14))
        self.btn_go = self.add(Button((W - m - bw, y, bw, P(36)), "▶ Start", self.toggle,
                                      style="primary", font_size=16))
        y += P(36) + m
        self.tiles = pygame.Rect(m, y, W - 2 * m, 0 if not self.portrait else P(70))
        y += self.tiles.h + m
        self.status_r = pygame.Rect(m, y, W - 2 * m, P(18))
        y += P(18) + m
        self.log = self.add(LogView((m, y, W - 2 * m, self.H - y - m), size=12))
        self.engines = ["cloudflare"] + (["ookla"] if ST.ookla_available() else [])
        pref = self.cfg.get("speed_engine")
        self.engine = pref if pref in self.engines else self.engines[-1]
        self.set_mode("inet")

    # --- options ----------------------------------------------------------
    def set_mode(self, k):
        if self.busy():
            return
        self.mode = k
        for key, b in self.mode_btns.items():
            b.style = "active" if key == k else "chip"
        self.refresh_option()
        self.log.clear()
        li = netutil.link_info(self.iface)
        det = netutil.iface_details(self.iface) if li.get("exists") else {}
        if det.get("kind") == "wifi":
            from ..tools import wifi as W
            lk = W.link(self.iface)
            self.log.append(f"Wi-Fi {self.iface}: {lk.get('ssid', 'not connected')} "
                            f"{lk.get('signal', '')} dBm · rate {lk.get('tx_rate', '?')} — "
                            "results depend on signal", T.DIM)
        elif li.get("speed"):
            cap, note, tip = netutil.practical_max(self.iface, li["speed"])
            self.log.append(f"{self.iface} {li['speed']} Mb/s {li.get('duplex', '')}"
                            + (f"  (practical max {note})" if note else ""), T.DIM)
            if tip:
                self.log.append(tip, T.WARN)
        if k == "inet":
            self.log.append("Built-in engine uses speed.cloudflare.com (4 streams).", T.DIM)
        elif k == "lan":
            self.log.append("Run 'iperf3 -s' on a wired PC/server, set its IP above.", T.DIM)
        else:
            self.log.append("Pi listens; run 'iperf3 -c <Pi IP>' from another machine.", T.DIM)

    def refresh_option(self):
        if self.mode == "inet":
            self.btn_opt.label = "Engine: " + ("Ookla CLI" if self.engine == "ookla"
                                               else "Cloudflare")
            self.btn_go.label = "▶ Start"
        elif self.mode == "lan":
            srv = self.cfg.get("iperf_server")
            self.btn_opt.label = f"Server: {srv}:{self.cfg.get('iperf_port')}" if srv \
                else "Server: tap to set iperf3 host"
            self.btn_go.label = "▶ Start"
        else:
            ip = netutil.ipv4_cidr(self.iface).split("/")[0] or "no IP"
            self.btn_opt.label = f"Listen on {ip}:{self.cfg.get('iperf_port')}"
            self.btn_go.label = "▶ Listen"

    def tap_option(self):
        if self.busy():
            return
        if self.mode == "inet":
            i = self.engines.index(self.engine)
            self.engine = self.engines[(i + 1) % len(self.engines)]
            self.cfg.set("speed_engine", self.engine)
            if len(self.engines) == 1:
                self.log.append("Ookla CLI not installed - see README to add it.", T.WARN)
        elif self.mode == "lan":
            self.keyboard("iperf3 server", self.cfg.get("iperf_server"), self.set_server)
        self.refresh_option()

    def set_server(self, v):
        if ":" in v and v.count(":") == 1:
            host, port = v.split(":")
            if port.isdigit():
                self.cfg.set("iperf_port", int(port))
            v = host
        self.cfg.set("iperf_server", v)
        self.refresh_option()

    # --- run --------------------------------------------------------------
    def busy(self):
        return (self.task is not None and not self.task.done) or \
               (self.job is not None and self.job.running)

    def toggle(self):
        if self.busy():
            if self.task:
                self.task.stop()
            if self.job:
                self.job.stop()
            return
        self.log.clear()
        self.idx = 0
        self.task = None
        self.job = None
        iface = self.iface if netutil.link_info(self.iface).get("exists") else None
        if self.mode == "inet":
            self.task = (ST.OoklaTask(iface) if self.engine == "ookla" else
                         ST.CloudflareTask(iface, self.cfg.get("speed_duration")))
        elif self.mode == "lan":
            host = self.cfg.get("iperf_server")
            if not host:
                self.tap_option()
                return
            self.task = ST.IperfTask(host, self.cfg.get("iperf_port"),
                                     self.cfg.get("iperf_duration"), iface)
        else:
            self.refresh_option()
            self.job = netutil.Job(["iperf3", "-s", "-p", str(self.cfg.get("iperf_port")),
                                    "--forceflush"])
            self.log.append(self.btn_opt.label, T.HEAD)
        if self.task:
            self.task.start()

    def on_exit(self):
        if self.task:
            self.task.stop()
        if self.job:
            self.job.stop()

    def update(self):
        changed = False
        src = self.task or self.job
        if src is not None:
            new = src.lines[self.idx:]
            if new:
                self.idx += len(new)
                for t, c in new:
                    if self.job and c is None:
                        r = ST.parse_iperf_line(t)
                        c = T.GOOD if r and r["kind"] == "receiver" else None
                    self.log.append(t, c)
            if src.version != self.seen:
                self.seen = src.version
                changed = True
        busy = self.busy()
        label = "■ Stop" if busy else ("▶ Listen" if self.mode == "srv" else "▶ Start")
        if label != self.btn_go.label:
            self.btn_go.label = label
            self.btn_go.style = "stop" if busy else "primary"
            changed = True
        return changed

    # --- drawing ----------------------------------------------------------
    def draw_body(self, s):
        t = self.task
        r = self.tiles
        m = self.m
        w = (r.w - 2 * m) / 3
        cells = [("PING", "ms", "ping"), ("DOWNLOAD", "Mbps", "down"), ("UPLOAD", "Mbps", "up")]
        for i, (lab, unit, key) in enumerate(cells if r.h else []):
            cr = pygame.Rect(int(r.x + i * (w + m)), r.y, int(w), r.h)
            active = t is not None and t.phase == key and not t.done
            pygame.draw.rect(s, T.PANEL2 if active else T.PANEL, cr, border_radius=P(6))
            if active:
                pygame.draw.rect(s, T.CAT, cr, P(2), border_radius=P(7))
            text(s, lab, (cr.x + P(6), cr.y + P(4)), 11, T.DIM, True)
            val = getattr(t, key) if t else None
            if active and t.live is not None:
                v, col = t.live, T.ACCENT
            elif val is not None:
                v, col = val, T.FG
            else:
                v, col = None, T.DIM
            if v is None:
                vs = "–"
            else:
                vs = (f"{v:.2f}" if key == "ping" and v < 10 else
                      f"{v:.1f}" if v < 1000 else f"{v:.0f}")
            big = 20 if not self.portrait else 22
            text(s, vs, (cr.centerx, cr.centery + P(6)), big, col, True, anchor="center")
            text(s, unit, (cr.right - P(5), cr.bottom - P(3)), 10, T.DIM, anchor="bottomright")
            if key == "ping" and t and t.jitter is not None:
                text(s, f"±{t.jitter:.1f}", (cr.x + P(5), cr.bottom - P(3)), 10, T.DIM,
                     anchor="bottomleft")
        sr = self.status_r
        if t is not None:
            msg = PHASE_TXT.get(t.phase, t.phase)
            if t.error:
                msg = "Failed: " + t.error
            col = T.BAD if t.error else (T.GOOD if t.done else T.FG)
            if not t.done and t.phase in ("down", "up", "ping"):
                bar = pygame.Rect(sr.right - P(110), sr.y + P(5), P(110), P(8))
                pygame.draw.rect(s, T.PANEL, bar, border_radius=P(4))
                pygame.draw.rect(s, T.ACCENT, (bar.x, bar.y, int(bar.w * t.progress), bar.h),
                                 border_radius=P(4))
                maxw = sr.w - P(118)
            else:
                maxw = sr.w
            text(s, msg + ("  · " + t.server if t.server else ""), (sr.x, sr.y + P(1)), 12, col,
                 max_w=maxw)
        elif self.job is not None:
            text(s, "iperf3 server running…" if self.job.running else "Server stopped",
                 (sr.x, sr.y + P(1)), 12, T.GOOD if self.job.running else T.DIM)
