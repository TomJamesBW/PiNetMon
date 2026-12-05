using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class PortInfoScreen : Screen
{
    static readonly int[] Durations = { 65, 35, 125, 300 };
    public PortScan? Scan;
    int seen = -1, durI, tick;
    double lastBuild;
    Button btnGo = null!, btnDur = null!, btnBlink = null!;
    R statusR;
    LogView log = null!;
    ResultViews? rv;

    public PortInfoScreen(App app) : base(app) { Title = "Port Info"; }

    protected override void Build()
    {
        int y = Hdr + M, bw = 92;
        int pref = Cfg.Int("port_listen_seconds", 65);
        durI = Math.Max(0, Array.IndexOf(Durations, pref));
        btnGo = Add(new Button(new R(W - M - bw, y, bw, 34), "↻ Rescan", Rescan, "primary", fontSize: 15) { Icon = "refresh" });
        btnGo.Label = "Rescan";
        btnDur = Add(new Button(new R(W - 2 * M - bw - 74, y, 74, 34), "", CycleDur, "chip", fontSize: 13));
        btnBlink = Add(new Button(new R(M, y, 68, 34), "Blink", OpenBlink, "chip", fontSize: 14));
        y += 34 + M;
        statusR = new R(M, y, W - 2 * M, 32);
        y += 32 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 17));
        btnDur.Label = $"{Durations[durI]}s";
        rv = new ResultViews(this, "portinfo", log, Data);
    }

    void CycleDur()
    {
        durI = (durI + 1) % Durations.Length;
        btnDur.Label = $"{Durations[durI]}s";
        Cfg.Set("port_listen_seconds", Durations[durI]);
    }

    public override void OnEnter() { if (Scan == null) Rescan(); }

    void OpenBlink() => App.Push(new BlinkScreen(App, Scan?.Iface ?? Iface));

    public override void OnExit() => Scan?.Stop();

    void Rescan()
    {
        Scan?.Stop();
        Scan = new PortScan(Iface, Durations[durI]);
        Scan.Start();
        seen = -1;
        log.SetLines(Array.Empty<(string, Rgb?)>(), false);
    }

    public override bool Update()
    {
        btnBlink.Enabled = !N.IsWireless(Scan?.Iface ?? Iface);
        bool changed = false;
        if (Scan != null)
        {
            double now = App.Now();
            if (Scan.Version != seen && now - lastBuild > 0.4)
            {
                seen = Scan.Version;
                lastBuild = now;
                log.SetLines(Scan.Lines());
                changed = true;
            }
            if (Scan.Running && (int)(now * 2) != tick) { tick = (int)(now * 2); changed = true; }
        }
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    (List<Card>, string) Data()
    {
        var cards = new List<Card>();
        var raw = string.Join("\n", log.Src.Select(l => l.Item1));
        var sc = Scan;
        if (sc != null)
        {
            var sm = sc.Summarize();
            cards.Add(new Card("CONNECTED PATH", $"Pi ({sc.Iface}) → {sm.Name ?? "Switch unknown"}", $"Port {sm.Port ?? "not advertised"}", T.HEAD,
                Nodes: new[] { $"Pi · {sc.Iface}", sm.Name ?? "Switch unknown" }));
            cards.Add(new Card("DATA VLAN", sm.Vlan?.ToString() ?? "Not advertised", sm.VlanName ?? "", T.ACCENT));
            cards.Add(new Card("TAGGED VLANs OBSERVED", sm.Tagged.Count > 0 ? string.Join(", ", sm.Tagged) : "Not observed", "Passive 802.1Q tags; no observed tags is inconclusive", sm.Tagged.Count > 0 ? T.HEAD : T.WARN));
            cards.Add(new Card("VOICE VLAN", sm.VoiceVlan?.ToString() ?? "Not advertised", "From switch advertisements", T.WARN));
            cards.Add(new Card("POWER / PoE", sm.Poe ?? "Not advertised", "Reported allocation; not a power measurement", T.GOOD));
            lock (sc.Sections)
                foreach (var (name, values) in sc.Sections.ToList())
                    foreach (var (label, value) in values) cards.Add(new Card($"{name} · {label}", value, Colour: T.HEAD));
            raw = "Decoded discovery fields and adapter details (not original packet bytes)\n" + raw;
        }
        var src = log.Src.Select(l => (l.Item1, l.Item2)).ToList();
        cards.AddRange(ResultViews.Alerts(src));
        if (cards.Count == 0) cards = ResultViews.Details(src);
        return (cards, raw);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var sc = Scan;
        var sr = statusR;
        if (sc == null) return;
        var sn = sc.Sniffer;
        string l1; Rgb col;
        if (sc.Running)
        {
            l1 = $"Listening {(int)sn.Elapsed}/{sc.Duration}s";
            col = T.ACCENT;
            double frac = Math.Min(1.0, sn.Elapsed / sc.Duration);
            c.Rect(T.PANEL, new R(sr.X, sr.Bottom - 2, sr.W, 3), 0, 1.5);
            c.Rect(T.ACCENT, new R(sr.X, sr.Bottom - 2, (int)(sr.W * frac), 3), 0, 1.5);
        }
        else { l1 = "Scan complete"; col = T.GOOD; }
        Ui.Text(l1, sr.X + 2, sr.Y + 1, 13, col, true, maxW: sr.W);
        var lldpd = sc.Lldpd ?? new();
        (string, bool)[] flags;
        lock (sn.Gate) flags = new[] { ("LLDP", sn.Lldp.Count > 0 || lldpd.Any(n => n.Via == "LLDP")), ("CDP", sn.Cdp.Count > 0 || lldpd.Any(n => n.Via.Contains("CDP"))), ("STP", sn.Stp.Count > 0) };
        int x = sr.X + 2;
        foreach (var (name, ok) in flags)
        {
            if (ok) Icons.Draw(c, "check", x, sr.Y + 17, 12, 12, T.GOOD, 2.8);
            else c.Circle(T.DIM, x + 6, sr.Y + 23, 1.5);
            var r = Ui.Text(name, x + 14, sr.Y + 16, 11, ok ? T.GOOD : T.DIM, true);
            x = r.Right + 10;
        }
    }
}

public sealed class BlinkScreen : Screen
{
    readonly string ifc;
    N.ThreadJob? job;
    int idx;
    Button bGo = null!;
    LogView log = null!;

    public BlinkScreen(App app, string iface) : base(app) { ifc = iface; Title = "Blink Port"; }

    protected override void Build()
    {
        int y = Hdr + M;
        bGo = Add(new Button(new R(M, y, W - 2 * M, 36), $"▶ Blink {ifc} · 10s", Toggle, "primary", fontSize: 15));
        y += 40;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12));
        log.Append("Find the switch port by pulsing its activity LED with timed traffic bursts.", T.HEAD);
        log.Append("Requires a wired link, an IPv4 address and a gateway on this interface. The switch must display traffic activity on its port LED.", T.DIM);
        log.Append("Other traffic may hide the pattern. No switch management credentials are configured, so the switch's locate LED cannot be controlled directly.", T.DIM);
    }

    void Toggle()
    {
        if (job is { Running: true }) job.Stop();
        else { log.Clear(); idx = 0; var i = ifc; job = new N.ThreadJob(j => Blink.Run(j, i)); }
    }

    public override bool Update()
    {
        if (job == null) return false;
        var fresh = job.Lines.From(idx);
        idx += fresh.Count;
        foreach (var (line, colour) in fresh) log.Append(line, colour);
        var label = job.Running ? "■ Stop blinking" : $"▶ Blink {ifc} · 10s";
        bool changed = fresh.Count > 0 || bGo.Label != label;
        bGo.Label = label;
        bGo.Style = job.Running ? "stop" : "primary";
        return changed;
    }

    public override void OnExit() { if (job is { Running: true }) job.Stop(); }
}
