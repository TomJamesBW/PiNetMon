using PiNetMon.Platform;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Shared scan state so detail/channel screens see the same results.</summary>
public sealed class WifiState
{
    public volatile List<Bss> Bss = new();
    public volatile bool Scanning;
    public string? Error;
    public DateTime When;
    public volatile int Version;
}

public sealed class WifiScreen : Screen
{
    public readonly WifiState State = new();
    List<string> wifs = new();
    public string? Wif;
    R card;
    readonly Dictionary<string, Button> btns = new();
    ListView<WifiGroup> list = null!;
    Button enableBtn = null!;
    public WifiCaps Caps = new();
    public WifiLink Lk = new();
    string lkIp = "";
    public string Radio = "ok";
    (string, Rgb)? msg;
    public double NextPoll;
    int seen = -1;
    N.ThreadJob? busy;
    ResultViews? rv;

    public WifiScreen(App app) : base(app) { Title = "Wi-Fi"; }

    protected override void Build()
    {
        wifs = WifiTool.WirelessIfaces();
        var cur = App.Iface;
        Wif = wifs.Contains(cur) ? cur : wifs.FirstOrDefault();
        card = new R(M, Hdr + M, W - 2 * M, 46);
        int y = card.Bottom + M;
        var specs = new (string, Action)[] { ("↻ Scan", Scan), ("Channels", Channels), ("Heat map", HeatmapOpen), ("Hidden…", Hidden), ("Disconnect", Disconnect) };
        var rows = Portrait ? new[] { specs[..3], specs[3..] } : new[] { specs };
        foreach (var row in rows)
        {
            double bw = (W - M * (row.Length + 1)) / (double)row.Length;
            for (int i = 0; i < row.Length; i++)
            {
                var b = Add(new Button(new R((int)(M + i * (bw + M)), y, (int)bw, 30), row[i].Item1, row[i].Item2, "chip", fontSize: 13));
                if (row[i].Item1 == "↻ Scan") { b.Icon = "refresh"; b.Label = "Scan"; }
                btns[row[i].Item1] = b;
            }
            y += 30 + M;
        }
        list = Add(new ListView<WifiGroup>(new R(M, y, W - 2 * M, H - y - M), 40, RenderRow, OpenNet, "Tap Scan to find networks"));
        enableBtn = Add(new Button(new R(card.Right - 96, card.Y + 7, 90, 32), "Enable", Enable, "primary", fontSize: 14));
        enableBtn.Visible = false;
        if (Wif != null) Caps = WifiTool.AdapterCaps(Wif);
        rv = new ResultViews(this, "wifi", list, Data);
    }

    public override void OnEnter()
    {
        Poll();
        if (Wif != null && Radio == "ok") Scan();
    }

    public override void OnResume() => NextPoll = 0;

    public void Scan()
    {
        if (Wif == null || State.Scanning) return;
        var st = State;
        st.Scanning = true; st.Version++;
        var iface = Wif;
        new Thread(() =>
        {
            var (bss, err) = WifiTool.Scan(iface);
            st.Bss = bss; st.Error = err; st.When = DateTime.UtcNow;
            st.Scanning = false; st.Version++;
        }) { IsBackground = true }.Start();
    }

    void Enable()
    {
        if (busy != null) return;
        msg = ("Enabling radio…", T.ACCENT);
        var country = Cfg.Str("wifi_country", "GB");
        var iface = Wif!;
        busy = new N.ThreadJob(j => { var (ok, m) = WifiTool.EnableRadio(iface, country); j.Emit(m, ok ? T.GOOD : T.BAD); });
    }

    void Disconnect()
    {
        if (Wif != null && Lk.Connected) { WifiTool.Disconnect(Wif); msg = ("Disconnected", T.WARN); NextPoll = 0; }
    }

    void Hidden()
    {
        if (Wif == null) return;
        Keyboard("Hidden network name (SSID)", "", ssid =>
            Keyboard($"Password for {ssid} (blank = open)", "", pw => ConnectTo(ssid, pw, true), allowEmpty: true, secret: true));
    }

    void ConnectTo(string ssid, string pw, bool hidden = false) =>
        App.Push(new WifiNetworkScreen(App, this, new WifiGroup { Ssid = ssid, Label = ssid, Security = "?" }, (pw == "" ? null : pw, hidden)));

    void Channels() => App.Push(new ChannelScreen(App, State) { Caps = Caps });
    void HeatmapOpen() => App.Push(new HeatmapSetupScreen(App, Wif));
    void OpenNet(WifiGroup g) => App.Push(new WifiNetworkScreen(App, this, g));

    void Poll()
    {
        if (Wif == null) return;
        Radio = WifiTool.RadioState(Wif);
        Lk = Radio == "ok" ? WifiTool.Link(Wif) : new WifiLink();
        lkIp = N.Ipv4Cidr(Wif);
    }

    public override bool Update()
    {
        bool changed = false;
        double now = App.Now();
        if (now >= NextPoll) { NextPoll = now + 2; Poll(); changed = true; }
        if (busy != null && !busy.Running)
        {
            var lines = busy.Lines.All();
            if (lines.Count > 0) msg = (lines[^1].Text, lines[^1].Colour ?? T.FG);
            busy = null;
            NextPoll = 0;
            if (Radio != "ok" || State.Bss.Count == 0) Task.Delay(1000).ContinueWith(_ => Scan());
            changed = true;
        }
        if (State.Version != seen)
        {
            seen = State.Version;
            list.SetItems(WifiTool.GroupBySsid(State.Bss, Lk.Bssid == "" ? null : Lk.Bssid));
            list.Empty = State.Error != null && State.Bss.Count == 0 ? "Scan failed: " + State.Error : State.Scanning ? "Scanning…" : "No networks found";
            changed = true;
        }
        btns["↻ Scan"].Label = State.Scanning ? "Scanning…" : "Scan";
        btns["Disconnect"].Enabled = Lk.Connected;
        enableBtn.Visible = Radio != "ok" && Wif != null;
        if (Radio != "ok" && State.Bss.Count == 0) list.Empty = "Radio is off — tap Enable to scan";
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    (List<Card>, string) Data()
    {
        var raw = ResultViews.Dump("Decoded Wi-Fi survey / capabilities / link", new { @interface = Wif, radio = Radio, error = State.Error, capabilities = Caps.Plain(), link = Lk.Plain(), access_points = State.Bss.Select(b => b.Plain()) });
        lock (WifiTool.ScanOutput) raw += "\n\nOriginal scan output\n" + (Wif != null && WifiTool.ScanOutput.TryGetValue(Wif, out var so) ? so : "No scan output captured yet");
        lock (WifiTool.LinkOutput) raw += "\n\nOriginal link output\n" + (Wif != null && WifiTool.LinkOutput.TryGetValue(Wif, out var lo) ? lo : "No link output captured yet");
        return (new List<Card>(), raw);
    }

    void RenderRow(R r, WifiGroup g, bool pressed)
    {
        var c = Ui.C;
        c.Card(r, 7, pressed ? T.PANEL2 : T.PANEL, g.Connected ? T.GOOD : T.EDGE);
        if (g.Connected) c.Rect(T.GOOD, r, 2, 7);
        var f1 = T.Font(14, true); var f2 = T.Font(11);
        var sig = g.Signal;
        c.Blit(f2, sig != null ? $"{sig:0} dBm" : "", T.DIM, r.Right - 6, r.Y + 6, Anchor.TopRight);
        Ui.SignalBars(r.Right - 26, r.Y + 22, (int?)sig, 12);
        var col = g.Ssid != "" ? T.FG : T.DIM;
        double x = r.X + 8;
        if (g.Connected) { Icons.Draw(c, "check", x, r.Y + 4, 14, 14, T.GOOD, 2.8); x += 18; }
        Ui.TextF(f1, g.Label, g.Connected ? T.GOOD : col, x, r.Y + 3, Anchor.TopLeft, r.W - 90 - (x - r.X - 8));
        var ch = string.Join(",", g.Channels.Take(4));
        var sub = $"{g.Security} · ch {ch} · {string.Join("/", g.Bands.Select(b => b.Split(' ')[0]))} GHz";
        if (g.Std != "") sub += $" · {g.Std}";
        if (g.Aps.Count > 1) sub += $" · {g.Aps.Count} APs";
        Ui.TextF(f2, sub, T.DIM, r.X + 8, r.Y + 22, Anchor.TopLeft, r.W - 50);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var r = card;
        c.Card(r, 9, T.PANEL);
        if (Wif == null)
        {
            Ui.Text("No Wi-Fi adapter found", r.X + 10, r.Y + 6, 15, T.BAD, true);
            Ui.Text("Plug in a USB Wi-Fi adapter or check the driver.", r.X + 10, r.Y + 26, 12, T.DIM, maxW: r.W - 20);
            return;
        }
        var tag = Wif + (wifs.Count > 1 ? " · tap to switch adapter" : "");
        if (Radio != "ok")
        {
            Ui.Text("Radio is off" + (Radio == "hard" ? " (hardware switch)" : ""), r.X + 10, r.Y + 5, 15, T.WARN, true, maxW: r.W - 110);
            Ui.Text($"Sets country {Cfg.Str("wifi_country", "GB")} & unblocks · {tag}", r.X + 10, r.Y + 26, 11, T.DIM, maxW: r.W - 110);
        }
        else if (Lk.Connected)
        {
            Ui.SignalBars(r.X + 8, r.Y + 8, Lk.Signal, 14);
            Ui.Text(Lk.Ssid, r.X + 30, r.Y + 4, 16, T.GOOD, true, maxW: r.W - 110);
            Ui.Text($"{Lk.Signal?.ToString() ?? "?"} dBm", r.Right - 8, r.Y + 6, 13, T.FG, true, anchor: Anchor.TopRight);
            var std = Lk.Std != "" ? $"{Lk.Std} · " : "";
            var sub = $"ch {Lk.Channel?.ToString() ?? "?"} {Lk.Band} · {std}{(Lk.TxRate != "" ? Lk.TxRate : "?").Split(" MBit")[0]} Mb/s · {(lkIp != "" ? lkIp : "no IP")}";
            var col = T.DIM;
            if (msg is { } m) { sub = m.Item1; col = m.Item2; }
            Ui.Text(sub, r.X + 8, r.Y + 26, 12, col, maxW: r.W - 16);
        }
        else
        {
            Ui.Text($"Not connected · {tag}", r.X + 10, r.Y + 5, 15, T.FG, true, maxW: r.W - 20);
            var (sub, col) = msg ?? ((Caps.Summary != "" ? $"Adapter: {Caps.Summary}" : "Tap a network to connect or survey it"), T.DIM);
            Ui.Text(sub, r.X + 10, r.Y + 26, 12, col, maxW: r.W - 20);
        }
    }

    public override void TouchEv(Ev ev)
    {
        // Tapping the status card cycles between Wi-Fi adapters (e.g. onboard + USB dongle).
        if (ev.Kind == "down" && wifs.Count > 1 && card.Collide(ev.X, ev.Y) && !(enableBtn.Visible && enableBtn.Rect.Collide(ev.X, ev.Y)))
        {
            Wif = wifs[(wifs.IndexOf(Wif!) + 1) % wifs.Count];
            Caps = WifiTool.AdapterCaps(Wif);
            State.Bss = new(); State.Version++;
            msg = ($"Using adapter {Wif}", T.ACCENT);
            NextPoll = 0;
            Scan();
            return;
        }
        base.TouchEv(ev);
    }
}

/// <summary>Details for one SSID (every BSSID heard) plus connect / disconnect / forget.</summary>
public sealed class WifiNetworkScreen : Screen
{
    readonly WifiScreen parent;
    readonly WifiGroup g;
    readonly (string? Pw, bool Hidden)? autoconnect;
    bool saved;
    readonly Dictionary<string, Button> btns = new();
    LogView log = null!;
    N.ThreadJob? job;
    int idx;

    public WifiNetworkScreen(App app, WifiScreen parent, WifiGroup group, (string?, bool)? autoconnect = null) : base(app)
    {
        this.parent = parent; g = group; Title = group.Label; this.autoconnect = autoconnect;
    }

    public override string? HeaderIcon => "wifi";

    protected override void Build()
    {
        int y = Hdr + M;
        saved = g.Ssid != "" && WifiTool.SavedNetworks().Contains(g.Ssid);
        var specs = new List<(string, Action, string)> { g.Connected ? ("Disconnect", (Action)Disconnect, "stop") : ("Connect", Connect, "primary"), ("Forget", Forget, "chip"), ("Use for tests", UseForTests, "chip") };
        double bw = (W - M * (specs.Count + 1)) / (double)specs.Count;
        for (int i = 0; i < specs.Count; i++) btns[specs[i].Item1] = Add(new Button(new R((int)(M + i * (bw + M)), y, (int)bw, 34), specs[i].Item1, specs[i].Item2, specs[i].Item3, fontSize: 14));
        btns["Forget"].Enabled = saved;
        y += 34 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 4));
        Fill();
    }

    public override void OnEnter()
    {
        if (autoconnect is { } a) StartConnect(a.Pw, a.Hidden);
    }

    void Fill()
    {
        var L = log;
        L.Clear();
        var sec = g.Security;
        L.Append($"Security: {sec}" + (g.Std != "" ? $" · {g.Std}" : "") + (saved ? "   (saved)" : ""), T.HEAD);
        var caps = parent.Wif != null ? WifiTool.AdapterCaps(parent.Wif) : new WifiCaps();
        if (caps.Summary != "") L.Append($"Your adapter: {caps.Summary}", T.DIM);
        var bands = g.Aps.Select(b => b.Band).ToHashSet();
        if (bands.SetEquals(new[] { "6 GHz" }) && !caps.SixGhzUsable)
            L.Append("This network is 6 GHz only and this adapter can't use 6 GHz " + (caps.SixGhz ? "(blocked by the Wi-Fi country setting)." : "(needs a Wi-Fi 6E adapter)."), T.WARN);
        if (bands.Contains("6 GHz")) L.Append("6 GHz requires WPA3 (or OWE); WPA2-only devices can't join it.", T.DIM);
        if (sec.EndsWith("-Ent")) L.Append("Enterprise (802.1X) login isn't supported from the touch UI.", T.WARN);
        if (g.Aps.Count == 0) return;
        L.Append($"{g.Aps.Count} access point(s) heard:", T.DIM);
        foreach (var ap in g.Aps)
        {
            var vend = N.OuiVendor(ap.Bssid);
            L.Append((ap.Associated ? "● " : "") + ap.Bssid + (vend != "" ? $"  {vend[..Math.Min(22, vend.Length)]}" : ""), ap.Associated ? T.GOOD : T.FG);
            var bits = new List<string> { ap.Signal != null ? $"{ap.Signal:0} dBm" : "?", $"ch {ap.Channel} ({ap.Band}, {ap.Width} MHz)" };
            if (ap.Std != "") bits.Add(ap.Std);
            if (ap.Stations != null) bits.Add($"{ap.Stations} clients");
            if (ap.Util != null) bits.Add($"util {ap.Util}%");
            L.Append("    " + string.Join(" · ", bits), T.DIM);
        }
        if (g.Connected && parent.Wif != null)
        {
            L.Append("", null);
            L.Append("── Current link ──", T.HEAD);
            foreach (var (k, v) in WifiTool.StationInfo(parent.Wif)) L.Append($"{k,-15} {v}");
        }
    }

    void Connect()
    {
        if (job is { Running: true }) return;
        if (g.Security.EndsWith("-Ent")) return;
        if (g.Security == "Open" || saved) StartConnect(null);
        else Keyboard($"Password for {g.Ssid}", "", pw => StartConnect(pw), secret: true);
    }

    void StartConnect(string? pw, bool hidden = false)
    {
        var iface = parent.Wif;
        if (iface == null) return;
        if (pw != null && pw.Length > 0 && pw.Length < 8 && g.Security != "WEP") { log.Append("WPA passwords are at least 8 characters.", T.BAD); return; }
        var ssid = g.Ssid;
        job = new N.ThreadJob(j => WifiTool.Connect(j, iface, ssid, pw, hidden));
        idx = 0;
        log.Append("", null);
    }

    void Disconnect() { WifiTool.Disconnect(parent.Wif!); log.Append("Disconnected.", T.WARN); parent.NextPoll = 0; }

    void Forget()
    {
        if (WifiTool.Forget(g.Ssid)) { log.Append("Saved network removed.", T.WARN); saved = false; btns["Forget"].Enabled = false; }
    }

    void UseForTests()
    {
        Cfg.Set("interface", parent.Wif!);
        App.RefreshStatus();
        log.Append($"All tools now use {parent.Wif}. (Interfaces screen → Auto to switch back.)", T.GOOD);
    }

    public override bool Update()
    {
        if (job == null) return false;
        var fresh = job.Lines.From(idx);
        if (fresh.Count == 0) return false;
        idx += fresh.Count;
        log.Extend(fresh.Select(l => (l.Text, l.Colour)));
        if (!job.Running) { parent.NextPoll = 0; parent.Scan(); }
        return true;
    }
}

/// <summary>Classic Wi-Fi analyser: each AP drawn as a curve over the channels it occupies.</summary>
public sealed class ChannelScreen : Screen
{
    static readonly Rgb[] Palette = { Rgb.Of(0, 168, 232), Rgb.Of(72, 204, 122), Rgb.Of(242, 182, 52), Rgb.Of(236, 84, 84), Rgb.Of(170, 120, 255), Rgb.Of(255, 140, 200), Rgb.Of(90, 220, 220), Rgb.Of(220, 220, 120) };
    static readonly string[] Bands = { "2.4 GHz", "5 GHz", "6 GHz" };
    readonly WifiState state;
    public WifiCaps? Caps;
    string band = "2.4 GHz";
    Button btn = null!;
    R plot;
    int seen = -1;

    public ChannelScreen(App app, WifiState state) : base(app) { Title = "Channels"; this.state = state; }

    protected override void Build()
    {
        btn = Add(new Button(new R(W - M - 90, Hdr + M, 90, 28), "2.4 GHz", Toggle, "chip", fontSize: 13));
        plot = new R(M + 26, Hdr + 2 * M + 28, W - 2 * M - 30, H - Hdr - 3 * M - 28 - 34);
    }

    void Toggle() { band = Bands[(Array.IndexOf(Bands, band) + 1) % Bands.Length]; btn.Label = band; seen = -1; }

    public override bool Update()
    {
        if (state.Version != seen) { seen = state.Version; return true; }
        return false;
    }

    static uint Crc32(string s)
    {
        uint crc = 0xFFFFFFFF;
        foreach (var b in System.Text.Encoding.UTF8.GetBytes(s))
        {
            crc ^= b;
            for (int k = 0; k < 8; k++) crc = (crc & 1) != 0 ? (crc >> 1) ^ 0xEDB88320 : crc >> 1;
        }
        return ~crc;
    }

    /// <summary>Centre channel of the 40/80/160 MHz block a primary channel belongs to.</summary>
    static double BlockCentre(int ch, int n20, string band)
    {
        if (n20 <= 1) return ch;
        int first = band == "6 GHz" ? 1 : ch >= 149 ? 149 : ch >= 100 ? 100 : 36;
        int idx = (ch - first) / 4;
        return first + idx / n20 * n20 * 4 + (n20 - 1) * 2;
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var p = plot;
        var aps = state.Bss.Where(b => b.Band == band && b.Signal != null).ToList();
        var counts = new Dictionary<int, int>();
        foreach (var b in aps) counts[b.Channel] = counts.GetValueOrDefault(b.Channel) + 1;
        // X axis in channel numbers (5 MHz each, so a 20 MHz channel is 4 wide). 2.4 and 5 GHz
        // use a fixed grid so the layout never moves between scans; 5 GHz closes the unused
        // 68–96 range into a short break. 6 GHz has too many channels for that and fits the
        // channels in use.
        List<int> chans; Func<double, double> unit; double units; (double From, double To)? brk = null;
        if (band == "2.4 GHz") { chans = Enumerable.Range(1, 13).ToList(); unit = ch => ch + 1; units = 16; }
        else if (band == "5 GHz")
        {
            int last = aps.Any(b => b.Channel > 165) ? 177 : 165;
            chans = Enumerable.Range(0, 8).Select(i => 36 + 4 * i).Concat(Enumerable.Range(0, 12).Select(i => 100 + 4 * i))
                .Concat(Enumerable.Range(0, (last - 149) / 4 + 1).Select(i => 149 + 4 * i)).ToList();
            const double gap = 6;   // width of the 64→100 break, in channel units
            unit = ch => ch < 82 ? ch - 34 : 32 + gap + (ch - 98);
            units = 32 + gap + (last + 2 - 98);
            brk = (32, 32 + gap);
        }
        else
        {
            var used = counts.Keys.OrderBy(x => x).ToList();
            if (used.Count == 0) used = new() { 37, 53, 69, 85 };
            double lo = used[0] - 10, hi = used[^1] + 10;
            chans = used; unit = ch => ch - lo; units = hi - lo;
        }
        Ui.Text($"{aps.Count} APs on {band}  (×n = APs per channel)" + (state.Scanning ? "  (scanning…)" : ""), M + 2, Hdr + 10, 13, T.FG, true, maxW: W - 3 * M - 92);
        c.Rect(T.LOG_BG, p, 0, 4);
        double Y(double dbm) => p.Bottom - (Math.Max(-95, Math.Min(-25, dbm)) + 95) / 70 * p.H;
        double X(double ch) => p.X + unit(ch) / units * p.W;
        if (brk is var (b0, b1))
        {
            // Hatched break between UNII-2 (64) and UNII-2e (100).
            int x0 = (int)(p.X + b0 / units * p.W), x1 = (int)(p.X + b1 / units * p.W);
            var clip0 = c.GetClip();
            c.SetClip(new R(x0, p.Y, x1 - x0, p.H));
            c.Rect(T.PANEL, new R(x0, p.Y, x1 - x0, p.H), 0, 0);
            for (int yy = p.Y; yy < p.Bottom + (x1 - x0); yy += 8) c.Line(T.EDGE, x0, yy, x1, yy - (x1 - x0), 1);
            c.SetClip(clip0);
        }
        foreach (var dbm in new[] { -30, -50, -70, -90 })
        {
            double y = Y(dbm);
            c.Line(T.PANEL, p.X, (int)y, p.Right, (int)y);
            Ui.Text(dbm.ToString(), p.X - 3, y, 10, T.DIM, anchor: Anchor.MidRight);
        }
        foreach (var ch in chans) c.Line(T.PANEL, (int)X(ch), p.Y, (int)X(ch), p.Bottom);
        // Channel numbers: channels with APs first, then the band edges, then the rest, each
        // only where it fits, so labels never overlap however narrow the screen.
        var lf = T.Font(band == "2.4 GHz" ? 11 : 10);
        var edges = new HashSet<int> { 1, 13, 36, 52, 64, 100, 149, 165 };
        var taken = new List<(double L, double R)>();
        foreach (var ch in chans.OrderByDescending(ch => counts.ContainsKey(ch)).ThenByDescending(edges.Contains).ThenBy(ch => ch))
        {
            double x = X(ch), hw = lf.Size(ch.ToString()).W / 2.0 + 2;
            if (x - hw < p.X - 6 || x + hw > p.Right + 6 || taken.Any(t => x - hw < t.R && x + hw > t.L)) continue;
            taken.Add((x - hw, x + hw));
            int n = counts.GetValueOrDefault(ch);
            Ui.Text(ch.ToString(), x, p.Bottom + 3, band == "2.4 GHz" ? 11 : 10, n > 0 ? T.FG : T.DIM, anchor: Anchor.MidTop);
            if (n > 0) Ui.Text($"×{n}", x, p.Bottom + 16, 10, n > 3 ? T.WARN : T.DIM, anchor: Anchor.MidTop);
        }
        var old = c.GetClip();
        c.SetClip(p);
        var labels = new List<(string, double, double, Rgb)>();
        foreach (var b in aps.OrderBy(b => b.Signal))
        {
            var col = Palette[Crc32(b.Ssid != "" ? b.Ssid : b.Bssid) % Palette.Length];
            // Half the occupied width in channel units (20 MHz = 4), drawn over the bonded block
            // rather than centred on the primary channel.
            int n20 = band != "2.4 GHz" ? Math.Max(1, b.Width / 20) : b.Width >= 40 ? 2 : 1;
            int w = 2 * n20;
            double ch = band == "2.4 GHz" ? b.Channel : BlockCentre(b.Channel, n20, band);
            double s = b.Signal!.Value;
            var pts = new List<(double, double)> { (X(ch - w), p.Bottom), (X(ch - w + 0.7), Y(s)), (X(ch + w - 0.7), Y(s)), (X(ch + w), p.Bottom) };
            c.Polygon(col.WithAlpha(0.12), pts);
            c.Lines(col, false, pts, 2);
            labels.Add((b.Ssid != "" ? b.Ssid : "(hidden)", X(ch), Y(s) - 2, col));
        }
        var placed = new List<R>();
        var f = T.Font(10, true);
        foreach (var (name, x, y, col) in labels.TakeLast(8).Reverse())
        {
            var label = name[..Math.Min(14, name.Length)];
            var (tw, th) = f.Size(label);
            var r = new R((int)(x - tw / 2), (int)Math.Max(p.Y + 1, y - 12), tw, th);
            r.X = Math.Max(p.X, Math.Min(r.X, p.Right - r.W)); r.Y = Math.Max(p.Y, Math.Min(r.Y, p.Bottom - r.H));
            while (placed.Any(q => q.Collide(r)) && r.Bottom < p.Bottom - 12) r.Y += 11;
            placed.Add(r);
            c.Blit(f, label, col, r.X, r.Y);
        }
        c.SetClip(old);
        if (aps.Count == 0)
        {
            string m;
            var caps = Caps;
            bool known = caps != null && caps.Bands.Count > 0;
            bool have = caps != null && caps.Bands.TryGetValue(band, out var bb) && bb.Enabled > 0;
            if (known && !have)
            {
                var why = caps!.Bands.ContainsKey(band) ? "blocked by the Wi-Fi country setting" : "not supported by this adapter";
                m = $"{band}: {why}" + (band == "6 GHz" && !why.Contains("country") ? " (needs a Wi-Fi 6E adapter)" : "");
            }
            else m = "No APs on this band. Scan from the Wi-Fi screen.";
            Ui.Text(m, p.CenterX, p.CenterY, 12, T.DIM, anchor: Anchor.Center, maxW: p.W - 10);
        }
    }
}
