using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class DhcpScreen : Screen
{
    List<string> ifaces = new();
    string ifc = "", server = "";
    bool realMac, dora;
    public DhcpTest? Test;
    int idx, tick;
    Button bIface = null!, bServer = null!, bMac = null!, bMode = null!, bGo = null!;
    LogView log = null!;
    ResultViews? rv;

    public DhcpScreen(App app) : base(app) { Title = "DHCP Test"; }

    protected override void Build()
    {
        int y = Hdr + M;
        ifaces = N.ListIfaces().Where(d => d.Kind is "ethernet" or "wifi").Select(d => d.Name).ToList();
        ifc = ifaces.Contains(App.Iface) ? App.Iface : ifaces.FirstOrDefault() ?? App.Iface;
        server = Cfg.Str("dhcp_server");
        int iw = 110;
        bIface = Add(new Button(new R(M, y, iw, 34), "", CycleIface, "chip", fontSize: 14));
        bServer = Add(new Button(new R(2 * M + iw, y, W - 3 * M - iw, 34), "", EditServer, "field", fontSize: 14, align: "left"));
        y += 34 + M;
        int bw = 92, cw = (W - 4 * M - bw) / 2;
        bMac = Add(new Button(new R(M, y, cw, 34), "", ToggleMac, "chip", fontSize: 13));
        bMode = Add(new Button(new R(2 * M + cw, y, cw, 34), "", ToggleMode, "chip", fontSize: 13));
        bGo = Add(new Button(new R(W - M - bw, y, bw, 34), "▶ Test", Toggle, "primary", fontSize: 16));
        y += 34 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 18));
        log.Append("Blank server = broadcast and list every DHCP server that answers (spots rogue servers). With a server IP, PiNetMon acts as a relay agent and tests just that server.", T.DIM);
        Refresh();
        rv = new ResultViews(this, "dhcp", log, Data);
    }

    void Refresh()
    {
        bIface.Label = $"{ifc} ▸";
        bServer.Label = server != "" ? $"Server: {server}" : "Server: broadcast (all)";
        bMac.Label = realMac ? "MAC: this Pi" : "MAC: random";
        bMode.Label = dora ? "Full DORA" : "Discover only";
    }

    void CycleIface()
    {
        if (ifaces.Count == 0 || Busy()) return;
        ifc = ifaces.Contains(ifc) ? ifaces[(ifaces.IndexOf(ifc) + 1) % ifaces.Count] : ifaces[0];
        Refresh();
    }

    void EditServer() => Keyboard("DHCP server IP (blank = broadcast)", server, v =>
    {
        v = v.Trim();
        if (v != "" && !N.IsIp(v)) { log.Append($"✗ '{v}' is not an IP address", T.BAD); return; }
        server = v;
        Cfg.Set("dhcp_server", v);
        Refresh();
    }, allowEmpty: true);

    void ToggleMac()
    {
        realMac = !realMac;
        Refresh();
        if (realMac) log.Append("Using the Pi's MAC tests its reservation, but a full DORA then RELEASE may drop the Pi's own lease.", T.WARN);
    }

    void ToggleMode()
    {
        dora = !dora;
        Refresh();
        if (dora) log.Append("Full DORA briefly leases an address from the pool, then releases it.", T.DIM);
    }

    bool Busy() => Test is { Finished: false };

    void Toggle()
    {
        if (Busy()) { Test!.Stop(); return; }
        var mac = realMac ? N.Link(ifc).Mac : null;
        log.Clear();
        Test = new DhcpTest(ifc, server == "" ? null : server, mac, dora);
        idx = 0;
        Test.Start();
    }

    public override void OnExit() => Test?.Stop();

    public override bool Update()
    {
        bool changed = false, busy = Busy();
        var (lbl, st) = busy ? ("■ Stop", "stop") : ("▶ Test", "primary");
        if (lbl != bGo.Label) { bGo.Label = lbl; bGo.Style = st; changed = true; }
        if (Test != null)
        {
            var fresh = Test.Lines.From(idx);
            if (fresh.Count > 0) { idx += fresh.Count; log.Extend(fresh.Select(l => (l.Text, l.Colour))); changed = true; }
            int t = (int)(App.Now() * 2);
            if (busy && t != tick) { tick = t; changed = true; }
        }
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    (List<Card>, string) Data()
    {
        var cards = new List<Card>();
        var raw = string.Join("\n", log.Src.Select(l => l.Item1));
        var t = Test;
        if (t != null)
        {
            var replies = t.RepliesCopy();
            var lines = t.Lines.All().Select(l => l.Text).ToList();
            var types = replies.Select(r => r.P.Type).ToHashSet();
            var stages = new List<(string, Rgb)>
            {
                ("DISCOVER", lines.Any(l => l.Contains("DISCOVER on")) ? T.GOOD : T.DIM),
                ("OFFER", types.Contains("OFFER") ? T.GOOD : T.DIM),
                ("REQUEST", lines.Any(l => l.StartsWith("REQUEST ")) ? T.GOOD : T.DIM),
                (types.Contains("NAK") ? "NAK" : "ACK", types.Contains("NAK") ? T.BAD : types.Contains("ACK") ? T.GOOD : T.DIM),
            };
            cards.Add(new Card("DHCP CONVERSATION", Detail: t.Dora ? "Full DORA" : "Discover only: REQUEST / ACK not run", Stages: stages));
            var servers = replies.Where(r => r.P.Type == "OFFER").Select(r => r.P.Opts.TryGetValue(54, out var b) ? string.Join(".", b) : r.Src).ToHashSet();
            if (servers.Count > 1) cards.Add(new Card("MULTIPLE DHCP SERVERS", $"{servers.Count} servers answered", "Check these are expected; investigate unknown servers", T.WARN));
            foreach (var (ms, p, src) in replies)
            {
                cards.Add(new Card($"{p.Type} · {src}", p.Yiaddr, $"Response {ms:0} ms", p.Type == "NAK" ? T.BAD : T.GOOD));
                foreach (var (label, value) in DhcpTest.DescribeOptions(p.Opts)) cards.Add(new Card(label, value, Colour: T.HEAD));
            }
            raw = raw + "\n\n" + ResultViews.Dump("Decoded DHCP replies (option bytes in hex)", replies.Select(r => new object[] { r.Ms, r.P.Plain(), r.Src }));
        }
        var srcl = log.Src.Select(l => (l.Item1, l.Item2)).ToList();
        cards.AddRange(ResultViews.Alerts(srcl));
        if (cards.Count == 0) cards = ResultViews.Details(srcl);
        return (cards, raw);
    }

    public override void DrawOverlay()
    {
        var c = Ui.C;
        if (Busy())
        {
            var r = log.Rect;
            double el = Test!.T0 is DateTime t0 ? (DateTime.UtcNow - t0).TotalSeconds : 0;
            var f = T.Font(11, true);
            var txt = $" waiting for replies… {el:0}s ";
            var (w, h) = f.Size(txt);
            var b = new R(r.Right - 8 - w, r.Y + 4, w, h);
            c.Rect(T.ACCENT_DK, b, 0, 4);
            c.Blit(f, txt, T.WHITE, b.X, b.Y);
        }
        else if (ifaces.Count == 0) Ui.Text("No network interfaces", log.Rect.CenterX, log.Rect.CenterY, 13, T.BAD, anchor: Anchor.Center);
    }
}
