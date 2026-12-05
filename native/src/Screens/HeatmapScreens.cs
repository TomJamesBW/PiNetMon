using System.Text.Json.Nodes;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public static class HeatmapUi
{
    public static Rgb SignalColour(double? dbm) => dbm is null ? T.FAINT : dbm >= -67 ? T.GOOD : dbm >= -75 ? T.WARN : T.BAD;

    public static string StorageLabel(JsonNode? dest)
    {
        if (dest == null || N.S(dest, "kind", "local") == "local") return "On device";
        var label = N.S(dest, "label");
        return "USB: " + (label != "" ? label : N.S(dest, "path"));
    }

    public static List<string> Wrap(Font f, string words, double width)
    {
        var lines = new List<string>();
        var cur = "";
        foreach (var word in words.Split(' ', StringSplitOptions.RemoveEmptyEntries))
        {
            var trial = (cur + " " + word).Trim();
            if (f.Size(trial).W <= width || cur == "") cur = trial;
            else { lines.Add(cur); cur = word; }
        }
        if (cur != "") lines.Add(cur);
        return lines.Select(l => Ui.Ellipsize(f, l, width)).ToList();
    }
}

/// <summary>Survey name, optional grid, walk order, scans per point, adapter and storage.</summary>
public sealed class HeatmapSetupScreen : Screen
{
    List<string> wifs;
    string? wif;
    string message = "";
    readonly Dictionary<string, Dictionary<string, object?>> ident = new();
    readonly Dictionary<string, Button> buttons = new();
    Button bStart = null!, bResume = null!;

    public HeatmapSetupScreen(App app, string? iface = null) : base(app)
    {
        Title = "Wi-Fi heat map";
        wifs = WifiTool.WirelessIfaces();
        wif = iface != null && wifs.Contains(iface) ? iface : wifs.FirstOrDefault();
    }

    protected override void Build()
    {
        var specs = new (string, string, Action)[]
        {
            ("name", "Survey name", EditName), ("grid", "Grid on the unit", EditGrid), ("order", "Walk order", CycleOrder),
            ("samples", "Scans per point", CycleSamples), ("adapter", "Wi-Fi adapter", CycleAdapter), ("storage", "Save to", ChooseStorage),
        };
        int gap = 6, top = Hdr + 6, cols = Portrait ? 1 : 2, rows = (specs.Length + cols - 1) / cols;
        int width = (W - (cols + 1) * gap) / cols, height = (H - top - 66 - (rows - 1) * gap) / rows;
        for (int i = 0; i < specs.Length; i++)
            buttons[specs[i].Item1] = Add(new Button(new R(gap + (i % cols) * (width + gap), top + (i / cols) * (height + gap), width, height), specs[i].Item2, specs[i].Item3, sub: " ", fontSize: 15));
        int y = H - 42, half = (W - 3 * gap) / 2;
        bStart = Add(new Button(new R(gap, y, half, 36), "▶ Start survey", Start, "primary", fontSize: 15));
        bResume = Add(new Button(new R(2 * gap + half, y, W - 3 * gap - half, 36), "Resume", Resume, fontSize: 13));
        Refresh();
    }

    void Refresh()
    {
        var b = buttons;
        var name = Cfg.Str("survey_name");
        b["name"].Sub = name != "" ? name : "tap to enter";
        var grid = Cfg.Str("survey_grid");
        b["grid"].Sub = grid != "" ? $"{grid.Replace("x", " × ")} · choose each cell" : "Off · numbered in walk order";
        var order = Heatmap.Orders.Contains(Cfg.Str("survey_order")) ? Cfg.Str("survey_order") : "snake";
        b["order"].Sub = order == "rows" ? "Row by row" : "Snake (alternate rows)";
        int n = Cfg.Int("survey_samples", 3);
        if (n == 0) n = 3;
        b["samples"].Sub = $"{n} scan{(n != 1 ? "s" : "")} averaged · about {n * 4} s";
        var id = Identity();
        b["adapter"].Sub = wif != null ? string.Join(" · ", new[] { wif, id.GetValueOrDefault("label")?.ToString(), id.GetValueOrDefault("mac")?.ToString() }.Where(x => !string.IsNullOrEmpty(x))) : "no Wi-Fi adapter";
        b["storage"].Sub = HeatmapUi.StorageLabel(Cfg.Get("survey_storage"));
        var saved = Heatmap.LoadAutosave();
        bResume.Enabled = saved != null;
        bResume.Label = saved != null ? $"Resume · {N.S(saved, "name")[..Math.Min(18, N.S(saved, "name").Length)]} ({Heatmap.Points(saved).Count})" : "Nothing to resume";
        bStart.Enabled = wif != null;
    }

    public override void OnResume() => Refresh();

    void EditName() => Keyboard("Survey name (site, floor…)", Cfg.Str("survey_name"), v =>
    {
        var nm = string.Join(' ', v.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        Cfg.Set("survey_name", nm[..Math.Min(60, nm.Length)]);
        Refresh();
    }, allowEmpty: true);

    void EditGrid() => Keyboard("Grid rows x columns (blank = off)", Cfg.Str("survey_grid"), v =>
    {
        (int, int)? grid;
        try { grid = Heatmap.ParseGrid(v); }
        catch (FormatException e) { message = e.Message; return; }
        message = "";
        Cfg.Set("survey_grid", grid is { } g ? $"{g.Item1}x{g.Item2}" : "");
        Refresh();
    }, allowEmpty: true);

    void CycleOrder() { Cfg.Set("survey_order", Cfg.Str("survey_order") == "snake" ? "rows" : "snake"); Refresh(); }

    void CycleSamples()
    {
        var opts = Heatmap.SampleChoices;
        int cur = Cfg.Int("survey_samples", 3);
        int i = Array.IndexOf(opts, cur);
        Cfg.Set("survey_samples", i >= 0 ? opts[(i + 1) % opts.Length] : 3);
        Refresh();
    }

    /// <summary>Adapter record for the selected interface (cached: `iw` is slow on some radios).</summary>
    Dictionary<string, object?> Identity()
    {
        if (wif == null) return new();
        if (!ident.ContainsKey(wif))
        {
            try { ident[wif] = WifiTool.AdapterIdentity(wif); }
            catch (IOException) { ident[wif] = new() { ["iface"] = wif }; }
        }
        return ident[wif];
    }

    void CycleAdapter()
    {
        wifs = WifiTool.WirelessIfaces();
        if (wifs.Count > 0) { int i = wif != null && wifs.Contains(wif) ? wifs.IndexOf(wif) + 1 : 0; wif = wifs[i % wifs.Count]; }
        else wif = null;
        Refresh();
    }

    void ChooseStorage()
    {
        var choices = AutoTestUi.StorageChoices();
        choices[0] = choices[0] with { Detail = "Kept on the unit; choose USB to get heatmap.html" };
        App.Push(new ChoiceScreen(App, "Save survey to", choices, v => { Cfg.Set("survey_storage", (v as JsonNode)?.DeepClone()); Refresh(); }));
    }

    void Start()
    {
        if (wif == null) return;
        (int, int)? grid = null;
        try { grid = Heatmap.ParseGrid(Cfg.Str("survey_grid")); } catch (FormatException) { }
        var order = Heatmap.Orders.Contains(Cfg.Str("survey_order")) ? Cfg.Str("survey_order") : "snake";
        int samples = Cfg.Int("survey_samples", 3);
        if (!Heatmap.SampleChoices.Contains(samples)) samples = 3;
        var name = Cfg.Str("survey_name");
        var survey = Heatmap.NewSurvey(name != "" ? name : "Wi-Fi survey", Cfg.Str("device_name"), wif, samples, grid, order, Identity());
        App.Push(new SurveyScreen(App, survey, wif));
    }

    void Resume()
    {
        var survey = Heatmap.LoadAutosave();
        if (survey == null) return;
        string? iface = N.S(survey["adapter"], "iface");
        if (!WifiTool.WirelessIfaces().Contains(iface))
        {
            // The original radio is gone: record the one that takes the remaining points.
            iface = wif;
            if (iface != null)
            {
                var ad = System.Text.Json.JsonSerializer.SerializeToNode(Identity())!.AsObject();
                ad["iface"] = iface;
                survey["adapter"] = ad;
            }
        }
        App.Push(new SurveyScreen(App, survey, iface));
    }

    public override void DrawBody()
    {
        var gap = Heatmap.ScanGapNote(System.Text.Json.JsonSerializer.SerializeToNode(Identity()));
        var note = message != "" ? message : gap;
        Ui.Text(note != "" ? note : "Readings are averaged scans of every network heard. Save to USB for heatmap.html.", 6, H - 56, 11, note != "" ? T.WARN : T.DIM, maxW: W - 12);
    }
}

/// <summary>One grid cell: coloured by the shown network's signal once recorded.</summary>
sealed class CellButton : Button
{
    public readonly (int R, int C) Cell;
    readonly SurveyScreen screen;

    public CellButton(R rect, (int, int) cell, SurveyScreen screen) : base(rect, Heatmap.CellLabel(cell), null, "chip", radius: 5)
    {
        Cell = cell; this.screen = screen;
        OnTap = () => screen.Pick(cell);
    }

    public override void Draw()
    {
        var c = Ui.C;
        var point = screen.PointAt(Cell);
        var r = Rect;
        double? dbm = point != null ? Heatmap.BestSignal(point, screen.Shown) : null;
        var bg = point != null ? T.Tint(HeatmapUi.SignalColour(dbm), .55) : Pressed ? T.PANEL2 : T.PANEL;
        c.Rect(bg, r, 0, Radius);
        if (Cell == screen.Target) c.Rect(T.CAT, r, 2, Radius);
        else if (point == null) c.Rect(T.EDGE, r, 1, Radius);
        bool small = r.H < 34 || r.W < 34;
        var f = T.Font(small ? 10 : 11, true);
        if (point != null && !small)
        {
            c.Blit(f, Label, T.FG, r.CenterX, r.Y + 2, Anchor.MidTop);
            c.Blit(T.Font(11, true), dbm is null ? "–" : $"{dbm:0}", T.FG, r.CenterX, r.Bottom - 2, Anchor.MidBottom);
        }
        else c.Blit(f, Label, point != null ? T.FG : T.DIM, r.CenterX, r.CenterY, Anchor.Center);
    }
}

/// <summary>Record a point here, move on, repeat; save sends JSON and heatmap.html to the drive.</summary>
public sealed class SurveyScreen : Screen
{
    readonly JsonObject survey;
    readonly string? wif;
    Heatmap.MeasureJob? job;
    (int, int)? jobCell;
    N.ThreadJob? saveJob;
    int saveCount;
    JsonObject? saveDest;
    object? savePaths;
    int? savedPoints;
    (string, Rgb) message;
    public string? Shown;
    public (int R, int C)? Target;
    R area, panel, card;
    ListView<JsonNode>? list;
    readonly Dictionary<string, Button> btn = new();
    int tick;

    public SurveyScreen(App app, JsonObject survey, string? iface) : base(app)
    {
        Title = "Heat map survey";
        this.survey = survey; wif = iface;
        var gap = Heatmap.ScanGapNote(survey["adapter"]);
        message = gap != "" ? (gap + ". Stand at the first point and press Record.", T.WARN) : ("Stand at the first point and press Record.", T.DIM);
        Target = Heatmap.GridOf(survey) != null ? Heatmap.NextCell(survey) : null;
    }

    protected override void Build()
    {
        int top = Hdr + M;
        if (Portrait)
        {
            area = new R(M, top, W - 2 * M, (int)((H - top) * .5));
            panel = new R(M, area.Bottom + M, W - 2 * M, H - area.Bottom - 2 * M);
        }
        else
        {
            int pw = 178;
            area = new R(M, top, W - pw - 3 * M, H - top - M);
            panel = new R(area.Right + M, top, pw, H - top - M);
        }
        if (Heatmap.GridOf(survey) is { } g)
        {
            int gap = Math.Max(g.Rows, g.Cols) <= 8 ? 3 : 2;
            double cw = (area.W - (g.Cols - 1) * gap) / (double)g.Cols, ch = (area.H - 16 - (g.Rows - 1) * gap) / (double)g.Rows;
            for (int r = 0; r < g.Rows; r++)
                for (int c = 0; c < g.Cols; c++)
                    Add(new CellButton(new R((int)(area.X + c * (cw + gap)), (int)(area.Y + 16 + r * (ch + gap)), (int)cw, (int)ch), (r, c), this));
        }
        else list = Add(new ListView<JsonNode>(area, 40, RenderRow, OpenPoint, "No points yet"));
        int bh = 34, y = panel.Bottom;
        var controls = new (string Key, string Label, Action Fn, string Style)[] { ("save", "Save & export", Save, "normal"), ("undo", "Undo last", Undo, "chip"), ("show", "Show: any", CycleShown, "chip"), ("rec", "Record", Record, "primary") };
        if (Portrait)
        {
            int n = controls.Length, w = (panel.W - (n - 1) * M) / n;
            y = panel.Bottom - 40;
            int i = 0;
            foreach (var (key, label, fn, st) in controls.Reverse()) btn[key] = Add(new Button(new R(panel.X + i++ * (w + M), y, w, 40), label, fn, st, fontSize: 13));
            card = new R(panel.X, panel.Y, panel.W, y - M - panel.Y);
        }
        else
        {
            foreach (var (key, label, fn, st) in controls)
            {
                int h = key == "rec" ? 46 : bh;
                y -= h;
                btn[key] = Add(new Button(new R(panel.X, y, panel.W, h), label, fn, st, fontSize: key == "rec" ? 16 : 13));
                y -= M;
            }
            card = new R(panel.X, panel.Y, panel.W, y - panel.Y);
        }
        btn["rec"].Icon = "capture";
        Refresh();
    }

    public override List<Focus.Target>? FocusTargets()
    {
        // Start on Record: the button used at every point.
        var targets = Focus.WidgetTargets(this, Widgets);
        FocusKey ??= ("w", (Widget)btn["rec"]);
        return targets;
    }

    public JsonNode? PointAt((int, int) cell) => Heatmap.Points(survey).FirstOrDefault(p => Heatmap.CellOf(p?["cell"]) == cell);

    void Refresh()
    {
        var pts = Heatmap.Points(survey);
        if (list != null) { list.SetItems(pts.Reverse().Select(p => p!)); list.Offset = 0; }
        bool busy = job is { Running: true };
        btn["rec"].Label = busy ? "Cancel" : "Record";
        btn["rec"].Icon = busy ? "stop" : "capture";
        btn["rec"].Style = busy ? "stop" : "primary";
        btn["rec"].Enabled = Heatmap.GridOf(survey) == null || Target != null || busy;
        btn["undo"].Enabled = pts.Count > 0 && !busy;
        bool saving = saveJob is { Running: true };
        btn["save"].Enabled = pts.Count > 0 && !busy && !saving;
        btn["save"].Label = saving ? "Saving…" : "Save & export";
        btn["show"].Label = "Show: " + (Shown ?? "any network");
    }

    public void Pick((int, int) cell)
    {
        if (job is { Running: true }) return;
        Target = cell;
        message = PointAt(cell) != null ? ($"{Heatmap.CellLabel(cell)} has a reading; Record replaces it.", T.WARN) : ($"Stand at {Heatmap.CellLabel(cell)} and press Record.", T.DIM);
        Refresh();
    }

    void CycleShown()
    {
        var names = new List<string?> { null };
        names.AddRange(Heatmap.Ssids(survey));
        int i = Shown != null && names.Contains(Shown) ? names.IndexOf(Shown) + 1 : 0;
        Shown = names[i % names.Count];
        Refresh();
    }

    void Record()
    {
        if (job is { Running: true }) { job.Stop(); message = ("Cancelling…", T.WARN); return; }
        jobCell = Heatmap.GridOf(survey) != null ? Target : null;
        int samples = survey["samples_per_point"]!.GetValue<int>();
        var iface = wif!;
        job = new Heatmap.MeasureJob(j => j.Point = Heatmap.Measure(j, iface, samples)) { Of = samples };
        message = ("Scanning… hold the unit still.", T.ACCENT);
        Refresh();
    }

    void FinishRecord(Heatmap.MeasureJob j)
    {
        var point = j.Point;
        if (j.Cancel && point == null) { message = ("Point cancelled.", T.WARN); return; }
        if (point == null)
        {
            var lines = j.Lines.All();
            message = ((lines.Count > 0 ? lines[^1].Text : "Scan failed").Replace("Error: ", ""), T.BAD);
            return;
        }
        JsonObject added;
        try { added = Heatmap.AddPoint(survey, point, jobCell); }
        catch (FormatException e) { message = (e.Message, T.BAD); return; }
        try { Heatmap.Autosave(survey); } catch { }
        if (Shown == null && point["connected"] is JsonObject conn) { var s = N.S(conn, "ssid"); Shown = s != "" ? s : null; }
        var best = Heatmap.BestSignal(added, Shown);
        var where = Heatmap.CellLabel(jobCell);
        if (where == "") where = $"Point {added["n"]}";
        message = ($"{where} saved · {point["readings"]!.AsArray().Count} networks · " + (best is null ? "not heard" : $"{best:0} dBm"), T.GOOD);
        if (Heatmap.GridOf(survey) != null)
        {
            Target = Heatmap.NextCell(survey, jobCell);
            if (Target == null) message = ("Every cell has a reading. Save & export.", T.GOOD);
        }
    }

    void Undo()
    {
        var pts = Heatmap.Points(survey);
        if (pts.Count == 0 || job is { Running: true }) return;
        var last = pts[^1]!;
        Heatmap.RemoveLast(survey);
        if (Heatmap.CellOf(last["cell"]) is { } c) Target = c;
        try { if (pts.Count > 0) Heatmap.Autosave(survey); else Heatmap.ClearAutosave(); } catch { }
        var lbl = Heatmap.CellLabel(last["cell"]);
        message = ($"Removed {(lbl != "" ? lbl : "point " + last["n"])}.", T.WARN);
        Refresh();
    }

    void Save()
    {
        if (Heatmap.Points(survey).Count == 0 || saveJob is { Running: true }) return;
        var destination = (Cfg.Get("survey_storage") as JsonObject)?.DeepClone().AsObject() ?? new JsonObject { ["kind"] = "local" };
        var copy = survey.DeepClone().AsObject();
        savePaths = null;
        saveJob = new N.ThreadJob(_ => savePaths = Heatmap.SaveToDestination(copy, destination));
        saveCount = Heatmap.Points(copy).Count;
        saveDest = destination;
        message = ("Saving…", T.ACCENT);
        Refresh();
    }

    void FinishSave(N.ThreadJob j)
    {
        if (savePaths == null)
        {
            var lines = j.Lines.All();
            message = ((lines.Count > 0 ? lines[^1].Text : "Save failed").Replace("Error: ", ""), T.BAD);
            return;
        }
        savedPoints = saveCount;
        if (saveCount == Heatmap.Points(survey).Count) Heatmap.ClearAutosave();
        message = N.S(saveDest, "kind") == "usb" ? ("Saved to USB with heatmap.html. Eject before removing.", T.GOOD) : ("Saved on the unit. Choose USB to get heatmap.html.", T.GOOD);
    }

    void OpenPoint(JsonNode p) => App.Push(new SurveyPointScreen(App, p));

    public override void GoBack() { job?.Stop(); base.GoBack(); }

    public override bool Update()
    {
        bool changed = false;
        if (job != null)
        {
            if (job.Running) { int t = (int)(App.Now() * 4); changed = t != tick; tick = t; }
            else { var j = job; job = null; FinishRecord(j); Refresh(); changed = true; }
        }
        if (saveJob is { Running: false })
        {
            var j = saveJob; saveJob = null;
            FinishSave(j);
            Refresh();
            changed = true;
        }
        return changed;
    }

    void RenderRow(R r, JsonNode p, bool pressed)
    {
        Ui.C.Card(r, 7, pressed ? T.PANEL2 : T.PANEL);
        var best = Heatmap.BestSignal(p, Shown);
        Ui.Text($"Point {p["n"]}", r.X + 8, r.Y + 3, 13, T.FG, true);
        var at = N.S(p, "at");
        Ui.Text($"{p["readings"]!.AsArray().Count} networks · {(at.Length >= 19 ? at[11..19] : at)} UTC", r.X + 8, r.Y + 21, 10, T.DIM, maxW: r.W - 90);
        Ui.Text(best is null ? "not heard" : $"{best:0} dBm", r.Right - 30, r.CenterY, 13, HeatmapUi.SignalColour(best), true, anchor: Anchor.MidRight);
        Ui.SignalBars(r.Right - 24, r.CenterY - 6, (int?)best, 12);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var pts = Heatmap.Points(survey);
        if (Heatmap.GridOf(survey) is { } g) Ui.Text($"{g.Rows} × {g.Cols} grid · tap the cell you are standing in", area.X, area.Y, 10, T.DIM, maxW: area.W);
        c.Card(card, 10, T.PANEL);
        int x = card.X + 8, y = card.Y + 6, w = card.W - 16;
        string head = Heatmap.GridOf(survey) != null ? (Target != null ? $"Cell {Heatmap.CellLabel(Target)}" : "Grid complete") : $"Point {pts.Select(p => p!["n"]!.GetValue<int>()).DefaultIfEmpty(0).Max() + 1}";
        Ui.Text(head, x, y, 18, T.FG, true, maxW: w);
        y += 26;
        if (job is { Running: true })
        {
            int done = job.Done, total = Math.Max(1, job.Of);
            Ui.Text($"Scan {Math.Min(done + 1, total)} of {total}", x, y, 12, T.ACCENT, true);
            var bar = new R(x, y + 18, w, 6);
            c.Rect(T.PANEL2, bar, 0, 3);
            c.Rect(T.CAT, new R(bar.X, bar.Y, bar.W * done / total, bar.H), 0, 3);
            y += 30;
        }
        else
        {
            Ui.Text($"{pts.Count} recorded · {survey["samples_per_point"]} scans each", x, y, 11, T.DIM, maxW: w);
            y += 18;
            bool unsaved = savedPoints != pts.Count && pts.Count > 0;
            Ui.Text(unsaved ? "Not saved yet" : pts.Count > 0 ? "Saved" : "", x, y, 11, unsaved ? T.WARN : T.GOOD, maxW: w);
            y += 18;
        }
        var (msg, colour) = message;
        var f = T.Font(11);
        int maxLines = Math.Max(1, (card.Bottom - y - 4) / f.LineSize);
        foreach (var line in HeatmapUi.Wrap(f, msg, w).Take(maxLines)) { c.Blit(f, line, colour, x, y); y += f.LineSize; }
    }
}

/// <summary>Every network heard at one point, strongest first.</summary>
public sealed class SurveyPointScreen : Screen
{
    readonly JsonNode point;
    public SurveyPointScreen(App app, JsonNode point) : base(app)
    {
        this.point = point;
        Title = Heatmap.CellOf(point["cell"]) != null ? $"Cell {Heatmap.CellLabel(point["cell"])}" : $"Point {point["n"]}";
    }

    public override string? HeaderIcon => "survey";

    protected override void Build()
    {
        var log = Add(new LogView(new R(M, Hdr + M, W - 2 * M, H - Hdr - 2 * M), 11, 2));
        var p = point;
        var readings = p["readings"]!.AsArray();
        log.Append($"{N.S(p, "at")} · {p["scans"]} scans · {readings.Count} networks", T.HEAD);
        if (p["connected"] is JsonObject cn) log.Append($"Connected: {N.S(cn, "ssid")} {N.S(cn, "bssid")} {N.S(cn, "signal")} dBm {N.S(cn, "tx_rate")}", T.DIM);
        log.Append("");
        log.Append($"{"dBm",5} {"min",4} {"max",4} {"ch",4}  {"heard",-5} SSID / BSSID", T.DIM);
        int scans = p["scans"]!.GetValue<int>();
        foreach (var r in readings)
        {
            double sig = r!["signal"]!.GetValue<double>();
            double lo = r["signal_min"]?.GetValue<double>() ?? sig, hi = r["signal_max"]?.GetValue<double>() ?? sig;
            int ch = r["channel"]?.GetValue<int>() ?? 0, seen = r["seen"]?.GetValue<int>() ?? 1;
            var ssid = N.S(r, "ssid");
            log.Append($"{sig,5:0} {lo,4:0} {hi,4:0} {ch,4}  {$"{seen}/{scans}",-5} {(ssid != "" ? ssid : "(hidden)")}  {N.S(r, "bssid")}", HeatmapUi.SignalColour(sig));
        }
        log.Top = 0;
        log.Follow = false;
    }
}
