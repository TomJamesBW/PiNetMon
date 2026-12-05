using System.Net;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class NetScanScreen : Screen
{
    static readonly string[] Sorts = { "IP", "Name", "Vendor", "Newest" };
    static readonly Dictionary<string, string> Phases = new() { ["starting"] = "Starting…", ["sweep"] = "Finding hosts", ["names"] = "Looking up names", ["ports"] = "Probing common ports", ["done"] = "Done", ["cancelled"] = "Stopped" };
    public NetScan? Scan;
    int sortI, seen = -1;
    bool quick = true;
    string target = "auto";
    Button bTarget = null!, bGo = null!, bSort = null!, bPorts = null!;
    R sumR;
    ListView<Host> list = null!;
    ResultViews? rv;

    public NetScanScreen(App app) : base(app) { Title = "Network Scan"; }

    protected override void Build()
    {
        int y = Hdr + M, bw = 92;
        target = Cfg.Str("netscan_target", "auto");
        bTarget = Add(new Button(new R(M, y, W - 3 * M - bw, 38), "", EditTarget, "field", fontSize: 15, align: "left"));
        bGo = Add(new Button(new R(W - M - bw, y, bw, 38), "▶ Scan", Toggle, "primary", fontSize: 16));
        y += 38 + M;
        var specs = new (string, Action)[] { ("My subnet", UseAuto), ("Sort: IP", CycleSort), ("Ports on", TogglePorts) };
        double cw = (W - M * (specs.Length + 1)) / (double)specs.Length;
        var chips = specs.Select((s, i) => Add(new Button(new R((int)(M + i * (cw + M)), y, (int)cw, 30), s.Item1, s.Item2, "chip", fontSize: 13))).ToList();
        bSort = chips[1]; bPorts = chips[2];
        y += 30 + M;
        sumR = new R(M, y, W - 2 * M, 30);
        y += 30 + M;
        list = Add(new ListView<Host>(new R(M, y, W - 2 * M, H - y - M), 68, RenderRow, OpenHost, "Tap ▶ Scan to discover hosts"));
        TargetLabel();
        rv = new ResultViews(this, "netscan", list, Data);
    }

    void TargetLabel()
    {
        if (target == "auto")
        {
            var a = Diagnostics.ParseCidr(N.Ipv4Cidr(Iface));
            bTarget.Label = $"Auto: {(a != null ? a.Net : "no IP")} ({Iface})";
        }
        else bTarget.Label = target;
    }

    void EditTarget() => Keyboard("Subnet (10.0.0.0/24) or range (10.0.0.10-50)", target == "auto" ? "" : target, SetTarget);

    void SetTarget(string v)
    {
        try { NetScan.TargetNetwork(Iface, v); }
        catch (Exception e) { list.Empty = $"Invalid target: {e.Message}"; return; }
        target = v;
        Cfg.Set("netscan_target", v);
        TargetLabel();
    }

    void UseAuto() { target = "auto"; Cfg.Set("netscan_target", "auto"); TargetLabel(); }
    void CycleSort() { sortI = (sortI + 1) % Sorts.Length; bSort.Label = "Sort: " + Sorts[sortI]; seen = -1; }
    void TogglePorts() { quick = !quick; bPorts.Label = quick ? "Ports on" : "Ports off"; }

    bool Running() => Scan is { Finished: false };

    void Toggle()
    {
        if (Running()) { Scan!.Stop(); return; }
        TargetLabel();
        Scan = new NetScan(Iface, target, quick);
        Scan.Start();
        seen = -1;
    }

    public override void OnExit() => Scan?.Stop();
    public override void OnResume() => TargetLabel();

    void OpenHost(Host h) => App.Push(new HostDetailScreen(App, h));

    static uint IpKey(string ip) => IPAddress.TryParse(ip, out var a) && a.AddressFamily == System.Net.Sockets.AddressFamily.InterNetwork ? Diagnostics.ToU(a) : 0;

    public List<Host> SortedHosts()
    {
        var hs = Scan?.HostsCopy() ?? new();
        return Sorts[sortI] switch
        {
            "IP" => hs.OrderBy(h => IpKey(h.Ip)).ToList(),
            "Name" => hs.OrderBy(h => h.Name == "").ThenBy(h => (h.Name != "" ? h.Name : h.Ip).ToLowerInvariant()).ToList(),
            "Vendor" => hs.OrderBy(h => h.Vendor == "").ThenBy(h => h.Vendor.ToLowerInvariant()).ThenBy(h => IpKey(h.Ip)).ToList(),
            _ => hs.OrderByDescending(h => h.First).ToList(),
        };
    }

    public override bool Update()
    {
        var sc = Scan;
        bool changed = false, run = Running();
        var (label, style) = run ? ("■ Stop", "stop") : ("▶ Scan", "primary");
        if (label != bGo.Label) { bGo.Label = label; bGo.Style = style; changed = true; }
        if (sc != null && (sc.Version != seen || run))
        {
            if (sc.Version != seen)
            {
                seen = sc.Version;
                foreach (var h in sc.HostsCopy())   // provisional names/hints while running
                {
                    h.Name = h.Names.GetValueOrDefault("dns") ?? h.Names.GetValueOrDefault("netbios") ?? h.Names.GetValueOrDefault("mdns") ?? "";
                    if (run) h.Hints = NetScan.HintsFor(h);
                }
                list.SetItems(SortedHosts());
                if (sc.Error != null) list.Empty = sc.Error;
                else if (list.Items.Count == 0) list.Empty = run ? "Searching…" : "No hosts answered";
            }
            changed = true;
        }
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    (List<Card>, string) Data()
    {
        var sc = Scan;
        var raw = ResultViews.Dump("Decoded discovery data (ARP / ping / name and service probes)",
            sc != null ? new { phase = sc.Phase, error = sc.Error, method = sc.Method, note = sc.Note, hosts = SortedHosts().Select(h => h.Plain()) } : new object());
        return (new List<Card>(), raw);
    }

    void RenderRow(R r, Host h, bool pressed)
    {
        var c = Ui.C;
        c.Card(r, 8, pressed ? T.PANEL2 : T.PANEL);
        var hints = h.Hints;
        var badge = h.IsGateway ? "GW" : h.IsSelf ? "PI" : hints.Contains("printer") ? "PRN" : hints.Contains("camera/RTSP") ? "CAM" : hints.Contains("Windows/RDP") ? "PC" : "HOST";
        var col = h.IsGateway ? T.ACCENT : h.IsSelf ? T.GOOD : T.HEAD;
        var icon = new R(r.X + 6, r.Y + 9, 44, 44);
        c.Rect(T.Tint(col, 0.14), icon, 0, 9);
        c.Rect(col, icon, 2, 9);
        Ui.Text(badge, icon.CenterX, icon.CenterY, 11, col, true, anchor: Anchor.Center);
        int x = icon.Right + 8, width = r.Right - icon.Right - 14;
        Ui.Text(h.Ip, x, r.Y + 4, 15, T.FG, true, maxW: width);
        Ui.Text(h.Name != "" ? h.Name : "Name unknown", x, r.Y + 23, 12, T.HEAD, maxW: width);
        Ui.Text(h.Vendor != "" ? h.Vendor : h.Mac != "" ? h.Mac : "Vendor unknown", x, r.Y + 40, 11, T.DIM, maxW: width);
        var tags = hints.Count > 0 ? string.Join(" · ", hints.Take(3)) : h.Ports.Count > 0 ? "Ports: " + string.Join(", ", h.Ports) : "Tap for device details";
        Ui.Text(tags, x, r.Y + 53, 10, col, maxW: width);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var r = sumR;
        var sc = Scan;
        c.Card(r, 8, T.PANEL);
        if (sc == null)
        {
            Ui.Text("ARP sweep on the local subnet; ping sweep for routed ranges.", r.X + 8, r.CenterY, 12, T.DIM, anchor: Anchor.MidLeft, maxW: r.W - 16);
            return;
        }
        double el = !sc.Finished ? sc.Running : sc.Elapsed;
        string msg; Rgb col;
        if (sc.Error != null) { msg = "Scan failed"; col = T.BAD; }
        else if (sc.Note != "" && sc.Phase == "sweep") { msg = sc.Note; col = T.WARN; }
        else
        {
            msg = Phases.GetValueOrDefault(sc.Phase, sc.Phase);
            if (sc.Method != "") msg += $" · {sc.Method}";
            if (sc.NetLabel != "") msg += $" · {sc.NetLabel}";
            col = sc.Finished ? T.GOOD : T.ACCENT;
        }
        Ui.Text(msg, r.X + 8, r.Y + 3, 12, col, true, maxW: r.W - 100);
        Ui.Text($"{sc.HostsCopy().Count} hosts · {el:0}s", r.Right - 8, r.Y + 3, 12, T.FG, true, anchor: Anchor.TopRight);
        double frac = sc.Phase switch { "sweep" => 0.6 * (sc.Sent / Math.Max(1.0, sc.Total)), "names" => 0.75, "ports" => 0.9, _ => sc.Finished ? 1.0 : 0.02 };
        var bar = new R(r.X + 8, r.Bottom - 8, r.W - 16, 4);
        c.Rect(T.PANEL2, bar, 0, 2);
        c.Rect(sc.Finished ? T.GOOD : T.ACCENT, new R(bar.X, bar.Y, (int)(bar.W * Math.Min(1.0, frac)), bar.H), 0, 2);
    }
}

public sealed class HostDetailScreen : Screen
{
    readonly Host h;
    LogView log = null!;

    public HostDetailScreen(App app, Host host) : base(app) { h = host; Title = host.Name != "" ? host.Name : host.Ip; }

    protected override void Build()
    {
        int y = Hdr + M;
        var specs = new List<(string, Action, string)> { ("Port scan", PortScan, "primary"), ("Ping", Ping, "chip"), ("Trace", Trace, "chip") };
        if (h.Mac != "" && !h.IsSelf) specs.Add(("Wake", Wake, "chip"));
        double bw = (W - M * (specs.Count + 1)) / (double)specs.Count;
        for (int i = 0; i < specs.Count; i++) Add(new Button(new R((int)(M + i * (bw + M)), y, (int)bw, 34), specs[i].Item1, specs[i].Item2, specs[i].Item3, fontSize: 14));
        y += 34 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 14));
        Fill();
    }

    void Fill()
    {
        var L = new List<(string, Rgb?)>();
        void Kv(string k, string v, Rgb? c = null) => L.Add(($"{k,-13} {v}", c));
        Kv("IP address", h.Ip + (h.IsGateway ? "  (gateway)" : "") + (h.IsSelf ? "  (this Pi)" : ""), T.FG);
        foreach (var (src, label) in new[] { ("dns", "DNS name"), ("netbios", "NetBIOS"), ("mdns", "mDNS") })
            if (h.Names.TryGetValue(src, out var nm) && nm != "") Kv(label, nm);
        if (h.Workgroup != "") Kv("Workgroup", h.Workgroup);
        if (h.NbUser != "") Kv("Logged-on", h.NbUser);
        if (h.Mac != "")
        {
            Kv("MAC", h.Mac);
            var note = (Convert.ToInt32(h.Mac[..2], 16) & 2) != 0 ? "locally administered (randomised / virtual)" : "";
            Kv("Vendor", h.Vendor != "" ? h.Vendor : note != "" ? note : "unknown");
        }
        if (h.Rtt is double rtt) Kv("Response", $"{rtt:0.0} ms");
        if (h.Hints.Count > 0) Kv("Looks like", string.Join(", ", h.Hints), T.ACCENT);
        L.Add(("", null));
        L.Add(("── Open ports (quick check) ──", T.HEAD));
        if (h.Ports.Count > 0) foreach (var p in h.Ports) L.Add(($"{p,5}/tcp  {TcpPortScan.Service(p)}", T.GOOD));
        else L.Add(("none of: " + string.Join(" ", NetScan.QuickPorts), T.DIM));
        L.Add(("Tap Port scan for a full scan of this host.", T.DIM));
        log.SetLines(L, false);
    }

    void PortScan() => App.Push(new PortScanScreen(App, h.Ip));
    void Wake() => App.Push(new WolScreen(App, h.Mac, h.Ip, h.Name));

    void Ping()
    {
        var s = new PingScreen(App);
        App.Push(s);
        s.Preset(h.Ip);
        s.Go();
    }

    void Trace()
    {
        var s = new TraceScreen(App);
        App.Push(s);
        s.Preset(h.Ip);
        s.Go();
    }
}

public sealed class PortScanScreen : ToolScreen
{
    static readonly double[] Timeouts = { 0.8, 0.4, 1.5, 3.0 };
    protected override string? CfgKey => "portscan_target";
    readonly string? initial;
    public TcpPortScan? Scan;
    int setI, toI, seen = -1;
    bool banners = true;
    string custom = "";
    Button bSet = null!, bTo = null!, bBan = null!;
    R sumR;

    public PortScanScreen(App app, string? target = null) : base(app) { Title = "Port Scan"; initial = target; GoLabel = "▶ Scan"; }

    protected override void Build()
    {
        custom = Cfg.Str("portscan_custom");
        int y = MakeTargetRow(Hdr + M);
        if (initial != null) SetTarget(initial);
        var (chips, y2) = MakeChips(y, new (string, Action)[] { ("Ports: Common", CycleSet), ("Timeout 0.8s", CycleTimeout), ("Banners on", ToggleBanners), ("GW", () => SetTarget("gateway")) });
        bSet = chips[0]; bTo = chips[1]; bBan = chips[2];
        y = y2;
        sumR = new R(M, y, W - 2 * M, 30);
        y += 30 + M;
        Log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 16));
        Log.Append("Scans TCP ports with a full connect. Only scan hosts you manage.", T.DIM);
        RV = new ResultViews(this, "portscan", Log, Data);
    }

    void CycleSet()
    {
        setI = (setI + 1) % TcpPortScan.PortSets.Length;
        if (TcpPortScan.PortSets[setI].Custom) Keyboard("Ports, e.g. 22,80,443,8000-8100", custom, SetCustom);
        SetLabel();
    }

    void SetCustom(string v)
    {
        try { TcpPortScan.ParsePorts(v); }
        catch (Exception) { Log.Append($"Invalid port list: {v}", T.BAD); return; }
        custom = v;
        Cfg.Set("portscan_custom", v);
        SetLabel();
    }

    void SetLabel()
    {
        var ps = TcpPortScan.PortSets[setI];
        bSet.Label = "Ports: " + (ps.Custom && custom != "" ? custom : ps.Name);
    }

    void CycleTimeout() { toI = (toI + 1) % Timeouts.Length; bTo.Label = $"Timeout {Timeouts[toI]}s"; }
    void ToggleBanners() { banners = !banners; bBan.Label = banners ? "Banners on" : "Banners off"; }

    List<int> Ports()
    {
        var ps = TcpPortScan.PortSets[setI];
        if (ps.Custom) return TcpPortScan.ParsePorts(custom != "" ? custom : "1-1024");
        if (ps.Range is (int a, int b)) return Enumerable.Range(a, b - a + 1).ToList();
        return TcpPortScan.Common;
    }

    List<int> PortsSafe() { try { return Ports(); } catch { return new(); } }

    bool Running() => Scan is { Finished: false };

    protected override void Toggle()
    {
        if (Running()) { Scan!.Stop(); return; }
        Start();
    }

    protected override void Start()
    {
        List<int> ports;
        try { ports = Ports(); }
        catch (Exception e) { Log.Append(e.Message, T.BAD); return; }
        var host = N.ResolveAlias(Target, Iface);
        Scan = new TcpPortScan(host, ports, Timeouts[toI], banners: banners);
        Scan.Start();
        seen = -1;
    }

    public override void OnExit() => Scan?.Stop();

    public override bool Update()
    {
        var sc = Scan;
        bool changed = false, run = Running();
        var (label, style) = run ? ("■ Stop", "stop") : (GoLabel, "primary");
        if (label != BtnGo.Label) { BtnGo.Label = label; BtnGo.Style = style; changed = true; }
        if (sc != null && (sc.Version != seen || run))
        {
            if (sc.Version != seen) { seen = sc.Version; Log.SetLines(Lines(sc)); }
            changed = true;
        }
        if (RV != null) changed = RV.Tick() || changed;
        return changed;
    }

    static List<(string, Rgb?)> Lines(TcpPortScan sc)
    {
        var L = new List<(string, Rgb?)> { ($"{sc.Host}" + (sc.Ip != null && sc.Ip != sc.Host ? $" ({sc.Ip})" : "") + $"  ·  {sc.Ports.Count} ports", T.HEAD) };
        if (sc.Error != null) { L.Add((sc.Error, T.BAD)); return L; }
        var open = sc.OpenCopy();
        foreach (var (p, o) in open.OrderBy(k => k.Key))
        {
            L.Add(($"{p,5}/tcp  open   {o.Service}", T.GOOD));
            if (o.Banner != "") L.Add(("                 " + o.Banner, T.FG));
            foreach (var t in o.Tls.ToList()) L.Add(("                 " + t, t.Contains("EXPIRED") ? T.BAD : T.DIM));
        }
        if (sc.Finished)
        {
            L.Add(("", null));
            if (open.Count == 0) L.Add(("No open ports found.", T.WARN));
            L.Add(($"{sc.Closed} closed (refused) · {sc.Filtered} filtered (no reply)", T.DIM));
            if (sc.Filtered > sc.Ports.Count * 0.9) L.Add(("Mostly filtered: a firewall is silently dropping, or the host is offline.", T.WARN));
            L.Add(($"Finished in {sc.Elapsed:0.0}s" + (sc.Phase == "cancelled" ? " (stopped early)" : ""), T.DIM));
        }
        return L;
    }

    (List<Card>, string) Data()
    {
        var cards = new List<Card>();
        string? raw = null;
        var sc = Scan;
        if (sc != null)
        {
            var open = sc.OpenCopy();
            cards.Add(new Card("TCP SCAN", $"{open.Count} open · {sc.Closed} closed · {sc.Filtered} filtered", sc.Error ?? $"{sc.Host} · {sc.Phase}", sc.Error != null ? T.BAD : T.HEAD, sc.DoneCount / (double)Math.Max(1, sc.Ports.Count)));
            foreach (var (port, info) in open.OrderBy(k => k.Key))
            {
                var tls = info.Tls.ToList();
                bool expired = tls.Any(l => l.Contains("EXPIRED"));
                cards.Add(new Card($"OPEN · TCP {port}", info.Service != "" ? info.Service : "Unknown service", info.Banner != "" ? info.Banner : "No banner reported", T.GOOD));
                if (tls.Count > 0)
                {
                    cards.Add(new Card($"TLS · TCP {port}", expired ? "Expired certificate" : tls[0], "Certificate details below; identity not verified", expired ? T.BAD : T.HEAD));
                    cards.AddRange(tls.Skip(1).Select(l => new Card($"Certificate · TCP {port}", l, Colour: l.Contains("EXPIRED") ? T.BAD : T.HEAD)));
                }
            }
            raw = ResultViews.Dump("Decoded TCP connect scan / banners / certificate fields", new
            {
                host = sc.Host, ip = sc.Ip, phase = sc.Phase, error = sc.Error, total = sc.Ports.Count, done = sc.DoneCount, closed = sc.Closed, filtered = sc.Filtered,
                open = open.ToDictionary(k => k.Key.ToString(), k => new { service = k.Value.Service, banner = k.Value.Banner, tls = k.Value.Tls }),
            });
        }
        return DefaultData(cards, raw);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var r = sumR;
        var sc = Scan;
        c.Card(r, 8, T.PANEL);
        if (sc == null) { Ui.Text($"{PortsSafe().Count} ports selected", r.X + 8, r.CenterY, 13, T.DIM, anchor: Anchor.MidLeft); return; }
        int n = sc.Ports.Count;
        double frac = n > 0 ? sc.DoneCount / (double)n : 1;
        double el = !sc.Finished ? sc.Clock.Elapsed.TotalSeconds : sc.Elapsed;
        string msg; Rgb col;
        if (sc.Error != null) { msg = "Failed"; col = T.BAD; }
        else if (sc.Phase == "banners") { msg = "Reading banners / certificates…"; col = T.ACCENT; }
        else if (!sc.Finished)
        {
            double eta = frac > 0.02 ? el / frac - el : 0;
            msg = $"{sc.DoneCount}/{n}  ·  {el:0}s" + (eta > 2 ? $"  ·  ~{eta:0}s left" : "");
            col = T.ACCENT;
        }
        else { msg = "Done"; col = T.GOOD; }
        Ui.Text(msg, r.X + 8, r.Y + 3, 12, col, true, maxW: r.W - 110);
        int openN = sc.OpenCopy().Count;
        Ui.Text($"{openN} open", r.Right - 8, r.Y + 3, 13, openN > 0 ? T.GOOD : T.DIM, true, anchor: Anchor.TopRight);
        var bar = new R(r.X + 8, r.Bottom - 8, r.W - 16, 4);
        c.Rect(T.PANEL2, bar, 0, 2);
        c.Rect(!sc.Finished ? T.ACCENT : T.GOOD, new R(bar.X, bar.Y, (int)(bar.W * frac), bar.H), 0, 2);
    }
}
