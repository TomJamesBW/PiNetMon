from .resultviews import ResultViews
import re

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..widgets import Button, LogView, text
from .base import Screen

RTT_RE = re.compile(r"time[=<]([\d.]+)\s*ms")
SEQ_RE = re.compile(r"icmp_seq=(\d+)")
SUMMARY_RE = re.compile(r"(\d+) packets transmitted,\s*(\d+) (?:packets )?received")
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
        bw = P(92)
        self.target = self.cfg.get(self.cfg_key)
        self.btn_target = self.add(Button((m, y, self.W - 3 * m - bw, P(38)), self.target,
                                          self.edit_target, style="field", align="left",
                                          font_size=16))
        self.btn_go = self.add(Button((self.W - m - bw, y, bw, P(38)), label_go, self.toggle,
                                      style="primary", font_size=16))
        return y + P(38) + m

    def make_chips(self, y, specs, h=30):
        """specs: list of (label, callback). Returns list of buttons."""
        m = self.m
        h = P(h)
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
        self.chart_view = False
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
        self._chart_hidden_controls = [self.btn_target] + chips
        self.btn_count = chips[-1]
        self.graph = pygame.Rect(self.m, y, self.W - 2 * self.m, P(46))
        y += P(46) + self.m
        self.log = self.add(LogView((self.m, y, self.W - 2 * self.m, self.H - y - self.m)))
        self.reset_stats()

    def reset_stats(self):
        self.rtts = []
        self.max_seq = 0
        self.recv = 0
        self.history = []  # rtt or None (lost)
        self._received_sequences = set()
        self._samples = {}

    def _refresh_history(self):
        cutoff = self.max_seq - 199
        self._samples = {seq: value for seq, value in self._samples.items() if seq >= cutoff}
        self.history = [value for seq, value in sorted(self._samples.items())]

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
        summary = SUMMARY_RE.search(t)
        if summary:
            sent, received = map(int, summary.groups())
            for seq in range(max(self.max_seq + 1, sent - 199), sent + 1):
                self._samples[seq] = None
            self.max_seq, self.recv = sent, received
            self._refresh_history()
        m = SEQ_RE.search(t)
        seq = None
        if m:
            seq = (self.max_seq // 65536) * 65536 + int(m.group(1))
            # ICMP's sequence field wraps at 65536; late replies belong to the
            # nearest cycle rather than becoming a new transmission.
            if seq < self.max_seq - 32768:
                seq += 65536
            elif seq > self.max_seq + 32768 and seq >= 65536:
                seq -= 65536
            self.max_seq = max(self.max_seq, seq)
        r = RTT_RE.search(t)
        if r and "bytes from" in t:
            v = float(r.group(1))
            if seq is None or seq not in self._received_sequences:
                self.rtts.append(v)
                self.recv += 1
                if seq is not None:
                    self._received_sequences.add(seq)
                    self._samples[seq] = v
        elif "no answer yet" in t or "Unreachable" in t or "exceeded" in t:
            if seq is not None and seq not in self._received_sequences:
                self._samples[seq] = None
        if seq is not None:
            self._refresh_history()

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

    def _apply_result_view(self):
        super()._apply_result_view()
        if not hasattr(self, '_standard_view_rect'):
            self._standard_view_rect = self.b_view.rect.copy()
            self._standard_go_rect = self.btn_go.rect.copy()
        for control in self._chart_hidden_controls:
            control.visible = not self.chart_view
        self.b_view.rect = self._standard_view_rect.copy()
        self.btn_go.rect = self._standard_go_rect.copy()
        if self.chart_view:
            self.result_source.visible = self.result_graph.visible = self.result_raw.visible = False
            self.b_view.rect = pygame.Rect(self.m, self.hdr + self.m, self.W - 3*self.m - P(92), P(30))
            self.btn_go.rect = pygame.Rect(self.W - self.m - P(92), self.hdr + self.m, P(92), P(30))
            self.b_view.label = 'Chart · tap for cards'
        elif self.raw_view:
            self.b_view.label = 'RAW evidence · tap for chart'
        self.b_view.segments = (('Cards', 'Raw', 'Chart'),
                                2 if self.chart_view else 1 if self.raw_view else 0)

    def toggle_result_view(self):
        # Cards -> RAW -> full chart -> Cards; retain the same job and buffers.
        if self.chart_view:
            self.chart_view = False
        elif self.raw_view:
            self.raw_view = False
            self.chart_view = True
        else:
            self.raw_view = True
        self._apply_result_view()
        self.refresh_result_views()
        self.app.dirty = True

    def draw_chart(self, s):
        m = self.m
        text(s, self.target, (m + P(4), self.hdr + P(40)), 12, T.HEAD, max_w=self.W - 2*m - P(8))
        sent = self.max_seq
        loss = max(0, 100.0 * (sent - self.recv) / sent) if sent else None
        average = sum(self.rtts) / len(self.rtts) if self.rtts else None
        values = [('LOSS', f'{loss:.1f}%' if loss is not None else '—',
                   T.BAD if loss and loss >= 5 else T.WARN if loss else T.GOOD),
                  ('AVERAGE', f'{average:.2f} ms' if average is not None else '—', T.HEAD),
                  ('LAST', f'{self.rtts[-1]:.2f} ms' if self.rtts else '—', T.ACCENT)]
        width = (self.W - 4*m) // 3
        for i, (label, value, colour) in enumerate(values):
            box = pygame.Rect(m + i*(width+m), self.hdr + P(60), width, P(54))
            pygame.draw.rect(s, T.PANEL, box, border_radius=P(7))
            pygame.draw.rect(s, colour, (box.x+P(4), box.y+P(7), P(3), box.h-P(14)), border_radius=P(2))
            text(s, label.capitalize(), (box.x+P(13), box.y+P(5)), 10, T.DIM)
            text(s, value, (box.x+P(13), box.y+P(22)), 17, colour if T.status_kind(colour) else T.FG, True, max_w=box.w-P(20))

        g = pygame.Rect(m, self.hdr + P(120), self.W - 2*m, self.H - self.hdr - P(144))
        pygame.draw.rect(s, T.PANEL, g, border_radius=P(7))
        text(s, 'Round trip (ms)', (g.x+P(10), g.y+P(6)), 11, T.DIM)
        text(s, 'Red: no reply   Amber: spike', (g.right-P(8), g.y+P(8)), 10, T.DIM, anchor='topright')
        plot = pygame.Rect(g.x+P(44), g.y+P(30), g.w-P(56), g.h-P(52))
        # One bar per reply, newest on the right. Bars stay at least 4 px wide so each
        # sample remains distinguishable on the panel; older samples scroll off the left.
        hist = self.history[-min(200, max(1, plot.w // P(4))):]
        replies = sorted(v for v in hist if v is not None)
        top = max(1.0, (replies[-1] if replies else 1.0) * 1.15)
        median = replies[len(replies)//2] if replies else None
        for fraction in (0, 0.5, 1):
            y = plot.bottom - int(fraction * plot.h)
            pygame.draw.line(s, T.BORDER, (plot.x, y), (plot.right, y))
            text(s, f'{top*fraction:.1f}', (plot.x-P(6), y), 9, T.DIM, anchor='midright', max_w=P(36))
        if hist:
            # Whole-pixel pitch: a fractional step made gaps alternate between 1 and 2 px,
            # which showed as stray dark vertical lines that crawled as the chart scrolled.
            step = max(P(4), plot.w // max(len(hist), 12))
            gap = P(2) if step >= P(6) else P(1)
            for i, value in enumerate(hist):
                x0 = plot.right - (len(hist) - i) * step
                width = max(P(2), step - gap)
                if value is None:
                    pygame.draw.rect(s, T.BAD, (x0, plot.y, width, plot.h))
                    continue
                height = max(P(2), int(value / top * plot.h))
                spike = median is not None and value > max(2 * median, median + 0.5)
                pygame.draw.rect(s, T.WARN if spike else T.CAT,
                                 (x0, plot.bottom - height, width, height),
                                 border_top_left_radius=P(2) if width >= P(5) else 0,
                                 border_top_right_radius=P(2) if width >= P(5) else 0)
        if not hist:
            text(s, 'Waiting for ping results', plot.center, 12, T.DIM, anchor='center', max_w=plot.w)
        text(s, f'Latest {len(hist)} results', (plot.x, g.bottom-P(16)), 10, T.DIM)
        text(s, 'Newest →', (plot.right, g.bottom-P(16)), 10, T.DIM, anchor='topright')
        status = 'Running' if self.running() else 'Stopped' if sent else 'Ready'
        text(s, f'{status} · {sent} sent · {self.recv} received',
             (self.W//2, self.H-P(13)), 10, T.FG, anchor='center', max_w=self.W-P(16))

    def draw_body(self, s):
        if self.chart_view:
            self.draw_chart(s)
            return
        g = self.graph
        pygame.draw.rect(s, T.PANEL, g, border_radius=P(7))
        hist = self.history[-(g.w // P(4)):]
        vals = [v for v in hist if v is not None]
        top = max(vals) if vals else 1.0
        top = max(top, 1.0)
        x = g.right - P(4) * len(hist)
        for v in hist:
            if v is None:
                pygame.draw.rect(s, T.BAD, (x, g.y + P(2), P(3), g.h - P(4)))
            else:
                h = max(P(2), int((g.h - P(6)) * v / top))
                pygame.draw.rect(s, T.tint(T.CAT, .45), (x, g.bottom - P(3) - h, P(3), h))
            x += P(4)
        sent = self.max_seq
        loss = max(0, 100.0 * (sent - self.recv) / sent) if sent else 0.0
        lc = T.GOOD if loss == 0 else (T.WARN if loss < 5 else T.BAD)
        def label(txt, pos, size, col, bold=False, anchor="topleft", max_w=None):
            full = txt
            f = T.font(size, bold)
            if max_w:
                from ..widgets import ellipsize
                txt = ellipsize(f, txt, max_w)
            img = f.render(txt, True, col)
            r = img.get_rect(**{anchor: pos})
            pygame.draw.rect(s, T.PANEL, r.inflate(P(6), P(2)), border_radius=P(3))
            s.blit(img, r)
            if txt != full:
                from ..widgets import register_overflow
                register_overflow(s,r,full)
        label(f"Sent {sent}  Recv {self.recv}", (g.x + P(6), g.y + P(4)), 13, T.FG, True)
        label(f"Loss {loss:.1f}%", (g.right - P(6), g.y + P(4)), 13, lc, True, anchor="topright")
        if self.rtts:
            r = self.rtts
            avg = sum(r) / len(r)
            line = f"Last {r[-1]:.1f}  Avg {avg:.1f}  Min {min(r):.1f}  Max {max(r):.1f} ms"
        else:
            line = "Tap the field to change target, then Start"
        label(line, (g.x + P(6), g.y + P(24)), 12, T.DIM if not self.rtts else T.FG, max_w=g.w - P(12))
