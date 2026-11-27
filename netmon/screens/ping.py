from .resultviews import ResultViews
import re

import pygame

from .. import netutil
from .. import theme as T
from ..widgets import Button, LogView
from .base import Screen

RTT_RE = re.compile(r"time[=<]([\d.]+)\s*ms")
SEQ_RE = re.compile(r"icmp_seq=(\d+)")
COUNTS = [0, 5, 20, 100]


class ToolScreen(Screen):
    """Shared target-field + start/stop + log layout."""
    cfg_key = None

    go_label = "▶ Start"

    def make_target_row(self, y, label_go=None):
        m = self.m
        if label_go:
            self.go_label = label_go
        label_go = self.go_label
        bw = 92
        self.target = self.cfg.get(self.cfg_key)
        self.btn_target = self.add(Button((m, y, self.W - 3 * m - bw, 38), self.target,
                                          self.edit_target, style="field", align="left",
                                          font_size=16))
        self.btn_go = self.add(Button((self.W - m - bw, y, bw, 38), label_go, self.toggle,
                                      style="primary", font_size=16))
        return y + 38 + m

    def make_chips(self, y, specs, h=30):
        """specs: list of (label, callback). Returns list of buttons."""
        m = self.m
        n = len(specs)
        w = (self.W - m * (n + 1)) / n
        out = []
        for i, (label, cb) in enumerate(specs):
            out.append(self.add(Button((int(m + i * (w + m)), y, int(w), h), label, cb,
                                       style="chip", font_size=13)))
        return out, y + h + m

    def edit_target(self):
        self.keyboard(self.title + " target", self.target, self.set_target)

    def set_target(self, v):
        self.target = v
        self.btn_target.label = v
        self.cfg.set(self.cfg_key, v)

    def running(self):
        return self.job is not None and self.job.running

    def toggle(self):
        if self.running():
            self.job.stop()
        else:
            self.start()

    def on_exit(self):
        if self.running():
            self.job.stop()

    def pump_job(self, color_fn=None):
        """Move new job lines into the log. Returns True if anything changed."""
        if self.job is None:
            return False
        changed = False
        new = self.job.lines[self.idx:]
        if new:
            self.idx += len(new)
            for t, c in new:
                self.on_line(t)
                self.log.append(t, c or (color_fn(t) if color_fn else None))
            changed = True
        run = self.job.running
        if run != self._was_running:
            self._was_running = run
            self.btn_go.label = "■ Stop" if run else self.go_label
            self.btn_go.style = "stop" if run else "primary"
            if not run:
                self.on_finish()
            changed = True
        return changed

    def begin(self, job, header):
        self.job = job
        self.idx = 0
        self._was_running = None
        self.log.clear()
        self.log.append(header, T.DIM)

    def on_line(self, t):
        pass

    def on_finish(self):
        pass

    color = None

    def update(self):
        """Every tool screen moves its job's output onto the screen here."""
        return self.pump_job(self.color)


class PingScreen(ResultViews, ToolScreen):
    result_kind = "ping"
    title = "Ping"
    cfg_key = "ping_target"

    def build(self):
        self.job = None
        self.idx = 0
        self._was_running = None
        self.count_i = 0
        y = self.make_target_row(self.hdr + self.m)
        presets = self.cfg.get("ping_presets")[: (3 if self.portrait else 4)]
        specs = [(("GW" if p == "gateway" else p), (lambda v=p: self.set_target(v)))
                 for p in presets]
        specs.append(("Count ∞", self.cycle_count))
        chips, y = self.make_chips(y, specs)
        self.btn_count = chips[-1]
        self.graph = pygame.Rect(self.m, y, self.W - 2 * self.m, 46)
        y += 46 + self.m
        self.log = self.add(LogView((self.m, y, self.W - 2 * self.m, self.H - y - self.m)))
        self.reset_stats()

    def reset_stats(self):
        self.rtts = []
        self.max_seq = 0
        self.recv = 0
        self.history = []  # rtt or None (lost)

    def cycle_count(self):
        self.count_i = (self.count_i + 1) % len(COUNTS)
        c = COUNTS[self.count_i]
        self.btn_count.label = f"Count {c}" if c else "Count ∞"

    def start(self):
        tgt = netutil.resolve_alias(self.target, self.iface)
        cmd = ["ping", "-n", "-O", "-W", "2"]
        if netutil.link_info(self.iface).get("exists"):
            cmd += ["-I", self.iface]
        c = COUNTS[self.count_i]
        if c:
            cmd += ["-c", str(c)]
        cmd.append(tgt)
        self.reset_stats()
        self.begin(netutil.Job(cmd), "$ " + " ".join(cmd))

    def on_line(self, t):
        m = SEQ_RE.search(t)
        if m:
            self.max_seq = max(self.max_seq, int(m.group(1)))
        r = RTT_RE.search(t)
        if r and "bytes from" in t:
            v = float(r.group(1))
            self.rtts.append(v)
            self.recv += 1
            self.history.append(v)
        elif "no answer yet" in t or "Unreachable" in t or "exceeded" in t:
            self.history.append(None)
        self.history = self.history[-200:]

    @staticmethod
    def color(t):
        if "bytes from" in t:
            return T.GOOD
        if "no answer" in t or "Unreachable" in t or "unknown host" in t or "failure" in t:
            return T.BAD
        if "packet loss" in t or t.startswith("rtt") or t.startswith("---"):
            return T.HEAD
        return None

    def update(self):
        return self.pump_job(self.color)

    def draw_body(self, s):
        g = self.graph
        pygame.draw.rect(s, T.PANEL, g, border_radius=4)
        hist = self.history[-(g.w // 4):]
        vals = [v for v in hist if v is not None]
        top = max(vals) if vals else 1.0
        top = max(top, 1.0)
        x = g.right - 4 * len(hist)
        for v in hist:
            if v is None:
                pygame.draw.rect(s, T.BAD, (x, g.y + 2, 3, g.h - 4))
            else:
                h = max(2, int((g.h - 6) * v / top))
                pygame.draw.rect(s, T.ACCENT_DK, (x, g.bottom - 3 - h, 3, h))
            x += 4
        sent = self.max_seq
        loss = (100.0 * (sent - self.recv) / sent) if sent else 0.0
        lc = T.GOOD if loss == 0 else (T.WARN if loss < 5 else T.BAD)
        def label(txt, pos, size, col, bold=False, anchor="topleft", max_w=None):
            full = txt
            f = T.font(size, bold)
            if max_w:
                from ..widgets import ellipsize
                txt = ellipsize(f, txt, max_w)
            img = f.render(txt, True, col)
            r = img.get_rect(**{anchor: pos})
            pygame.draw.rect(s, T.PANEL, r.inflate(6, 2), border_radius=3)
            s.blit(img, r)
            if txt != full:
                from ..widgets import register_overflow
                register_overflow(s,r,full)
        label(f"Sent {sent}  Recv {self.recv}", (g.x + 6, g.y + 4), 13, T.FG, True)
        label(f"Loss {loss:.1f}%", (g.right - 6, g.y + 4), 13, lc, True, anchor="topright")
        if self.rtts:
            r = self.rtts
            avg = sum(r) / len(r)
            line = f"Last {r[-1]:.1f}  Avg {avg:.1f}  Min {min(r):.1f}  Max {max(r):.1f} ms"
        else:
            line = "Tap the field to change target, then Start"
        label(line, (g.x + 6, g.y + 24), 12, T.DIM if not self.rtts else T.FG, max_w=g.w - 12)
