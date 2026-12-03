"""Wi-Fi heat map survey: set up, walk the site recording points, save with heatmap.html."""
import time

import pygame

from .. import netutil as N
from .. import theme as T
from ..theme import P
from ..tools import heatmap as HM
from ..tools import wifi as W
from ..widgets import Button, ListView, LogView, ellipsize, signal_bars, text
from .base import Screen


def signal_colour(dbm):
    if dbm is None:
        return T.FAINT
    return T.GOOD if dbm >= -67 else T.WARN if dbm >= -75 else T.BAD


def storage_label(dest):
    if not dest or dest.get("kind") == "local":
        return "On device"
    return "USB: " + (dest.get("label") or dest.get("path", ""))


class HeatmapSetupScreen(Screen):
    """Survey name, optional grid, walk order, scans per point, adapter and storage."""
    title = "Wi-Fi heat map"

    def __init__(self, app, iface=None):
        self.wifs = W.wireless_ifaces()
        self.wif = iface if iface in self.wifs else (self.wifs[0] if self.wifs else None)
        self.message = ""
        self._ident = {}
        super().__init__(app)

    def build(self):
        specs = [("name", "Survey name", self.edit_name),
                 ("grid", "Grid on the unit", self.edit_grid),
                 ("order", "Walk order", self.cycle_order),
                 ("samples", "Scans per point", self.cycle_samples),
                 ("adapter", "Wi-Fi adapter", self.cycle_adapter),
                 ("storage", "Save to", self.choose_storage)]
        gap, top = P(6), self.hdr + P(6)
        cols = 1 if self.portrait else 2
        rows = (len(specs) + cols - 1) // cols
        width = (self.W - (cols + 1) * gap) // cols
        height = (self.H - top - P(66) - (rows - 1) * gap) // rows
        self.buttons = {}
        for i, (key, label, fn) in enumerate(specs):
            self.buttons[key] = self.add(Button((gap + (i % cols) * (width + gap),
                                                 top + (i // cols) * (height + gap), width, height),
                                                label, fn, sub=" ", font_size=15))
        y = self.H - P(42)
        half = (self.W - 3 * gap) // 2
        self.b_start = self.add(Button((gap, y, half, P(36)), "▶ Start survey", self.start,
                                       style="primary", font_size=15))
        self.b_resume = self.add(Button((2 * gap + half, y, self.W - 3 * gap - half, P(36)),
                                        "Resume", self.resume, font_size=13))
        self.refresh()

    def refresh(self):
        b, cfg = self.buttons, self.cfg
        b["name"].sub = cfg.get("survey_name") or "tap to enter"
        grid = cfg.get("survey_grid")
        b["grid"].sub = f"{grid.replace('x', ' × ')} · choose each cell" if grid else \
            "Off · numbered in walk order"
        b["order"].sub = {"rows": "Row by row", "snake": "Snake (alternate rows)"}[
            cfg.get("survey_order") if cfg.get("survey_order") in HM.ORDERS else "snake"]
        n = cfg.get("survey_samples") or 3
        b["samples"].sub = f"{n} scan{'s' if n != 1 else ''} averaged · about {n * 4} s"
        ident = self.identity()
        b["adapter"].sub = " · ".join(x for x in (self.wif, ident.get("label"), ident.get("mac"))
                                      if x) if self.wif else "no Wi-Fi adapter"
        b["storage"].sub = storage_label(cfg.get("survey_storage"))
        saved = HM.load_autosave()
        self.b_resume.enabled = saved is not None
        self.b_resume.label = (f"Resume · {saved['name'][:18]} ({len(saved['points'])})"
                               if saved else "Nothing to resume")
        self.b_start.enabled = self.wif is not None

    def on_resume(self):
        self.refresh()

    def edit_name(self):
        def done(value):
            self.cfg.set("survey_name", " ".join(value.split())[:60])
            self.refresh()
        self.keyboard("Survey name (site, floor…)", self.cfg.get("survey_name"), done,
                      allow_empty=True)

    def edit_grid(self):
        def done(value):
            try:
                grid = HM.parse_grid(value)
            except ValueError as error:
                self.message = str(error)
                return
            self.message = ""
            self.cfg.set("survey_grid", f"{grid[0]}x{grid[1]}" if grid else "")
            self.refresh()
        self.keyboard("Grid rows x columns (blank = off)", self.cfg.get("survey_grid"), done,
                      allow_empty=True)

    def cycle_order(self):
        cur = self.cfg.get("survey_order")
        self.cfg.set("survey_order", "rows" if cur == "snake" else "snake")
        self.refresh()

    def cycle_samples(self):
        opts = list(HM.SAMPLE_CHOICES)
        cur = self.cfg.get("survey_samples")
        self.cfg.set("survey_samples", opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else 3)
        self.refresh()

    def identity(self):
        """Adapter record for the selected interface (cached: `iw` is slow on some radios)."""
        if not self.wif:
            return {}
        if self.wif not in self._ident:
            try:
                self._ident[self.wif] = W.adapter_identity(self.wif)
            except OSError:
                self._ident[self.wif] = {"iface": self.wif}
        return self._ident[self.wif]

    def cycle_adapter(self):
        self.wifs = W.wireless_ifaces()
        if self.wifs:
            i = self.wifs.index(self.wif) + 1 if self.wif in self.wifs else 0
            self.wif = self.wifs[i % len(self.wifs)]
        else:
            self.wif = None
        self.refresh()

    def choose_storage(self):
        from .autotest import ChoiceScreen, storage_choices

        def selected(value):
            self.cfg.set("survey_storage", value)
            self.refresh()
        choices = storage_choices()
        choices[0] = dict(choices[0], detail="Kept on the unit; choose USB to get heatmap.html")
        self.app.push(ChoiceScreen(self.app, "Save survey to", choices, selected))

    def start(self):
        if not self.wif:
            return
        grid = HM.parse_grid(self.cfg.get("survey_grid") or "")
        order = self.cfg.get("survey_order") if self.cfg.get("survey_order") in HM.ORDERS else "snake"
        survey = HM.new_survey(self.cfg.get("survey_name") or "Wi-Fi survey",
                               self.cfg.get("device_name"), self.wif,
                               self.cfg.get("survey_samples") or 3, grid, order,
                               adapter=self.identity())
        self.app.push(SurveyScreen(self.app, survey, self.wif))

    def resume(self):
        survey = HM.load_autosave()
        if survey:
            iface = survey["adapter"].get("iface")
            if iface not in W.wireless_ifaces():
                # The original radio is gone: record the one that takes the remaining points.
                iface = self.wif
                if iface:
                    survey["adapter"] = dict(self.identity(), iface=iface)
            self.app.push(SurveyScreen(self.app, survey, iface))

    def draw_body(self, s):
        gap = HM.scan_gap_note(self.identity())
        note = self.message or gap
        text(s, note or "Readings are averaged scans of every network heard. "
             "Save to USB for heatmap.html.", (P(6), self.H - P(56)), 11,
             T.WARN if note else T.DIM, max_w=self.W - P(12))


class CellButton(Button):
    """One grid cell: coloured by the shown network's signal once recorded."""

    def __init__(self, rect, cell, screen):
        super().__init__(rect, HM.cell_label(cell), lambda: screen.pick(cell), style="chip",
                         radius=4)
        self.cell = cell
        self.screen = screen

    def draw(self, s):
        sc = self.screen
        point = sc.point_at(self.cell)
        r = self.rect
        dbm = HM.best_signal(point, sc.shown) if point else None
        if point:
            bg = T.tint(signal_colour(dbm), .55)
        else:
            bg = T.PANEL2 if self.pressed else T.PANEL
        pygame.draw.rect(s, bg, r, border_radius=self.radius)
        if self.cell == sc.target:
            pygame.draw.rect(s, T.CAT, r, P(2), border_radius=self.radius)
        small = r.h < P(34) or r.w < P(34)
        f = T.font(10 if small else 11, True)
        label = f.render(self.label, True, T.FG if point else T.DIM)
        if point and not small:
            s.blit(label, label.get_rect(midtop=(r.centerx, r.y + P(2))))
            v = T.font(11, True).render("–" if dbm is None else f"{dbm:.0f}", True, T.FG)
            s.blit(v, v.get_rect(midbottom=(r.centerx, r.bottom - P(2))))
        else:
            s.blit(label, label.get_rect(center=r.center))


class SurveyScreen(Screen):
    """Record a point here, move on, repeat; save sends JSON and heatmap.html to the drive."""
    title = "Heat map survey"

    def __init__(self, app, survey, iface):
        self.survey = survey
        self.wif = iface
        self.job = None
        self.save_job = None
        self.saved_points = None
        gap = HM.scan_gap_note(survey.get("adapter"))
        self.message = (gap + ". Stand at the first point and press Record.", T.WARN) if gap \
            else ("Stand at the first point and press Record.", T.DIM)
        self.shown = None
        self.target = HM.next_cell(survey) if survey.get("grid") else None
        super().__init__(app)

    # ---------------------------------------------------------------- layout
    def build(self):
        m = self.m
        top = self.hdr + m
        if self.portrait:
            area = pygame.Rect(m, top, self.W - 2 * m, int((self.H - top) * .5))
            panel = pygame.Rect(m, area.bottom + m, self.W - 2 * m, self.H - area.bottom - 2 * m)
        else:
            pw = P(178)
            area = pygame.Rect(m, top, self.W - pw - 3 * m, self.H - top - m)
            panel = pygame.Rect(area.right + m, top, pw, self.H - top - m)
        self.area, self.panel = area, panel
        self.cells = []
        grid = self.survey.get("grid")
        if grid:
            rows, cols = grid["rows"], grid["cols"]
            gap = P(3) if max(rows, cols) <= 8 else P(2)
            cw = (area.w - (cols - 1) * gap) / cols
            ch = (area.h - P(16) - (rows - 1) * gap) / rows
            for r in range(rows):
                for c in range(cols):
                    rect = (int(area.x + c * (cw + gap)), int(area.y + P(16) + r * (ch + gap)),
                            int(cw), int(ch))
                    self.cells.append(self.add(CellButton(rect, [r, c], self)))
            self.list = None
        else:
            self.list = self.add(ListView(area, P(40), self.render_row, self.open_point,
                                          "No points yet"))
        # Panel: status card, then the controls.
        bh = P(34)
        y = panel.bottom
        controls = [("save", "Save & export", self.save, "normal"),
                    ("undo", "Undo last", self.undo, "chip"),
                    ("show", "Show: any", self.cycle_shown, "chip"),
                    ("rec", "● Record", self.record, "primary")]
        if self.portrait:
            n = len(controls)
            w = (panel.w - (n - 1) * m) // n
            y = panel.bottom - P(40)
            self.btn = {}
            for i, (key, label, fn, st) in enumerate(reversed(controls)):
                self.btn[key] = self.add(Button((panel.x + i * (w + m), y, w, P(40)), label, fn,
                                                style=st, font_size=13))
            self.card = pygame.Rect(panel.x, panel.y, panel.w, y - m - panel.y)
        else:
            self.btn = {}
            for key, label, fn, st in controls:
                h = P(46) if key == "rec" else bh
                y -= h
                self.btn[key] = self.add(Button((panel.x, y, panel.w, h), label, fn, style=st,
                                                font_size=16 if key == "rec" else 13))
                y -= m
            self.card = pygame.Rect(panel.x, panel.y, panel.w, y - panel.y)
        self.refresh()

    def focus_targets(self):
        # Start on Record: the button used at every point.
        from ..focus import widget_targets
        targets = widget_targets(self, self.widgets)
        if not getattr(self, "_focus_key", None):
            self._focus_key = ("w", id(self.btn["rec"]))
        return targets

    # ---------------------------------------------------------------- state
    def point_at(self, cell):
        return next((p for p in self.survey["points"] if p.get("cell") == list(cell)), None)

    def refresh(self):
        if self.list is not None:
            self.list.set_items(list(reversed(self.survey["points"])))
            self.list.offset = 0
        busy = self.job is not None and self.job.running
        self.btn["rec"].label = "■ Cancel" if busy else "● Record"
        self.btn["rec"].style = "stop" if busy else "primary"
        self.btn["rec"].enabled = (not self.survey.get("grid") or self.target is not None or busy)
        self.btn["undo"].enabled = bool(self.survey["points"]) and not busy
        saving = self.save_job is not None and self.save_job.running
        self.btn["save"].enabled = bool(self.survey["points"]) and not busy and not saving
        self.btn["save"].label = "Saving…" if saving else "Save & export"
        self.btn["show"].label = "Show: " + (self.shown or "any network")

    def pick(self, cell):
        if self.job and self.job.running:
            return
        self.target = list(cell)
        done = self.point_at(cell)
        self.message = ((f"{HM.cell_label(cell)} has a reading; Record replaces it.", T.WARN)
                        if done else (f"Stand at {HM.cell_label(cell)} and press Record.", T.DIM))
        self.refresh()

    def cycle_shown(self):
        names = [None] + HM.ssids(self.survey)
        i = names.index(self.shown) + 1 if self.shown in names else 0
        self.shown = names[i % len(names)]
        self.refresh()

    # ---------------------------------------------------------------- actions
    def record(self):
        if self.job and self.job.running:
            self.job.stop()
            self.message = ("Cancelling…", T.WARN)
            return
        cell = self.target if self.survey.get("grid") else None
        samples = self.survey["samples_per_point"]
        iface = self.wif

        def work(job):
            job.point = HM.measure(job, iface, samples)
        self.job = N.ThreadJob(work)
        self.job.cell = cell
        self.job.progress = (0, samples)
        self.message = ("Scanning… hold the unit still.", T.ACCENT)
        self.refresh()

    def finish_record(self, job):
        point = getattr(job, "point", None)
        if job.cancel and point is None:
            self.message = ("Point cancelled.", T.WARN)
            return
        if point is None:
            error = job.lines[-1][0] if job.lines else "Scan failed"
            self.message = (error.replace("Error: ", ""), T.BAD)
            return
        try:
            added = HM.add_point(self.survey, point, job.cell)
        except ValueError as error:
            self.message = (str(error), T.BAD)
            return
        try:
            HM.autosave(self.survey)
        except OSError:
            pass
        if self.shown is None and point.get("connected"):
            self.shown = point["connected"].get("ssid") or None
        best = HM.best_signal(added, self.shown)
        where = HM.cell_label(job.cell) or f"Point {added['n']}"
        self.message = (f"{where} saved · {len(point['readings'])} networks · "
                        + ("not heard" if best is None else f"{best:.0f} dBm"), T.GOOD)
        if self.survey.get("grid"):
            self.target = HM.next_cell(self.survey, job.cell)
            if self.target is None:
                self.message = ("Every cell has a reading. Save & export.", T.GOOD)

    def undo(self):
        if not self.survey["points"] or (self.job and self.job.running):
            return
        last = self.survey["points"][-1]
        HM.remove_last(self.survey)
        if last.get("cell"):
            self.target = last["cell"]
        try:
            HM.autosave(self.survey) if self.survey["points"] else HM.clear_autosave()
        except OSError:
            pass
        self.message = (f"Removed {HM.cell_label(last.get('cell')) or 'point ' + str(last['n'])}.",
                        T.WARN)
        self.refresh()

    def save(self):
        if not self.survey["points"] or (self.save_job and self.save_job.running):
            return
        destination = dict(self.cfg.get("survey_storage") or {"kind": "local"})
        survey = dict(self.survey, points=list(self.survey["points"]))

        def work(job):
            job.paths = HM.save_to_destination(survey, destination)
        self.save_job = N.ThreadJob(work)
        self.save_job.count = len(survey["points"])
        self.save_job.destination = destination
        self.message = ("Saving…", T.ACCENT)
        self.refresh()

    def finish_save(self, job):
        paths = getattr(job, "paths", None)
        if not paths:
            error = job.lines[-1][0] if job.lines else "Save failed"
            self.message = (error.replace("Error: ", ""), T.BAD)
            return
        self.saved_points = job.count
        if job.count == len(self.survey["points"]):
            HM.clear_autosave()
        if job.destination.get("kind") == "usb":
            self.message = ("Saved to USB with heatmap.html. Eject before removing.", T.GOOD)
        else:
            self.message = ("Saved on the unit. Choose USB to get heatmap.html.", T.GOOD)

    def open_point(self, point):
        self.app.push(SurveyPointScreen(self.app, point))

    def go_back(self):
        if self.job and self.job.running:
            self.job.stop()
        super().go_back()

    def update(self):
        changed = False
        if self.job is not None:
            if self.job.running:
                changed = int(time.time() * 4) != getattr(self, "_tick", None)
                self._tick = int(time.time() * 4)
            else:
                job, self.job = self.job, None
                self.finish_record(job)
                self.refresh()
                changed = True
        if self.save_job is not None and not self.save_job.running:
            job, self.save_job = self.save_job, None
            self.finish_save(job)
            self.refresh()
            changed = True
        return changed

    # ---------------------------------------------------------------- drawing
    def render_row(self, s, r, p, pressed):
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        best = HM.best_signal(p, self.shown)
        text(s, f"Point {p['n']}", (r.x + P(8), r.y + P(3)), 13, T.FG, True)
        text(s, f"{len(p['readings'])} networks · {p['at'][11:19]} UTC", (r.x + P(8), r.y + P(21)),
             10, T.DIM, max_w=r.w - P(90))
        label = "not heard" if best is None else f"{best:.0f} dBm"
        text(s, label, (r.right - P(30), r.centery), 13, signal_colour(best), True,
             anchor="midright")
        signal_bars(s, r.right - P(24), r.centery - P(6), best, 12)

    def draw_body(self, s):
        sv = self.survey
        if sv.get("grid"):
            text(s, f"{sv['grid']['rows']} × {sv['grid']['cols']} grid · tap the cell you are "
                    "standing in", (self.area.x, self.area.y), 10, T.DIM, max_w=self.area.w)
        c = self.card
        pygame.draw.rect(s, T.PANEL, c, border_radius=P(7))
        x, y, w = c.x + P(8), c.y + P(6), c.w - P(16)
        if sv.get("grid"):
            head = f"Cell {HM.cell_label(self.target)}" if self.target else "Grid complete"
        else:
            head = f"Point {max([p['n'] for p in sv['points']], default=0) + 1}"
        text(s, head, (x, y), 18, T.FG, True, max_w=w)
        y += P(26)
        if self.job and self.job.running:
            done, total = getattr(self.job, "progress", (0, 1))
            text(s, f"Scan {min(done + 1, total)} of {total}", (x, y), 12, T.ACCENT, True)
            bar = pygame.Rect(x, y + P(18), w, P(6))
            pygame.draw.rect(s, T.PANEL2, bar, border_radius=P(3))
            pygame.draw.rect(s, T.CAT, (bar.x, bar.y, int(bar.w * done / max(1, total)), bar.h),
                             border_radius=P(3))
            y += P(30)
        else:
            text(s, f"{len(sv['points'])} recorded · {sv['samples_per_point']} scans each",
                 (x, y), 11, T.DIM, max_w=w)
            y += P(18)
            unsaved = self.saved_points != len(sv["points"]) and sv["points"]
            text(s, "Not saved yet" if unsaved else ("Saved" if sv["points"] else ""),
                 (x, y), 11, T.WARN if unsaved else T.GOOD, max_w=w)
            y += P(18)
        msg, colour = self.message
        f = T.font(11)
        for line in wrap(f, msg, w)[:max(1, (c.bottom - y - P(4)) // f.get_linesize())]:
            s.blit(f.render(line, True, colour), (x, y))
            y += f.get_linesize()


def wrap(font, words, width):
    lines, cur = [], ""
    for word in str(words).split():
        trial = (cur + " " + word).strip()
        if font.size(trial)[0] <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return [ellipsize(font, line, width) for line in lines]


class SurveyPointScreen(Screen):
    """Every network heard at one point, strongest first."""

    def __init__(self, app, point):
        self.point = point
        self.title = (f"Cell {HM.cell_label(point['cell'])}" if point.get("cell")
                      else f"Point {point['n']}")
        super().__init__(app)

    def build(self):
        m = self.m
        self.log = self.add(LogView((m, self.hdr + m, self.W - 2 * m, self.H - self.hdr - 2 * m),
                                    size=11, cont_indent=2))
        p = self.point
        self.log.append(f"{p['at']} · {p['scans']} scans · {len(p['readings'])} networks", T.HEAD)
        if p.get("connected"):
            c = p["connected"]
            self.log.append(f"Connected: {c.get('ssid')} {c.get('bssid')} {c.get('signal')} dBm "
                            f"{c.get('tx_rate') or ''}", T.DIM)
        self.log.append("")
        self.log.append(f"{'dBm':>5} {'min':>4} {'max':>4} {'ch':>4}  {'heard':<5} SSID / BSSID", T.DIM)
        for r in p["readings"]:
            lo, hi = r.get("signal_min", r["signal"]), r.get("signal_max", r["signal"])
            self.log.append(f"{r['signal']:>5.0f} {lo:>4.0f} {hi:>4.0f} "
                            f"{r.get('channel', 0):>4}  {r.get('seen', 1)}/{p['scans']:<3} "
                            f"{r.get('ssid') or '(hidden)'}  {r['bssid']}",
                            signal_colour(r["signal"]))
        self.log.top = 0
        self.log.follow = False
