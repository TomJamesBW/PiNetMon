using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

static class BtUi
{
    public static readonly string[] Filters = { "All", "Beacons", "Trackers", "BLE", "Classic", "Named" };
    public static readonly string[] Sorts = { "Signal", "Name", "Newest", "Address" };
    public const double Stale = 30;

    public static string Ago(double t)
    {
        int s = (int)(BtDevice.Now() - t);
        return s < 2 ? "now" : s < 120 ? $"{s}s" : $"{s / 60}m";
    }

    public static Rgb TagColor(string tag)
    {
        if (tag == "tracker" || tag.Contains("Find My") || tag.Contains("Tile") || tag.Contains("SmartTag")) return T.WARN;
        if (tag.StartsWith("iBeacon") || tag.StartsWith("Eddystone") || tag.StartsWith("AltBeacon")) return T.ACCENT;
        return T.DIM;
    }

    public static string BlipKind(BtDevice d) => d.Cls.Tracker ? "tracker" : d.Cls.Beacon != null ? "beacon" : "other";
    public static Rgb BlipColour(string kind) => kind switch { "tracker" => T.WARN, "beacon" => T.ACCENT, _ => T.FG };

    /// <summary>Shape as well as colour: diamond = tracker, square = beacon, circle = anything else.</summary>
    public static void DrawBlip(string kind, double x, double y, double r, Rgb colour, bool hollow = false)
    {
        var c = Ui.C;
        int w = hollow ? 1 : 0;
        r = Math.Max(2, r);
        if (kind == "tracker") { r += 1; c.Polygon(colour, new[] { (x, y - r), (x + r, y), (x, y + r), (x - r, y) }, w); }
        else if (kind == "beacon") c.Rect(colour, new R((int)(x - r + 1), (int)(y - r + 1), (int)(2 * r - 1), (int)(2 * r - 1)), w);
        else c.Circle(colour, x, y, r, w);
    }

    public static string PlainNum(double v) => v == Math.Floor(v) && Math.Abs(v) < 1e15 ? ((long)v).ToString() : v.ToString("0.#");
}

public sealed class BluetoothScreen : Screen
{
    public BtScanner? Scanner;
    public int FIdx, SIdx;
    Button bGo = null!, bFilter = null!, bSort = null!, bAdapter = null!;
    R sumR;
    ListView<BtDevice> list = null!;
    int seen = -1;
    double next;

    public BluetoothScreen(App app) : base(app) { Title = "Bluetooth"; }

    protected override void Build()
    {
        int y = Hdr + M;
        var specs = new (string, Action, string)[] { ("■ Stop", Toggle, "stop"), ("Show: All", CycleFilter, "chip"), ("Sort: Signal", CycleSort, "chip"), ("Clear", Clear, "chip") };
        double bw = (W - M * (specs.Length + 1)) / (double)specs.Length;
        var btns = specs.Select((s, i) => Add(new Button(new R((int)(M + i * (bw + M)), y, (int)bw, 30), s.Item1, s.Item2, s.Item3, fontSize: 13))).ToList();
        bGo = btns[0]; bFilter = btns[1]; bSort = btns[2];
        y += 30 + M;
        int cw = Portrait ? 104 : 118, rw = 62;
        sumR = new R(M, y + 3, W - 4 * M - cw - rw, 16);
        Add(new Button(new R(W - 2 * M - cw - rw, y, rw, 22), "Radar", OpenRadar, "chip", fontSize: 12) { Icon = "radar" });
        bAdapter = Add(new Button(new R(W - M - cw, y, cw, 22), "Adapter", CycleAdapter, "chip", fontSize: 12));
        y += 22 + M;
        list = Add(new ListView<BtDevice>(new R(M, y, W - 2 * M, H - y - M), 40, RenderRow, OpenDev, "Starting Bluetooth scan…"));
    }

    public override void OnEnter() => Start();
    public override void OnExit() => Scanner?.Stop();

    public void Start(bool keep = true)
    {
        if (Scanner is { IsAlive: true }) return;
        var old = Scanner != null && keep ? Scanner.Devices : new();
        Scanner = new BtScanner(adapterPref: Cfg.Str("bt_adapter", "auto")) { Devices = old };
        Scanner.Start();
        seen = -1;
    }

    /// <summary>Auto -> each adapter (by MAC) -> Auto. Restarts the scan on the chosen radio.</summary>
    void CycleAdapter()
    {
        var adapters = Scanner is { Adapters.Count: > 0 } ? Scanner.Adapters : Bt.ListAdapters();
        var opts = new List<string> { "auto" }.Concat(adapters.Select(a => a.Address)).ToList();
        var cur = Cfg.Str("bt_adapter", "auto");
        var nxt = opts.Contains(cur) ? opts[(opts.IndexOf(cur) + 1) % opts.Count] : "auto";
        Cfg.Set("bt_adapter", nxt);
        bool wasRunning = Scanner is { IsAlive: true };
        if (Scanner != null) { Scanner.Stop(); Scanner.Join(2000); }   // let it StopDiscovery before the new scan starts
        if (wasRunning || Scanner == null) Start(keep: false);
        else Scanner.Clear();
        seen = -1;
    }

    string AdapterText()
    {
        bool auto = Cfg.Str("bt_adapter", "auto") == "auto";
        if (Scanner?.Adapter != null) return (auto ? "Auto: " : "") + Scanner.Adapter.Label;
        var a = Cfg.Str("bt_adapter");
        return auto ? "Auto" : a[Math.Max(0, a.Length - 8)..];
    }

    public void Toggle() { if (Scanner is { IsAlive: true }) Scanner.Stop(); else Start(); }
    void Clear() { Scanner?.Clear(); seen = -1; }
    public void CycleFilter() { FIdx = (FIdx + 1) % BtUi.Filters.Length; bFilter.Label = "Show: " + BtUi.Filters[FIdx]; seen = -1; }
    void CycleSort() { SIdx = (SIdx + 1) % BtUi.Sorts.Length; bSort.Label = "Sort: " + BtUi.Sorts[SIdx]; seen = -1; }
    void OpenDev(BtDevice d) => App.Push(new BtDeviceScreen(App, this, d.Address));
    void OpenRadar() => App.Push(new BtRadarScreen(App, this));

    public List<BtDevice> VisibleDevices()
    {
        var devs = Scanner?.Snapshot() ?? new();
        devs = BtUi.Filters[FIdx] switch
        {
            "Beacons" => devs.Where(d => d.Cls.Beacon != null).ToList(),
            "Trackers" => devs.Where(d => d.Cls.Tracker).ToList(),
            "BLE" => devs.Where(d => d.Cls.Kind is "le" or "dual").ToList(),
            "Classic" => devs.Where(d => d.Cls.Kind is "classic" or "dual").ToList(),
            "Named" => devs.Where(d => d.Name != "").ToList(),
            _ => devs,
        };
        double now = BtDevice.Now();
        return BtUi.Sorts[SIdx] switch
        {
            "Signal" => devs.OrderBy(d => now - d.Last > BtUi.Stale).ThenBy(d => -(d.Rssi ?? -200)).ToList(),
            "Name" => devs.OrderBy(d => d.Name == "").ThenBy(d => (d.Name != "" ? d.Name : d.Address).ToLowerInvariant(), StringComparer.Ordinal).ToList(),
            "Newest" => devs.OrderBy(d => -d.First).ToList(),
            _ => devs.OrderBy(d => d.Address, StringComparer.Ordinal).ToList(),
        };
    }

    public override bool Update()
    {
        var sc = Scanner;
        if (sc == null) return false;
        bool running = sc.IsAlive;
        var al = AdapterText() + " ▸";
        if (al != bAdapter.Label) bAdapter.Label = al;
        var (label, style) = running ? ("■ Stop", "stop") : ("▶ Scan", "primary");
        bool changed = label != bGo.Label;
        bGo.Label = label; bGo.Style = style;
        double now = BtDevice.Now();
        if (sc.Version != seen || now >= next)
        {
            seen = sc.Version; next = now + 1;
            list.SetItems(VisibleDevices());
            list.Empty = sc.Error ?? (sc.Snapshot().Count == 0 ? (running ? "Scanning… (devices appear as they advertise)" : "No devices found") : $"No devices match '{BtUi.Filters[FIdx]}'");
            changed = true;
        }
        return changed;
    }

    void RenderRow(R r, BtDevice d, bool pressed)
    {
        var c = Ui.C;
        bool stale = BtDevice.Now() - d.Last > BtUi.Stale;
        c.Card(r, 7, pressed ? T.PANEL2 : T.PANEL, d.Cls.Tracker && !stale ? T.WARN.WithAlpha(.45) : null);
        Font f1 = T.Font(14, true), f2 = T.Font(11), f3 = T.Font(10, true);
        var rssi = d.Rssi;
        c.Blit(f2, rssi != null ? $"{rssi} dBm" : "–", T.DIM, r.Right - 6, r.Y + 5, Anchor.TopRight);
        Ui.SignalBars(r.Right - 26, r.Y + 22, stale ? null : rssi, 12);
        var name = d.Name != "" ? d.Name : "(no name)";
        var col = stale || d.Name == "" ? T.DIM : T.FG;
        double x = r.X + 8;
        var nr = Ui.TextF(f1, name, col, x, r.Y + 3, Anchor.TopLeft, r.W * 0.45);
        x += nr.W + 6;
        foreach (var tag in d.Cls.Tags)
        {
            if (tag == "tracker") continue;
            var (tw, _) = f3.Size(tag);
            var tr = new R((int)x, r.Y + 5, tw + 8, 15);
            if (tr.Right > r.Right - 70) break;
            c.Rect(BtUi.TagColor(tag), tr, 0, 4);
            c.Blit(f3, tag, T.BG, tr.X + 4, tr.CenterY, Anchor.MidLeft);
            x = tr.Right + 4;
        }
        var bits = new List<string> { d.Address };
        if (d.Cls.Vendor != "") bits.Add(d.Cls.Vendor);
        else if (d.Cls.DevType != "") bits.Add(d.Cls.DevType);
        if (Bt.Distance(rssi, Bt.TxAt1m(d.Props, d.Cls)) is double dist) bits.Add($"~{BtUi.PlainNum(dist)} m");
        bits.Add(BtUi.Ago(d.Last));
        Ui.TextF(f2, string.Join(" · ", bits), T.DIM, r.X + 8, r.Y + 22, Anchor.TopLeft, r.W - 40);
    }

    public override void DrawBody()
    {
        var sc = Scanner;
        if (sc == null) return;
        var devs = sc.Snapshot();
        int nb = devs.Count(d => d.Cls.Beacon != null), nt = devs.Count(d => d.Cls.Tracker);
        int el = (int)(BtDevice.Now() - sc.Started);
        string txt; Rgb col;
        if (sc.Error != null) (txt, col) = ("Bluetooth unavailable", T.BAD);
        else if (sc.IsAlive) (txt, col) = ($"Scanning {el / 60}:{el % 60:00}", T.ACCENT);
        else (txt, col) = ("Stopped", T.DIM);
        if (sc.Error == null) txt += $" · {devs.Count} devices · {nb} beacons · {nt} trackers";
        if (sc.Note != "") (txt, col) = (sc.Note, T.WARN);
        Ui.Text(txt, sumR.X + 2, sumR.Y, 12, col, true, maxW: sumR.W - 4);
    }
}

public sealed class BtDeviceScreen : Screen
{
    readonly BluetoothScreen parent;
    readonly string addr;
    R card;
    LogView log = null!;
    double next;
    int seenUpd = -1;

    public BtDeviceScreen(App app, BluetoothScreen parent, string address) : base(app)
    {
        this.parent = parent; addr = address;
        var dev = parent.Scanner?.Get(address);
        Title = dev != null && dev.Name != "" ? dev.Name : address;
    }

    public override string? HeaderIcon => "bluetooth";

    protected override void Build()
    {
        card = new R(M, Hdr + M, W - 2 * M, 74);
        int y = card.Bottom + M;
        Add(new Button(new R(M, y, W - 2 * M, 30), "Find this device", () => App.Push(new BtFindScreen(App, parent, addr)), "primary", fontSize: 14) { Icon = "radar" });
        y += 30 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 15));
    }

    BtDevice? Dev() => parent.Scanner?.Get(addr);

    public override bool Update()
    {
        var d = Dev();
        if (d == null) return false;
        double now = BtDevice.Now();
        if (d.Updates == seenUpd && now < next) return false;
        seenUpd = d.Updates; next = now + 1;
        var kv = Bt.Details(d.Props, d.Cls);
        var ago = BtUi.Ago(d.Last);
        kv.InsertRange(Math.Min(2, kv.Count), new[]
        {
            ("First seen", DateTimeOffset.FromUnixTimeMilliseconds((long)(d.First * 1000)).ToLocalTime().ToString("HH:mm:ss")),
            ("Last seen", (ago == "now" ? "just now" : $"{ago} ago") + $" · {d.Updates} updates"),
        });
        log.SetLines(kv.Select(p => p.Item1.StartsWith("──") ? (p.Item1 + " ──", (Rgb?)T.HEAD) : p.Item1 == "" && p.Item2 == "" ? ("", null) : ($"{p.Item1,-14} {p.Item2}", null)).ToList());
        return true;
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var d = Dev();
        var r = card;
        c.Card(r, 10, T.PANEL);
        if (d == null) { Ui.Text("Device no longer in scan results", r.CenterX, r.CenterY, 13, T.DIM, anchor: Anchor.Center); return; }
        var rssi = d.Rssi;
        bool stale = BtDevice.Now() - d.Last > BtUi.Stale;
        Ui.SignalBars(r.X + 8, r.Y + 8, stale ? null : rssi, 14);
        var tags = string.Join(", ", d.Cls.Tags.Where(t => t != "tracker"));
        if (tags == "") tags = d.Cls.Kind switch { "le" => "BLE", "classic" => "Classic", _ => "Dual mode" };
        Ui.Text(tags, r.X + 30, r.Y + 6, 13, d.Cls.Tracker ? T.WARN : T.ACCENT, true, maxW: r.W - 150);
        Ui.Text(rssi != null ? $"{rssi} dBm" : "– dBm", r.Right - 8, r.Y + 3, 20, stale ? T.DIM : T.FG, true, anchor: Anchor.TopRight);
        if (Bt.Distance(rssi, Bt.TxAt1m(d.Props, d.Cls)) is double dist) Ui.Text($"≈ {BtUi.PlainNum(dist)} m (rough)", r.Right - 8, r.Y + 27, 11, T.DIM, anchor: Anchor.TopRight);
        var g = new R(r.X + 8, r.Y + 30, r.W - 110, r.H - 36);
        c.Rect(T.LOG_BG, g, 0, 4);
        var hist = d.RssiHist.Select(h => h.V).ToList();
        hist = hist.Skip(Math.Max(0, hist.Count - g.W / 3)).ToList();
        if (hist.Count > 1)
        {
            const double lo = -100, hi = -30;
            var pts = hist.Select((v, i) => ((double)g.X + i * 3, g.Bottom - (Math.Max(lo, Math.Min(hi, v)) - lo) / (hi - lo) * g.H)).ToList();
            c.Area(pts, g.Bottom, Accent.WithAlpha(.18));
            c.Lines(Accent, false, pts, 2);
        }
        Ui.Text("RSSI history", g.X + 3, g.Y + 1, 10, T.DIM);
    }
}

/// <summary>
/// A single radio measures signal strength only, not direction. The radar places each device at its
/// estimated distance from the centre and at a fixed angle derived from its address. The angle carries no meaning.
/// </summary>
sealed class RadarView : Widget
{
    readonly Action<BtDevice> onTap;
    public List<(double X, double Y, BtDevice D)> Blips = new();
    (int X, int Y)? down;

    public RadarView(R rect, Action<BtDevice> onTap) : base(rect) { this.onTap = onTap; Focusable = false; }

    public override bool Touch(TK kind, int x, int y)
    {
        if (kind == TK.Down)
        {
            if (!Rect.Collide(x, y)) return false;
            down = (x, y);
            return true;
        }
        if (down == null) return false;
        if (kind == TK.Up)
        {
            int dx = x - down.Value.X, dy = y - down.Value.Y;
            down = null;
            if (dx * dx + dy * dy > 144) return true;
            BtDevice? best = null;
            double bd = 26 * 26;
            foreach (var (bx, by, dev) in Blips)
            {
                double dd = (bx - x) * (bx - x) + (by - y) * (by - y);
                if (dd < bd) { best = dev; bd = dd; }
            }
            if (best != null) onTap(best);
        }
        return true;
    }

    public override void ResetPress() => down = null;
}

public sealed class BtRadarScreen : Screen
{
    const double Near = 0.3, Far = 30.0, DefaultTx1m = -59, SmoothS = 8, SweepS = 4.0;
    static readonly int[] Rings = { 1, 3, 10 };
    readonly BluetoothScreen parent;
    Button bGo = null!, bFilter = null!, bLabels = null!;
    bool labels = true;
    R disc, legendR;
    RadarView radar = null!;
    ListView<(BtDevice D, double? Dist, bool Guessed)> list = null!;
    readonly Dictionary<string, double> disp = new();
    int seen = -1;
    double nextList, nextFrame;
    readonly double t0 = BtDevice.Now();

    public BtRadarScreen(App app, BluetoothScreen parent) : base(app) { Title = "Bluetooth radar"; this.parent = parent; }

    public override int? Fps => 12;
    public override string? HeaderIcon => "radar";

    protected override void Build()
    {
        int y = Hdr + M;
        var specs = new (string, Action, string)[] { ("■ Stop", parent.Toggle, "stop"), ("Show: " + BtUi.Filters[parent.FIdx], CycleFilter, "chip"), ("Labels: On", ToggleLabels, "chip") };
        double bw = (W - M * (specs.Length + 1)) / (double)specs.Length;
        var b = specs.Select((s, i) => Add(new Button(new R((int)(M + i * (bw + M)), y, (int)bw, 30), s.Item1, s.Item2, s.Item3, fontSize: 13))).ToList();
        bGo = b[0]; bFilter = b[1]; bLabels = b[2];
        y += 30 + M;
        R side;
        if (Portrait)
        {
            int d = Math.Min(W - 2 * M, H - y - M - 116);
            disc = new R((W - d) / 2, y, d, d);
            side = new R(M, disc.Bottom + M, W - 2 * M, H - disc.Bottom - 2 * M);
        }
        else
        {
            int d = H - y - M;
            disc = new R(M, y, d, d);
            side = new R(disc.Right + M, y, W - disc.Right - 2 * M, d);
        }
        legendR = new R(side.X, side.Y, side.W, 36);
        radar = Add(new RadarView(disc, OpenDev));
        list = Add(new ListView<(BtDevice, double?, bool)>(new R(side.X, side.Y + 38, side.W, side.H - 38), 36, RenderRow, i => OpenDev(i.Item1), "Scanning…"));
    }

    void CycleFilter() { parent.CycleFilter(); bFilter.Label = "Show: " + BtUi.Filters[parent.FIdx]; seen = -1; }
    void ToggleLabels() { labels = !labels; bLabels.Label = "Labels: " + (labels ? "On" : "Off"); }
    void OpenDev(BtDevice d) => App.Push(new BtDeviceScreen(App, parent, d.Address));
    public override void OnResume() { bFilter.Label = "Show: " + BtUi.Filters[parent.FIdx]; seen = -1; }

    static double? SmoothedRssi(BtDevice d, double now)
    {
        var vals = d.RssiHist.Where(h => now - h.T <= SmoothS).Select(h => h.V).OrderBy(v => v).ToList();
        return vals.Count > 0 ? vals[vals.Count / 2] : d.Rssi;
    }

    static (double?, bool) RadarDistance(BtDevice d, double now)
    {
        var rssi = SmoothedRssi(d, now);
        if (rssi == null) return (null, true);
        var tx = Bt.TxAt1m(d.Props, d.Cls);
        return (Bt.Distance(rssi, tx ?? DefaultTx1m), tx == null);
    }

    static double Fraction(double? metres)
    {
        if (metres == null) return 1.0;
        double lo = Math.Log10(Near), hi = Math.Log10(Far);
        return Math.Max(0, Math.Min(1, (Math.Log10(Math.Max(metres.Value, 1e-3)) - lo) / (hi - lo)));
    }

    /// <summary>Stable pseudo-angle in degrees (0 = up, clockwise) for a device address.</summary>
    static double Bearing(string address)
    {
        uint crc = 0xFFFFFFFF;
        foreach (var by in System.Text.Encoding.UTF8.GetBytes(address.ToUpperInvariant()))
        {
            crc ^= by;
            for (int k = 0; k < 8; k++) crc = (crc & 1) != 0 ? (crc >> 1) ^ 0xEDB88320 : crc >> 1;
        }
        return (~crc % 3600) / 10.0;
    }

    public override bool Update()
    {
        var sc = parent.Scanner;
        double now = BtDevice.Now();
        bool running = sc is { IsAlive: true };
        (bGo.Label, bGo.Style) = running ? ("■ Stop", "stop") : ("▶ Scan", "primary");
        if (sc != null && (sc.Version != seen || now >= nextList))
        {
            seen = sc.Version; nextList = now + 1;
            var rows = parent.VisibleDevices().Select(d => { var (dist, g) = RadarDistance(d, now); return (d, dist, g); })
                .OrderBy(r => now - r.d.Last > BtUi.Stale).ThenBy(r => r.dist ?? 1e9).ToList();
            list.SetItems(rows);
            list.Empty = sc.Error ?? (sc.Snapshot().Count == 0 ? (running ? "Scanning…" : "No devices found") : $"No devices match '{BtUi.Filters[parent.FIdx]}'");
        }
        if (now >= nextFrame) { nextFrame = now + 1.0 / 12; return true; }
        return false;
    }

    void RenderRow(R r, (BtDevice D, double? Dist, bool Guessed) item, bool pressed)
    {
        var (d, dist, _) = item;
        bool stale = BtDevice.Now() - d.Last > BtUi.Stale;
        Ui.C.Card(r, 7, pressed ? T.PANEL2 : T.PANEL);
        var kind = BtUi.BlipKind(d);
        BtUi.DrawBlip(kind, r.X + 11, r.Y + 11, 4, stale ? T.FAINT : BtUi.BlipColour(kind), stale);
        Font f1 = T.Font(13, true), f2 = T.Font(12);
        var dtxt = dist == null ? "–" : $"~{BtUi.PlainNum(dist.Value)} m";
        var dr = Ui.C.Blit(f1, dtxt, stale ? T.DIM : T.FG, r.Right - 6, r.Y + 2, Anchor.TopRight);
        var name = d.Name != "" ? d.Name : d.Cls.Vendor != "" ? d.Cls.Vendor : d.Cls.DevType != "" ? d.Cls.DevType : d.Address;
        Ui.TextF(f1, name, stale || d.Name == "" ? T.DIM : T.FG, r.X + 22, r.Y + 2, Anchor.TopLeft, r.W - 32 - dr.W);
        var rssi = d.Rssi;
        Ui.TextF(f2, (rssi != null ? $"{rssi} dBm" : "–") + " · " + BtUi.Ago(d.Last), T.DIM, r.X + 22, r.Y + 19, Anchor.TopLeft, r.W - 50);
        Ui.SignalBars(r.Right - 22, r.Y + 19, stale ? null : rssi, 12);
    }

    void DrawLegend()
    {
        var r = legendR;
        var f = T.Font(13);
        double x = r.X + 4;
        foreach (var (kind, word) in new[] { ("tracker", "Tracker"), ("beacon", "Beacon"), ("other", "Other") })
        {
            BtUi.DrawBlip(kind, x + 4, r.Y + 9, 4, BtUi.BlipColour(kind));
            var wr = Ui.C.Blit(f, word, T.DIM, x + 12, r.Y);
            x += 12 + wr.W + 10;
        }
        Ui.Text("Distance is rough · angle is not measured", r.X + 4, r.Y + 18, 13, T.FAINT, maxW: r.W - 8);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var sc = parent.Scanner;
        var r = disc;
        double cx = r.CenterX, cy = r.CenterY, rad = r.W / 2 - 2;
        double now = BtDevice.Now();
        c.Circle(T.LOG_BG, cx, cy, rad);
        var ringCol = T.LOG_BG.Mix(Accent, 0.28);
        foreach (var m in Rings) c.Circle(ringCol, cx, cy, (int)(rad * Fraction(m)), 1);
        c.Circle(T.LOG_BG.Mix(Accent, 0.5), cx, cy, rad, 1);
        c.Line(ringCol, cx - rad, cy, cx + rad, cy);
        c.Line(ringCol, cx, cy - rad, cx, cy + rad);
        var f = T.Font(12);
        foreach (var m in Rings.Append((int)Far))
        {
            double rr = (int)(rad * Fraction(m));
            c.Blit(f, m < Far ? $"{m} m" : $"{m} m+", T.FAINT, cx + 3, cy - rr + 1);
        }
        // sweep: a soft wedge behind the leading line
        double sweep = (now - t0) % SweepS / SweepS * 360.0;
        for (int i = 6; i >= 0; i--)
        {
            double a = (sweep - i * 5) * Math.PI / 180;
            var col = T.LOG_BG.Mix(Accent, 0.55 * (1 - i / 7.0));
            c.Line(col, cx, cy, cx + rad * Math.Sin(a), cy - rad * Math.Cos(a), i == 0 ? 2 : 1);
        }
        c.Circle(Accent, cx, cy, 3);
        var blips = new List<(double X, double Y, BtDevice D, bool Stale)>();
        foreach (var (d, dist, _) in list.Items)
        {
            if (dist == null) continue;
            double target = Fraction(dist);
            double cur = disp.GetValueOrDefault(d.Address, target);
            cur += (target - cur) * 0.2;
            disp[d.Address] = cur;
            double ang = Bearing(d.Address), a = ang * Math.PI / 180;
            double x = cx + rad * cur * Math.Sin(a), y = cy - rad * cur * Math.Cos(a);
            bool stale = now - d.Last > BtUi.Stale;
            var kind = BtUi.BlipKind(d);
            double since = ((sweep - ang) % 360.0 + 360.0) % 360.0 / 360.0;   // 0 just swept .. 1 about to be
            double glow = since < 0.05 ? 1.0 : Math.Max(0.55, 1.0 - since * 0.6);
            var rssi = SmoothedRssi(d, now);
            double size = 3 + (rssi == null ? 0 : Math.Max(0, Math.Min(3, (rssi.Value + 95) / 15)));
            if (stale) BtUi.DrawBlip(kind, x, y, size, T.FAINT, true);
            else
            {
                if (since < 0.08) c.Circle(BtUi.BlipColour(kind).WithAlpha(0.25), x, y, size + 4);
                BtUi.DrawBlip(kind, x, y, size, T.LOG_BG.Mix(BtUi.BlipColour(kind), glow));
            }
            blips.Add((x, y, d, stale));
        }
        radar.Blips = blips.Select(b => (b.X, b.Y, b.D)).ToList();
        if (labels)
        {
            var fl = T.Font(12);
            var placed = new List<R>();
            foreach (var (x, y, d, _) in blips.Where(b => !b.Stale).OrderBy(b => (b.X - cx) * (b.X - cx) + (b.Y - cy) * (b.Y - cy)).Take(6))
            {
                var name = d.Name != "" ? d.Name : d.Cls.Vendor;
                if (name == "") continue;
                name = Ui.Ellipsize(fl, name, rad * 0.7);
                var (tw, th) = fl.Size(name);
                var lr = new R((int)(x + 8), (int)(y - th / 2.0), tw, th);
                if (lr.Right > r.Right - 2) lr = new R((int)(x - 8 - tw), lr.Y, tw, th);
                if (placed.Any(p => p.Collide(lr))) continue;
                placed.Add(lr);
                c.Blit(fl, name, T.DIM, lr.X, lr.Y);
            }
        }
        if (sc?.Error != null) Ui.Text("Bluetooth unavailable", r.X + 4, r.Bottom - 18, 13, T.BAD, true);
        else if (sc != null)
        {
            int n = blips.Count(b => !b.Stale);
            Ui.Text($"{(sc.IsAlive ? "Scanning" : "Stopped")} · {n} live", r.X + 4, r.Bottom - 18, 13, sc.IsAlive ? T.ACCENT : T.DIM, true);
        }
        DrawLegend();
    }
}

/// <summary>
/// Hot/cold hunting for one device: a quick-reacting meter, a trend against the last few seconds and a
/// pulse that quickens as the signal strengthens. Works with a directional antenna too.
/// </summary>
public sealed class BtFindScreen : Screen
{
    const double Fast = 2.0, Slow = 8.0, TrendDb = 3, FindStale = 5, GraphS = 60, DefaultTx1m = -59;
    readonly BluetoothScreen parent;
    readonly string addr;
    R graphR, meterR, pulseR, infoR;
    double? peak;
    double phase, lastT = BtDevice.Now(), nextFrame;

    public BtFindScreen(App app, BluetoothScreen parent, string address) : base(app)
    {
        this.parent = parent; addr = address;
        var dev = parent.Scanner?.Get(address);
        Title = "Find " + (dev != null && dev.Name != "" ? dev.Name : address);
    }

    public override int? Fps => 15;
    public override bool KeepAwake => true;
    public override string? HeaderIcon => "radar";

    protected override void Build()
    {
        int bh = 34;
        var reset = Add(new Button(new R(M, H - M - bh, W - 2 * M, bh), "Reset peak", () => peak = null, "chip", fontSize: 14));
        graphR = new R(M, reset.Rect.Y - M - 58, W - 2 * M, 58);
        meterR = new R(M + 30, graphR.Y - M - 22, W - 2 * M - 60, 18);
        int top = Hdr + M, areaH = meterR.Y - 2 * M - top;
        if (Portrait)
        {
            int d = Math.Min(W - 2 * M, areaH - 140);
            pulseR = new R((W - d) / 2, top, d, d);
            infoR = new R(M, pulseR.Bottom + M, W - 2 * M, areaH - d - M);
        }
        else
        {
            pulseR = new R(M, top, areaH, areaH);
            infoR = new R(pulseR.Right + 2 * M, top, W - pulseR.Right - 3 * M, areaH);
        }
    }

    public override void OnEnter()
    {
        if (parent.Scanner is not { IsAlive: true }) parent.Start();
        SetFocus(addr);
    }
    public override void OnExit() => SetFocus(null);
    public override void OnResume() => SetFocus(addr);
    void SetFocus(string? a) { if (parent.Scanner != null) parent.Scanner.Focus = a; }
    BtDevice? Dev() => parent.Scanner?.Get(addr);

    static (double?, double?) Stats(List<(double T, int V)> hist, double now)
    {
        var recent = hist.Where(h => now - h.T <= Fast).Select(h => (double)h.V).ToList();
        var older = hist.Where(h => now - h.T > Fast && now - h.T <= Slow).Select(h => (double)h.V).ToList();
        double? cur = recent.Count > 0 ? recent.Average() : null;
        double? trend = cur != null && older.Count > 0 ? cur - older.Average() : null;
        return (cur, trend);
    }

    static double Strength(double? rssi) => rssi == null ? 0 : Math.Max(0, Math.Min(1, (rssi.Value + 95) / 60));
    static Rgb StrengthColour(double? rssi) => rssi >= -65 ? T.GOOD : rssi >= -78 ? T.WARN : T.BAD;
    static double PulsePeriod(double? rssi) => 1.6 - 1.3 * Strength(rssi);

    public override bool Update()
    {
        var sc = parent.Scanner;
        if (sc != null && sc.Focus != addr) sc.Focus = addr;   // scanner restarted underneath us
        double now = BtDevice.Now();
        var d = Dev();
        if (d != null && now - d.Last <= FindStale)
        {
            List<(double, int)> h;
            lock (sc!.Gate) h = d.RssiHist.ToList();
            var (cur, _) = Stats(h, now);
            if (cur != null) peak = peak == null ? cur : Math.Max(peak.Value, cur.Value);
        }
        if (now >= nextFrame) { nextFrame = now + 1.0 / 15; return true; }
        return false;
    }

    public override void DrawBody()
    {
        double now = BtDevice.Now();
        var d = Dev();
        var sc = parent.Scanner;
        List<(double T, int V)> hist = new();
        if (d != null && sc != null) lock (sc.Gate) hist = d.RssiHist.ToList();
        bool stale = d == null || now - d.Last > FindStale;
        var (cur, trend) = Stats(hist, now);
        if (cur == null && d != null) cur = d.Rssi;
        DrawPulse(cur, stale, now);
        DrawInfo(d, sc, cur, trend, stale);
        DrawMeter(stale ? null : cur);
        DrawGraph(hist, now);
    }

    void DrawPulse(double? cur, bool stale, double now)
    {
        var c = Ui.C;
        var r = pulseR;
        double cx = r.CenterX, cy = r.CenterY, rad = r.W / 2 - 2;
        c.Circle(T.LOG_BG, cx, cy, rad);
        double inner = rad * 0.45;
        int num = (int)Math.Max(22, Math.Min(40, inner * 0.8));
        if (stale || cur == null)
        {
            c.Circle(T.PANEL2, cx, cy, inner);
            Ui.Text("–", cx, cy - 6, num, T.FAINT, true, anchor: Anchor.Center);
            Ui.Text("dBm", cx, cy + num / 2 + 2, 12, T.FAINT, anchor: Anchor.Center);
            lastT = now;
            return;
        }
        var col = StrengthColour(cur);
        // phase advances at a rate set by signal strength, so speed changes are smooth
        phase = (phase + (now - lastT) / PulsePeriod(cur)) % 1.0;
        lastT = now;
        foreach (var k in new[] { 0.0, 0.5 })
        {
            double p = (phase + k) % 1.0;
            c.Circle(col.WithAlpha(0.85 * (1 - p)), cx, cy, inner + (rad - inner) * p, 3);
        }
        c.Circle(T.LOG_BG.Mix(col, 0.35), cx, cy, inner);
        c.Circle(col, cx, cy, inner, 2);
        Ui.Text($"{cur:0}", cx, cy - 6, num, T.FG, true, anchor: Anchor.Center);
        Ui.Text("dBm", cx, cy + num / 2 + 2, 12, T.DIM, anchor: Anchor.Center);
    }

    void DrawInfo(BtDevice? d, BtScanner? sc, double? cur, double? trend, bool stale)
    {
        var r = infoR;
        double x = r.X + 4, y = r.Y + 4;
        if (sc?.Error != null)
        {
            Ui.Text("Bluetooth unavailable", x, y, 18, T.BAD, true, maxW: r.W - 8);
            Ui.Text(sc.Error, x, y + 26, 13, T.DIM, maxW: r.W - 8);
            return;
        }
        if (d == null) { Ui.Text("Waiting for the device…", x, y, 18, T.DIM, true, maxW: r.W - 8); return; }
        if (stale)
        {
            Ui.Text($"Not heard for {BtUi.Ago(d.Last)}", x, y, 20, T.WARN, true, maxW: r.W - 8);
            Ui.Text("Move around, or it may have", x, y + 28, 13, T.DIM, maxW: r.W - 8);
            Ui.Text("stopped advertising", x, y + 45, 13, T.DIM, maxW: r.W - 8);
            return;
        }
        var (kind, label) = trend == null ? ((string?)null, "Listening…") : trend >= TrendDb ? ("warmer", "Warmer") : trend <= -TrendDb ? ("colder", "Colder") : ("steady", "Steady");
        var col = kind switch { "warmer" => T.GOOD, "colder" => T.BAD, "steady" => T.FG, _ => T.DIM };
        double ax = x;
        if (kind is "warmer" or "colder")   // arrow as a shape, so it never relies on colour
        {
            double h = 18, tx = x + 9, ty = y + 20;
            var pts = kind == "warmer" ? new[] { (tx, ty - h / 2), (tx + 9, ty + h / 2), (tx - 9, ty + h / 2) } : new[] { (tx, ty + h / 2), (tx + 9, ty - h / 2), (tx - 9, ty - h / 2) };
            Ui.C.Polygon(col, pts);
            ax = x + 24;
        }
        Ui.Text(label, ax, y, 30, col, true);
        y += 44;
        var lines = new List<(string, Rgb)>();
        if (trend != null) lines.Add(($"{trend:+0;-0;+0} dB on the last few seconds", T.DIM));
        if (cur != null && Bt.Distance(cur, Bt.TxAt1m(d.Props, d.Cls) is double tx1 && tx1 != 0 ? tx1 : DefaultTx1m) is double dist) lines.Add(($"About {BtUi.PlainNum(dist)} m away (rough)", T.FG));
        if (peak != null) lines.Add(($"Peak {peak:0} dBm", T.FG));
        var ago = BtUi.Ago(d.Last);
        lines.Add(($"Heard {ago}" + (ago == "now" ? "" : " ago"), T.DIM));
        foreach (var (line, c) in lines)
        {
            if (y + 17 > r.Bottom) break;
            bool strong = c.Equals(T.FG);
            Ui.Text(line, x, y, strong ? 15 : 13, c, strong, maxW: r.W - 8);
            y += 21;
        }
    }

    void DrawMeter(double? cur)
    {
        var c = Ui.C;
        var r = meterR;
        Ui.Text("Far", r.X - 4, r.CenterY, 12, T.FAINT, anchor: Anchor.MidRight);
        Ui.Text("Near", r.Right + 4, r.CenterY, 12, T.FAINT, anchor: Anchor.MidLeft);
        c.Rect(T.LOG_BG, r, 0, 5);
        if (cur != null)
        {
            int w = (int)(r.W * Strength(cur));
            if (w > 2) c.Rect(StrengthColour(cur), new R(r.X, r.Y, w, r.H), 0, 5);
        }
        if (peak != null)
        {
            double px = r.X + (int)(r.W * Strength(peak));
            c.Line(T.FG, px, r.Y - 3, px, r.Bottom + 2, 2);
        }
    }

    void DrawGraph(List<(double T, int V)> hist, double now)
    {
        var c = Ui.C;
        var g = graphR;
        c.Rect(T.LOG_BG, g, 0, 5);
        Ui.Text($"Last {GraphS:0} s", g.X + 4, g.Y + 2, 12, T.FAINT);
        const double lo = -100, hi = -30;
        var pts = hist.Where(h => now - h.T <= GraphS)
            .Select(h => (g.Right - 3 - (now - h.T) / GraphS * (g.W - 6), g.Bottom - 3 - (Math.Max(lo, Math.Min(hi, h.V)) - lo) / (hi - lo) * (g.H - 6))).ToList();
        if (pts.Count > 1) c.Lines(Accent, false, pts, 2);
        if (peak != null)
        {
            double py = g.Bottom - 3 - (Math.Max(lo, Math.Min(hi, peak.Value)) - lo) / (hi - lo) * (g.H - 6);
            for (int xx = g.X + 4; xx < g.Right - 4; xx += 8) c.Line(T.FAINT, xx, py, xx + 3, py);
        }
    }
}
