using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class SpeedScreen : Screen
{
    static readonly (string Key, string Label)[] Modes = { ("inet", "Internet"), ("lan", "LAN iperf3"), ("srv", "Be server") };
    static readonly Dictionary<string, string> PhaseTxt = new()
    {
        ["init"] = "Connecting…", ["ping"] = "Measuring latency…", ["down"] = "Testing download…", ["up"] = "Testing upload…",
        ["done"] = "Complete", ["error"] = "Failed", ["cancelled"] = "Cancelled",
    };
    string mode = "inet";
    public SpeedTask? Task;
    N.Job? job;
    int idx, seen = -1;
    readonly Dictionary<string, Button> modeBtns = new();
    Button btnOpt = null!, btnGo = null!;
    R tiles, statusR;
    LogView log = null!;
    List<string> engines = new();
    string engine = "cloudflare";
    ResultViews? rv;

    public SpeedScreen(App app) : base(app) { Title = "Speed Test"; }

    protected override void Build()
    {
        int y = Hdr + M;
        double w = (W - M * 4) / 3.0;
        for (int i = 0; i < Modes.Length; i++)
        {
            var k = Modes[i].Key;
            modeBtns[k] = Add(new Button(new R((int)(M + i * (w + M)), y, (int)w, 30), Modes[i].Label, () => SetMode(k), "chip", fontSize: 13));
        }
        y += 30 + M;
        int bw = 92;
        btnOpt = Add(new Button(new R(M, y, W - 3 * M - bw, 36), "", TapOption, "field", fontSize: 14, align: "left"));
        btnGo = Add(new Button(new R(W - M - bw, y, bw, 36), "▶ Start", Toggle, "primary", fontSize: 16));
        y += 36 + M;
        // The C# build always shows the three result tiles (they were portrait-only before).
        tiles = new R(M, y, W - 2 * M, Portrait ? 70 : 62);
        y += tiles.H + M;
        statusR = new R(M, y, W - 2 * M, 18);
        y += 18 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12));
        engines = new List<string> { "cloudflare" };
        if (OoklaTask.OoklaAvailable()) engines.Add("ookla");
        var pref = Cfg.Str("speed_engine", "auto");
        engine = engines.Contains(pref) ? pref : engines[^1];
        SetMode("inet");
        rv = new ResultViews(this, "speed", log, Data, viewRect: Portrait ? null : new R(W - 140, statusR.Y - 3, 136, 24));
        if (!Portrait) statusR = new R(statusR.X, statusR.Y, statusR.W - 144, statusR.H);
    }

    void SetMode(string k)
    {
        if (Busy()) return;
        mode = k;
        foreach (var (key, b) in modeBtns) b.Style = key == k ? "active" : "chip";
        RefreshOption();
        log.Clear();
        var li = N.Link(Iface);
        var det = li.Exists ? N.IfaceDetails(Iface) : null;
        if (det?.Kind == "wifi")
        {
            var lk = WifiTool.Link(Iface);
            log.Append($"Wi-Fi {Iface}: {(lk.Ssid != "" ? lk.Ssid : "not connected")} {lk.Signal} dBm · rate {(lk.TxRate != "" ? lk.TxRate : "?")} — results depend on signal", T.DIM);
        }
        else if (li.Speed is int sp)
        {
            var (_, note, tip) = N.PracticalMax(Iface, sp);
            log.Append($"{Iface} {sp} Mb/s {li.Duplex}" + (note != "" ? $"  (practical max {note})" : ""), T.DIM);
            if (tip != "") log.Append(tip, T.WARN);
        }
        log.Append(k switch
        {
            "inet" => "Built-in engine uses speed.cloudflare.com (4 streams).",
            "lan" => "Run 'iperf3 -s' on a wired PC/server, set its IP above.",
            _ => "Pi listens; run 'iperf3 -c <Pi IP>' from another machine.",
        }, T.DIM);
    }

    void RefreshOption()
    {
        if (mode == "inet") { btnOpt.Label = "Engine: " + (engine == "ookla" ? "Ookla CLI" : "Cloudflare"); btnGo.Label = "▶ Start"; }
        else if (mode == "lan")
        {
            var srv = Cfg.Str("iperf_server");
            btnOpt.Label = srv != "" ? $"Server: {srv}:{Cfg.Int("iperf_port", 5201)}" : "Server: tap to set iperf3 host";
            btnGo.Label = "▶ Start";
        }
        else
        {
            var ip = N.Ipv4Cidr(Iface).Split('/')[0];
            btnOpt.Label = $"Listen on {(ip == "" ? "no IP" : ip)}:{Cfg.Int("iperf_port", 5201)}";
            btnGo.Label = "▶ Listen";
        }
    }

    void TapOption()
    {
        if (Busy()) return;
        if (mode == "inet")
        {
            int i = engines.IndexOf(engine);
            engine = engines[(i + 1) % engines.Count];
            Cfg.Set("speed_engine", engine);
            if (engines.Count == 1) log.Append("Ookla CLI not installed - see README to add it.", T.WARN);
        }
        else if (mode == "lan") Keyboard("iperf3 server", Cfg.Str("iperf_server"), SetServer);
        RefreshOption();
    }

    void SetServer(string v)
    {
        if (v.Count(ch => ch == ':') == 1)
        {
            var parts = v.Split(':');
            if (int.TryParse(parts[1], out var p)) Cfg.Set("iperf_port", p);
            v = parts[0];
        }
        Cfg.Set("iperf_server", v);
        RefreshOption();
    }

    bool Busy() => Task is { Done: false } || job is { Running: true };

    void Toggle()
    {
        if (Busy()) { Task?.Stop(); job?.Stop(); return; }
        log.Clear();
        idx = 0; Task = null; job = null;
        string? iface = N.Link(Iface).Exists ? Iface : null;
        if (mode == "inet") Task = engine == "ookla" ? new OoklaTask(iface) : new CloudflareTask(iface, Cfg.Int("speed_duration", 10));
        else if (mode == "lan")
        {
            var host = Cfg.Str("iperf_server");
            if (host == "") { TapOption(); return; }
            Task = new IperfTask(host, Cfg.Int("iperf_port", 5201), Cfg.Int("iperf_duration", 10), iface);
        }
        else
        {
            RefreshOption();
            job = new N.Job(new[] { "iperf3", "-s", "-p", Cfg.Int("iperf_port", 5201).ToString(), "--forceflush" });
            log.Append(btnOpt.Label, T.HEAD);
        }
        Task?.Start();
    }

    public override void OnExit() { Task?.Stop(); job?.Stop(); }

    public override bool Update()
    {
        bool changed = false;
        Lines? src = Task?.Lines ?? job?.Lines;
        int ver = Task?.Version ?? job?.Version ?? -1;
        if (src != null)
        {
            var fresh = src.From(idx);
            if (fresh.Count > 0)
            {
                idx += fresh.Count;
                foreach (var (t, c0) in fresh)
                {
                    var c = c0;
                    if (job != null && c == null) c = IperfTask.ParseLine(t)?.Kind == "receiver" ? T.GOOD : null;
                    log.Append(t, c);
                }
            }
            if (ver != seen) { seen = ver; changed = true; }
        }
        bool busy = Busy();
        var label = busy ? "■ Stop" : mode == "srv" ? "▶ Listen" : "▶ Start";
        if (label != btnGo.Label) { btnGo.Label = label; btnGo.Style = busy ? "stop" : "primary"; changed = true; }
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    (List<Card>, string) Data()
    {
        var cards = new List<Card>();
        var t = Task;
        string raw = string.Join("\n", log.Src.Select(l => l.Item1));
        if (t != null)
        {
            double? Live(string key, double? v) => t.Phase == key && !t.Done && t.Live != null ? t.Live : v;
            cards.Add(new Card("LATENCY / JITTER", ResultViews.Metric(Live("ping", t.Ping), "ms"), $"Jitter: {ResultViews.Metric(t.Jitter, "ms")}", T.HEAD));
            cards.Add(new Card("DOWNLOAD", ResultViews.Metric(Live("down", t.Down), "Mbps"), t.Server != "" ? t.Server : "Server not reported", T.GOOD));
            cards.Add(new Card("UPLOAD", ResultViews.Metric(Live("up", t.Up), "Mbps"), t.Error ?? t.Phase, t.Error != null ? T.BAD : T.ACCENT));
            var status = t.Error != null ? "Failed" : t.Done ? "Complete" : char.ToUpperInvariant(t.Phase[0]) + t.Phase[1..];
            if (t.PublicIpAddr != "" || t.Isp != "")
                cards.Add(new Card("PUBLIC IP / ISP", t.PublicIpAddr != "" ? t.PublicIpAddr : "Not reported", t.Isp != "" ? t.Isp : "Provider not reported", T.HEAD));
            cards.Add(new Card("TEST STATUS", status, t.Error ?? (t.Server != "" ? t.Server : "Waiting for measurements"), t.Error != null ? T.BAD : T.HEAD));
            List<string> rl; lock (t.RawLines) rl = t.RawLines.ToList();
            raw = "Engine measurements / command output\n" + string.Join("\n", rl) + "\n" + raw;
            raw += "\n" + ResultViews.Dump("Current engine state", new { phase = t.Phase, server = t.Server, public_ip = t.PublicIpAddr, isp = t.Isp, place = t.Place, ping = t.Ping, jitter = t.Jitter, down = t.Down, up = t.Up, live = t.Live, progress = t.Progress, error = t.Error });
        }
        var src = log.Src.Select(l => (l.Item1, l.Item2)).ToList();
        cards.AddRange(ResultViews.Alerts(src));
        if (cards.Count == 0) cards = ResultViews.Details(src);
        return (cards, raw);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var t = Task;
        var r = tiles;
        double w = (r.W - 2 * M) / 3.0;
        var cells = new[] { ("Ping", "ms", "ping"), ("Download", "Mbps", "down"), ("Upload", "Mbps", "up") };
        for (int i = 0; i < 3; i++)
        {
            var (lab, unit, key) = cells[i];
            var cr = new R((int)(r.X + i * (w + M)), r.Y, (int)w, r.H);
            bool active = t != null && t.Phase == key && !t.Done;
            c.Card(cr, 9, active ? T.PANEL2 : T.PANEL, active ? T.CAT : T.EDGE);
            Ui.Text(lab, cr.X + 9, cr.Y + 5, 10, T.FAINT, true);
            double? val = t == null ? null : key == "ping" ? t.Ping : key == "down" ? t.Down : t.Up;
            double? v; Rgb col;
            if (active && t!.Live != null) { v = t.Live; col = T.ACCENT; }
            else if (val != null) { v = val; col = T.FG; }
            else { v = null; col = T.FAINT; }
            var vs = v is null ? "–" : key == "ping" && v < 10 ? v.Value.ToString("0.00") : v < 1000 ? v.Value.ToString("0.0") : v.Value.ToString("0");
            var vr = c.Blit(T.FontPx(Portrait ? 28 : 26, "bold"), vs, col, cr.X + 9, cr.CenterY + 7, Anchor.MidLeft);
            Ui.Text(unit, vr.Right + 4, cr.CenterY + 11, 10, T.DIM, anchor: Anchor.MidLeft);
            if (key == "ping" && t?.Jitter != null) Ui.Text($"±{t.Jitter:0.0}", cr.Right - 7, cr.Y + 6, 10, T.DIM, anchor: Anchor.TopRight);
            if (active && key != "ping") c.Rect(T.CAT, new R(cr.X + 9, cr.Bottom - 6, (int)((cr.W - 18) * t!.Progress), 3), 0, 1.5);
        }
        var sr = statusR;
        if (t != null)
        {
            var msg = PhaseTxt.GetValueOrDefault(t.Phase, t.Phase);
            if (t.Error != null) msg = "Failed: " + t.Error;
            var col = t.Error != null ? T.BAD : t.Done ? T.GOOD : T.FG;
            int maxw = sr.W;
            if (!t.Done && t.Phase is "down" or "up" or "ping")
            {
                var bar = new R(sr.Right - 110, sr.Y + 5, 110, 8);
                c.Rect(T.PANEL, bar, 0, 4);
                c.Rect(T.ACCENT, new R(bar.X, bar.Y, (int)(bar.W * t.Progress), bar.H), 0, 4);
                maxw = sr.W - 118;
            }
            Ui.Text(msg + (t.Server != "" ? "  · " + t.Server : ""), sr.X, sr.Y + 1, 12, col, maxW: maxw);
        }
        else if (job != null)
            Ui.Text(job.Running ? "iperf3 server running…" : "Server stopped", sr.X, sr.Y + 1, 12, job.Running ? T.GOOD : T.DIM);
    }
}
