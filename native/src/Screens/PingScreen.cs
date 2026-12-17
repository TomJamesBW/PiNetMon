using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Ping: latest result, live bar chart (one bar per reply, red = lost, amber = spike), stats strip and RAW output.</summary>
public sealed class PingScreen : ToolScreen
{
    static readonly int[] Counts = { 0, 5, 20, 100 };
    protected override string? CfgKey => "ping_target";
    int countI;
    Button btnCount = null!, btnView = null!;
    readonly List<(Button B, string Preset)> presets = new();
    R hero, chart, stats;
    bool raw;

    public PingScreen(App app) : base(app) { Title = "Ping"; }

    IcmpPing? Ping => Job as IcmpPing;

    protected override void Build()
    {
        int y = MakeTargetRow(Hdr + M);
        var names = Cfg.Strings("ping_presets").Take(Portrait ? 3 : 4).ToList();
        var specs = names.Select(p => (p == "gateway" ? "Gateway" : p, (Action)(() => SetTarget(p)))).ToList();
        specs.Add(("Count ∞", CycleCount));
        var (chips, y2) = MakeChips(y, specs);
        for (int i = 0; i < names.Count; i++) presets.Add((chips[i], names[i]));
        btnCount = chips[^1];
        y = y2;
        int statsH = Portrait ? 96 : 56;
        stats = new R(M, H - M - statsH, W - 2 * M, statsH);
        int mainH = stats.Y - M - y;
        if (Portrait)
        {
            hero = new R(M, y, W - 2 * M, 70);
            chart = new R(M, hero.Bottom + M, W - 2 * M, mainH - 70 - M);
        }
        else
        {
            hero = new R(M, y, 160, mainH);
            chart = new R(hero.Right + M, y, W - hero.Right - 2 * M, mainH);
        }
        btnView = Add(new Button(new R(chart.Right - 104, chart.Y + 5, 98, 22), "", ToggleView, "chip", fontSize: 10));
        Log = Add(new LogView(new R(hero.X, hero.Y, chart.Right - hero.X, mainH - 0), 11));
        Log.Visible = false;
        Log.Append("Tap the field to change target, then Start.", T.DIM);
        ApplyView();
        MarkPresets();
    }

    void ApplyView()
    {
        Log.Visible = raw;
        btnView.Segments = (new[] { "Chart", "Raw" }, raw ? 1 : 0);
        if (raw) btnView.Rect = new R(Log.Rect.Right - 104, Log.Rect.Y - 0, 98, 22);
        else btnView.Rect = new R(chart.Right - 104, chart.Y + 5, 98, 22);
        // Raw: the log fills the main area, with the switch above its top-right corner.
        Log.Rect = raw ? new R(hero.X, hero.Y + 26, chart.Right - hero.X, chart.Bottom - hero.Y - 26) : Log.Rect;
        Log.Layout();
        App.Dirty = true;
    }

    void ToggleView() { raw = !raw; ApplyView(); }

    void MarkPresets()
    {
        foreach (var (b, p) in presets) b.Style = p == Target ? "active" : "chip";
    }

    protected override void SetTarget(string v)
    {
        base.SetTarget(v);
        BtnTarget.Label = v == "gateway" ? $"Gateway · {N.GatewayFor(Iface) ?? "not found"}" : v;
        MarkPresets();
    }

    void CycleCount()
    {
        countI = (countI + 1) % Counts.Length;
        btnCount.Label = Counts[countI] > 0 ? $"Count {Counts[countI]}" : "Count ∞";
    }

    protected override void Start()
    {
        var tgt = N.ResolveAlias(Target, Iface);
        Begin(new IcmpPing(tgt, Iface, Counts[countI]), $"$ ping {(N.Link(Iface).Exists ? "-I " + Iface + " " : "")}{tgt}");
    }

    public override void OnEnter()
    {
        if (Target == "gateway") SetTarget("gateway");
    }

    // ---- drawing ------------------------------------------------------------------------

    sealed record Stats(int Sent, int Recv, double LossPct, double? Last, double? Min, double? Avg, double? Max, double? Jitter, bool LastLost);

    Stats Compute()
    {
        if (Ping == null) return new Stats(0, 0, 0, null, null, null, null, null, false);
        var (hist, r, sent, recv) = Ping.Snapshot();
        // A probe still waiting for its reply is not a loss yet.
        int done = Math.Max(0, sent - (hist.Count > 0 && hist[^1] == null && Ping.Running ? 1 : 0));
        double loss = done > 0 ? Math.Max(0, 100.0 * (done - recv) / done) : 0;
        double? jitter = r.Count > 1 ? r.Zip(r.Skip(1), (a, b) => Math.Abs(b - a)).Average() : null;
        bool lastLost = hist.Count > 1 && hist[^1] == null && !Ping.Running || hist.Count > 1 && hist[^2] == null && hist[^1] == null;
        return new Stats(sent, recv, loss, r.Count > 0 ? r[^1] : null, r.Count > 0 ? r.Min() : null, r.Count > 0 ? r.Average() : null,
            r.Count > 0 ? r.Max() : null, jitter, lastLost);
    }

    static string Ms(double? v) => v is null ? "–" : v < 10 ? v.Value.ToString("0.00") : v < 100 ? v.Value.ToString("0.0") : v.Value.ToString("0");

    static (string, Rgb) Quality(Stats s)
    {
        if (s.Sent == 0) return ("Ready", T.FAINT);
        if (s.Recv == 0) return (s.Sent > 1 ? "No reply" : "Waiting", s.Sent > 1 ? T.BAD : T.FAINT);
        if (s.LossPct > 5 || s.Avg > 150) return ("Poor", T.BAD);
        if (s.LossPct > 1 || s.Avg > 60 || s.Jitter > 30) return ("Fair", T.WARN);
        if (s.LossPct > 0 || s.Avg > 20) return ("Good", T.GOOD);
        return ("Excellent", T.GOOD);
    }

    public override void DrawBody()
    {
        var st = Compute();
        if (!raw) { DrawHero(st); DrawChart(st); }
        DrawStats(st);
    }

    void DrawHero(Stats st)
    {
        var c = Ui.C;
        var r = hero;
        c.Card(r, 10, T.PANEL);
        Ui.Text("LATEST", r.X + 12, r.Y + 8, 10, T.FAINT, true);
        int vy = Portrait ? r.Y + 40 : r.Y + 46;
        if (st.LastLost) c.Blit(T.FontPx(32, "bold"), "Timeout", T.BAD, r.X + 12, vy, Anchor.MidLeft);
        else
        {
            var big = T.FontPx(Portrait ? 36 : 44, "bold");
            var vr = c.Blit(big, Ms(st.Last), st.Last is null ? T.FAINT : T.FG, r.X + 11, vy, Anchor.MidLeft);
            if (st.Last != null) c.Blit(T.FontPx(17, "semibold"), "ms", T.DIM, vr.Right + 4, vy + 8, Anchor.MidLeft);
        }
        var (word, col) = Quality(st);
        var pf = T.FontPx(15, "semibold");
        int px = Portrait ? r.Right - 12 - pf.Size(word).W - 30 : r.X + 12;
        int py = Portrait ? r.Y + 10 : r.Bottom - 38;
        var pill = new R(px, py, pf.Size(word).W + 30, 26);
        c.Rect(T.Tint(col, 0.20), pill, 0, 13);
        c.Circle(col, pill.X + 13, pill.CenterY, 4);
        c.Blit(pf, word, col.Mix(T.FG, 0.25), pill.X + 23, pill.CenterY, Anchor.MidLeft);
        var p = Ping;
        string sub = p == null ? "tap Start" : p.Address != "" && p.Address != Target ? p.Address : p.Running ? "every 1 s" : "stopped";
        if (Portrait) Ui.Text(sub, r.Right - 12, r.Bottom - 12, 11, T.FAINT, anchor: Anchor.MidRight, maxW: 150);
        else Ui.Text(sub, r.X + 12, pill.Y - 14, 11, T.FAINT, anchor: Anchor.MidLeft, maxW: r.W - 24);
    }

    void DrawChart(Stats st)
    {
        var c = Ui.C;
        var g = chart;
        c.Card(g, 10, T.PANEL);
        Ui.Text("Round trip (ms)", g.X + 12, g.Y + 9, 10, T.FAINT, true, maxW: g.W - 130);
        var plot = new R(g.X + 10, g.Y + 32, g.W - 44, g.H - 42);
        c.Rect(T.LOG_BG, plot.Inflate(4, 4), 0, 6);
        var (hist, rtts, _, _) = Ping?.Snapshot() ?? (new List<double?>(), new List<double>(), 0, 0);
        // Fixed-width columns: the chart holds the last ten replies and older ones scroll off
        // the left, so bars never change width as the run grows.
        const int Visible = 10;
        var view = hist.Skip(Math.Max(0, hist.Count - Visible)).ToList();
        // Scale and spike threshold come from the last minute of replies, not just the ten on
        // screen, and the scale rounds up to 1/2/5 steps, so bars don't jump as samples scroll.
        var replies = rtts.Skip(Math.Max(0, rtts.Count - 60)).OrderBy(v => v).ToList();
        double top = NiceCeiling((replies.Count > 0 ? replies[^1] : 1.0) * 1.15);
        double? median = replies.Count > 0 ? replies[replies.Count / 2] : null;
        foreach (var frac in new[] { 0.0, 0.5, 1.0 })
        {
            int y = plot.Bottom - (int)(frac * plot.H);
            if (frac > 0) c.Line(T.PANEL2, plot.X, y, plot.Right, y, 1);
            Ui.Text((top * frac).ToString(top * frac < 10 ? "0.#" : "0"), plot.Right + 8, y, 9, T.FAINT, anchor: Anchor.MidLeft, maxW: 30);
        }
        if (view.Count == 0)
        {
            Ui.Text(Ping == null ? "Waiting for ping results" : "Sending…", plot.CenterX, plot.CenterY, 12, T.FAINT, anchor: Anchor.Center, maxW: plot.W);
            return;
        }
        // Whole-pixel pitch, newest bar at the right edge.
        int step = plot.W / Visible;
        int gap = Math.Max(2, step / 6);
        bool pending = Ping?.Running == true;
        for (int i = 0; i < view.Count; i++)
        {
            int x0 = plot.Right - (view.Count - i) * step + gap;
            int width = step - gap;
            if (view[i] is not double v)
            {
                if (pending && i == view.Count - 1) continue;   // still waiting for this reply
                c.Rect(T.BAD.WithAlpha(0.85), new R(x0, plot.Y, width, plot.H), 0, 3);
                continue;
            }
            int height = Math.Max(2, (int)(v / top * plot.H));
            bool spike = median is double md && v > Math.Max(2 * md, md + 0.5);
            c.Rect(spike ? T.WARN : T.CAT, new R(x0, plot.Bottom - height, width, height), 0, 3);
        }
        if (st.Avg is double avg)
        {
            int ay = plot.Bottom - (int)(Math.Min(avg / top, 1) * plot.H);
            for (int x = plot.X; x < plot.Right; x += 7) c.Line(T.FG.WithAlpha(0.35), x, ay, Math.Min(x + 3, plot.Right), ay, 1);
        }
    }

    static double NiceCeiling(double v)
    {
        double mag = Math.Pow(10, Math.Floor(Math.Log10(Math.Max(v, 1.0))));
        foreach (var m in new[] { 1.0, 2.0, 5.0, 10.0 }) if (m * mag >= v) return m * mag;
        return 10 * mag;
    }

    void DrawStats(Stats st)
    {
        var c = Ui.C;
        var r = stats;
        c.Card(r, 10, T.PANEL);
        (string Label, string Value, Rgb Colour)[] cells =
        {
            ("Sent", st.Sent.ToString(), T.FG),
            ("Received", st.Recv.ToString(), T.FG),
            ("Loss", st.Sent == 0 ? "–" : $"{st.LossPct:0.#}%", st.LossPct > 0 ? (st.LossPct >= 5 ? T.BAD : T.WARN) : T.FG),
            ("Min", Ms(st.Min), T.FG), ("Avg", Ms(st.Avg), T.FG), ("Max", Ms(st.Max), T.FG), ("Jitter", Ms(st.Jitter), T.FG),
        };
        int perRow = Portrait ? 4 : 7, rows = (cells.Length + perRow - 1) / perRow;
        double cw = r.W / (double)perRow, rh = r.H / (double)rows;
        for (int i = 0; i < cells.Length; i++)
        {
            int row = i / perRow, col = i % perRow;
            double cx = r.X + cw * col + cw / 2, top = r.Y + rh * row;
            if (col > 0) c.Line(T.EDGE, (int)(r.X + cw * col), top + 10, (int)(r.X + cw * col), top + rh - 10, 1);
            Ui.Text(cells[i].Label, cx, top + rh * 0.31, 10, T.FAINT, true, anchor: Anchor.Center);
            c.Blit(T.FontPx(19, "semibold"), c.Ellipsize(T.FontPx(19, "semibold"), cells[i].Value, cw - 6), cells[i].Colour, cx, top + rh * 0.66, Anchor.Center);
        }
    }

    public override bool Update()
    {
        bool changed = PumpJob(t => t.Contains("bytes from") ? T.GOOD : t.Contains("no answer") || t.Contains("Unreachable") || t.Contains("unknown") ? T.BAD : t.StartsWith("---") || t.Contains("packet loss") || t.StartsWith("rtt") ? T.HEAD : null);
        return changed || (Ping?.Running ?? false) && changed;
    }

    /// <summary>For screenshots: show a finished run.</summary>
    public void LoadDemo(IcmpPing p) { Job = p; }
}
