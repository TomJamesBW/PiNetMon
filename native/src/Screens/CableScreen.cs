using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Four-pair cable diagnostics panel with a separate RAW evidence page.</summary>
public sealed class CableScreen : Screen
{
    CableJob? job;
    int idx;
    string ifc = "";
    bool raw;
    static readonly (string Name, int Nvp)[] Nvps = { ("Cat5e", 69), ("Cat6", 72), ("Cat6A", 76) };
    int nvpIndex, testNvp;
    Button bNvp = null!, bView = null!, bGo = null!;
    R body;
    LogView log = null!;

    public CableScreen(App app) : base(app) { Title = "Cable Test"; }

    protected override void Build()
    {
        ifc = N.ListIfaces().FirstOrDefault(d => d.Driver == "bcmgenet")?.Name ?? Iface;
        nvpIndex = Math.Max(0, Array.FindIndex(Nvps, x => x.Nvp == Cfg.Int("cable_nvp", 69)));
        int m = 8, y = Hdr + 6, width = (W - 4 * m) / 3;
        bNvp = Add(new Button(new R(m, y, width, 34), "", CycleNvp, "chip", fontSize: 12));
        bView = Add(new Button(new R(2 * m + width, y, width, 34), "RAW", ToggleView, "chip", fontSize: 12) { Segments = (new[] { "Pairs", "Raw" }, 0) });
        bGo = Add(new Button(new R(3 * m + 2 * width, y, width, 34), "Test cable", Start, "primary", fontSize: 12));
        body = new R(m, y + 64, W - 2 * m, H - y - 64 - 27);
        log = Add(new LogView(body, 11));
        log.Visible = false;
        log.Append("Pi 4 onboard Ethernet only. Test interrupts the link. Disconnect the far end for cleaner distance readings.", T.WARN);
        Labels();
    }

    void Labels() => bNvp.Label = $"{Nvps[nvpIndex].Name} · {Nvps[nvpIndex].Nvp}%";

    void CycleNvp()
    {
        if (job is { Running: true }) return;
        nvpIndex = (nvpIndex + 1) % Nvps.Length;
        Cfg.Set("cable_nvp", Nvps[nvpIndex].Nvp);
        Labels();
    }

    void ToggleView()
    {
        raw = !raw;
        log.Visible = raw;
        bView.Segments = (new[] { "Pairs", "Raw" }, raw ? 1 : 0);
    }

    void Start()
    {
        if (job is { Running: true }) { job.Stop(); return; }
        testNvp = Nvps[nvpIndex].Nvp;
        log.Clear();
        idx = 0;
        job = new CableJob(ifc, testNvp);
    }

    public override void OnExit() { if (job is { Running: true }) job.Stop(); }

    /// <summary>Run against a simulated PHY (screenshots and --selftest).</summary>
    public CableJob StartSimulated(Func<IMdio> phy)
    {
        EnsureBuilt();
        testNvp = Nvps[nvpIndex].Nvp;
        log.Clear(); idx = 0;
        job = new CableJob(ifc, testNvp, phy);
        return job;
    }

    public override bool Update()
    {
        if (job == null) return false;
        var lines = job.Lines.From(idx);
        log.Extend(lines.Select(l => (l.Text, l.Colour)));
        idx += lines.Count;
        bool running = job.Running;
        var label = running ? "Stop" : "Test cable";
        bool changed = lines.Count > 0 || bGo.Label != label;
        bGo.Label = label;
        bGo.Style = running ? "stop" : "primary";
        bNvp.Enabled = !running;
        return changed;
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var v = job?.Verdict;
        var reason = job is { Running: false } ? job.Reason : "";
        if (v != null)
        {
            var col = v.Kind == "pass" ? T.GOOD : v.Kind == "fail" ? T.BAD : T.WARN;
            Ui.Text(v.Headline, 8, Hdr + 38, 13, col, true, maxW: W - 16);
            Ui.Text(v.Detail, 8, Hdr + 53, 10, T.DIM, maxW: W - 16);
        }
        else if (reason != "")
        {
            Ui.Text("Not measured", 8, Hdr + 38, 13, T.WARN, true, maxW: W - 16);
            Ui.Text(reason, 8, Hdr + 53, 10, T.DIM, maxW: W - 16);
        }
        else
        {
            var summary = ifc + " · " + (job?.Summary ?? "Pi 4 onboard · test interrupts link");
            Ui.Text(summary, 8, Hdr + 45, 11, job != null && job.RestoreError != "" ? T.WARN : T.DIM, maxW: W - 16);
        }
        var footer = job != null && job.Pairs.Count > 0 ? $"Results at {testNvp}% NVP · estimated reflection distance" : "Experimental · estimated reflection distance";
        var footerCol = T.DIM;
        if (job != null && job.LinkNote != "")
        {
            footer = job.LinkNote;
            footerCol = job.LinkOk is bool ok ? (ok ? T.GOOD : T.WARN) : T.DIM;
        }
        if (job != null && job.RestoreError != "") { footer = "Link recovery needs attention: " + job.RestoreError; footerCol = T.WARN; }
        Ui.Text(footer, 8, H - 18, 10, footerCol, maxW: W - 16);
        if (raw) return;
        var pairs = job?.Pairs ?? new();
        int gap = 8, w = (body.W - gap) / 2, h = (body.H - gap) / 2;
        for (int i = 0; i < 4; i++)
        {
            var letter = "ABCD"[i].ToString();
            var p = pairs.FirstOrDefault(x => x.Pair == letter);
            var status = p?.Status ?? (job is { Running: true } ? "Testing" : "Not measured");
            string label = status;
            string? kind = status == "OK" ? "pass" : status is "Open" or "Short" or "Cross-short" ? "fail" : null;
            if (v != null && v.Notes.TryGetValue(letter, out var note)) (label, kind) = note;
            var col = kind switch { "pass" => T.GOOD, "fail" => T.BAD, "warn" => T.WARN, _ => T.DIM };
            var r = new R(body.X + (i % 2) * (w + gap), body.Y + (i / 2) * (h + gap), w, h);
            c.Card(r, 9, T.PANEL);
            c.Rect(col, new R(r.X + 5, r.Y + 9, 3, r.H - 18), 0, 1.5);
            Ui.Text($"Pair {letter}", r.X + 14, r.Y + 6, 11, T.DIM);
            var verdict = T.StatusKind(col);
            if (verdict != null) Icons.Draw(c, verdict == "pass" ? "check" : "cross", r.Right - 24, r.Y + 6, 16, 16, col, 2.6);
            Ui.Text(label, r.X + 14, r.Y + 26, 18, verdict != null ? col : T.FG, true, maxW: r.W - 24);
            string where = p?.Distance is double d
                ? (label == "Reaches end" ? $"≈ {d:0.0} m (cable end)" : $"at ~ {d:0.0} m")
                : label == "Terminated" ? "Distance needs far end unplugged" : "Distance not measured";
            Ui.Text(where, r.X + 14, r.Bottom - 23, 11, T.DIM, maxW: r.W - 24);
        }
    }
}
