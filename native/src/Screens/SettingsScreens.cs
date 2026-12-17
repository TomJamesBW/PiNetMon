using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Platform;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class SettingsScreen : Screen
{
    static readonly string[] Countries = { "GB", "IE", "ES", "PT", "FR", "DE", "NL", "BE", "IT", "US" };
    readonly Dictionary<string, Button> btns = new();
    readonly Dictionary<string, double> armed = new();
    List<BtAdapter>? btCache;

    public SettingsScreen(App app) : base(app) { Title = "Settings"; }

    protected override void Build()
    {
        int m = 6;
        var p = App.Profile;
        var specs = new List<(string Key, string Label, Action Fn, string Icon)>
        {
            ("name", "Device name", EditName, "keyboard"), ("iface", "Interface", OpenInterfaces, "interfaces"), ("country", "Wi-Fi country", CycleCountry, "wifi"),
            ("bt", "Bluetooth adapter", CycleBt, "bluetooth"), ("saver", "Screensaver", CycleSaver, "blink"), ("iperf", "iperf3 server", EditIperf, "speed"),
            ("cal", "Calibrate touch", () => App.Push(new CalibrateScreen(App)), "calibrate"), ("rot", "Rotate screen", () => App.Push(new RotateScreen(App)), "rotate"),
            ("sys", "System info", SysInfo, "settings"), ("power", "Battery", SysInfo, "bolt"), ("restart", "Restart app", () => App.Quit(3), "refresh"),
            ("shell", "Console", () => App.Push(new PowerScreen(App, "shell")), "terminal"),
            ("reboot", "Reboot", () => Confirm("reboot"), "power"), ("halt", "Shut down", () => Confirm("halt"), "power"),
        };
        // Capacitive, fixed-orientation hardware has nothing to calibrate or rotate; it reports its supply state instead.
        var hidden = new HashSet<string>();
        if (!p.Calibrate) hidden.Add("cal");
        if (!p.Rotate) hidden.Add("rot");
        if (!p.SupplyMonitor) hidden.Add("power");
        // The console needs something to type with: always on keyboard units (PocketTerm35), elsewhere only while one is plugged in.
        if (!p.Keyboard && !Keys.Present()) hidden.Add("shell");
        specs = specs.Where(s => !hidden.Contains(s.Key)).ToList();
        int cols = Portrait ? 2 : 3, rows = (specs.Count + cols - 1) / cols, top = Hdr + m;
        double bw = (W - m * (cols + 1)) / (double)cols, bh = (H - top - m * rows) / (double)rows;
        for (int i = 0; i < specs.Count; i++)
        {
            int c = i % cols, r = i / cols;
            double w = i == specs.Count - 1 ? W - m - (m + c * (bw + m)) : bw;   // last tile fills the rest of its row
            var (key, label, fn, icon) = specs[i];
            btns[key] = Add(new Button(new R((int)(m + c * (bw + m)), (int)(top + r * (bh + m)), (int)w, (int)bh), label, fn,
                key is "reboot" or "halt" ? "danger" : "normal", sub: " ", fontSize: 15) { Icon = icon, Align = "left" });
        }
        Refresh();
    }

    void Refresh()
    {
        var b = btns;
        var name = Cfg.Str("device_name");
        b["name"].Sub = name != "" ? name : "not set";
        b["iface"].Sub = Cfg.Str("interface", "auto") == "auto" ? $"Auto ({Iface})" : Iface;
        b["country"].Sub = Cfg.Str("wifi_country", "GB");
        b["bt"].Sub = BtLabel();
        int mins = Cfg.Int("screensaver_minutes", 0);
        b["saver"].Sub = mins > 0 ? $"after {mins} min" : "off";
        var srv = Cfg.Str("iperf_server");
        b["iperf"].Sub = srv != "" ? $"{srv}:{Cfg.Int("iperf_port", 5201)}" : "not set";
        if (b.TryGetValue("cal", out var cal)) cal.Sub = Cfg.Get("calibration") != null ? "saved" : "not calibrated";
        if (b.TryGetValue("rot", out var rot))
        {
            var rotation = Cfg.Str("rotation", "0");
            rot.Sub = rotation == "portrait" ? "Portrait (auto)" : rotation == "landscape" ? "Landscape (auto)" : $"{(Portrait ? "Portrait" : "Landscape")} · {rotation}°";
        }
        if (b.TryGetValue("power", out var pw)) pw.Sub = SupplySummary(Supply.Read());
        b["sys"].Sub = "temp, power, versions";
        b["restart"].Sub = "reload PiNetMon";
        if (b.TryGetValue("shell", out var sh)) sh.Sub = "bash · exit returns";
        foreach (var k in new[] { "reboot", "halt" })
        {
            bool isArmed = armed.GetValueOrDefault(k) > App.Now();
            b[k].Sub = isArmed ? "tap again to confirm" : k == "reboot" ? "restart Pi" : "safe power-off";
        }
    }

    public override void OnResume() => Refresh();

    public override bool Update()
    {
        var expired = armed.Where(kv => kv.Value <= App.Now()).Select(kv => kv.Key).ToList();
        if (expired.Count == 0) return false;
        foreach (var k in expired) armed.Remove(k);
        Refresh();
        return true;
    }

    void CycleCountry()
    {
        var cur = Cfg.Str("wifi_country");
        var nxt = Countries.Contains(cur) ? Countries[(Array.IndexOf(Countries, cur) + 1) % Countries.Length] : Countries[0];
        Cfg.Set("wifi_country", nxt);
        N.Sh(new[] { "iw", "reg", "set", nxt }, 5);
        Refresh();
    }

    void CycleSaver()
    {
        int[] opts = { 5, 10, 30, 0 };
        int cur = Cfg.Int("screensaver_minutes", 0);
        Cfg.Set("screensaver_minutes", opts.Contains(cur) ? opts[(Array.IndexOf(opts, cur) + 1) % opts.Length] : 5);
        Refresh();
    }

    string BtLabel()
    {
        var pref = Cfg.Str("bt_adapter", "auto");
        btCache ??= Bt.ListAdapters();
        var (chosen, _) = Bt.ChooseAdapter(btCache, pref);
        if (chosen == null) return pref == "auto" ? "Auto (none found)" : pref;
        return (pref == "auto" ? "Auto: " : "") + chosen.Label;
    }

    void CycleBt()
    {
        btCache = Bt.ListAdapters();
        var opts = new List<string> { "auto" }.Concat(btCache.Select(a => a.Address)).ToList();
        var cur = Cfg.Str("bt_adapter", "auto");
        Cfg.Set("bt_adapter", opts.Contains(cur) ? opts[(opts.IndexOf(cur) + 1) % opts.Count] : "auto");
        Refresh();
    }

    void EditName() => Keyboard("Device name (blank = default)", Cfg.Str("device_name"), v =>
    {
        var n = string.Join(' ', v.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        Cfg.Set("device_name", n[..Math.Min(80, n.Length)]);
        Refresh();
    }, allowEmpty: true);

    void EditIperf() => Keyboard("iperf3 server (host[:port])", Cfg.Str("iperf_server"), v =>
    {
        var parts = v.Split(':');
        if (parts.Length == 2 && int.TryParse(parts[1], out var port) && port is >= 1 and <= 65535) { v = parts[0]; Cfg.Set("iperf_port", port); }
        Cfg.Set("iperf_server", v);
        Refresh();
    });

    void SysInfo() => App.Push(new SystemScreen(App));

    void Confirm(string what)
    {
        if (armed.GetValueOrDefault(what) > App.Now()) App.Push(new PowerScreen(App, what));
        else { armed[what] = App.Now() + 3; Refresh(); }
    }

    /// <summary>One line for the supply state; the PocketTerm35 battery has LEDs, not a gauge.</summary>
    public static string SupplySummary(Dictionary<string, object> state)
    {
        if (state.Count == 0) return "not reported";
        if (state.GetValueOrDefault("now") is true) return "low - charge the battery";
        if (state.GetValueOrDefault("seen") is true) return "OK · was low earlier";
        return "OK · see the battery LEDs";
    }
}

public sealed class SystemScreen : Screen
{
    static readonly Dictionary<int, string> ThrottleBits = new()
    {
        [0] = "under-voltage NOW", [1] = "freq capped NOW", [2] = "throttled NOW", [3] = "soft temp limit NOW",
        [16] = "under-voltage occurred", [17] = "freq capping occurred", [18] = "throttling occurred", [19] = "soft temp limit occurred",
    };
    LogView log = null!;
    double next;

    public SystemScreen(App app) : base(app) { Title = "System"; }
    public override string? HeaderIcon => "settings";

    protected override void Build() => log = Add(new LogView(new R(M, Hdr + M, W - 2 * M, H - Hdr - 2 * M), 12, 14));

    public override bool Update()
    {
        if (App.Now() < next) return false;
        next = App.Now() + 3;
        log.SetLines(Collect());
        return true;
    }

    List<(string, Rgb?)> Collect()
    {
        var L = new List<(string, Rgb?)>();
        void Kv(string k, string v, Rgb? c = null) => L.Add(($"{k,-13} {v}", c));
        var osName = "?";
        foreach (var line in N.ReadF("/etc/os-release").Split('\n'))
            if (line.StartsWith("PRETTY_NAME=")) osName = line.Split('=', 2)[1].Trim('"');
        Kv("Hostname", Environment.MachineName);
        var model = N.ReadF("/proc/device-tree/model").TrimEnd('\0');
        Kv("Model", model != "" ? model : "?");
        Kv("OS", osName);
        Kv("Kernel", N.ReadF("/proc/sys/kernel/osrelease").Trim());
        double up = double.TryParse(N.ReadF("/proc/uptime", "0").Split(' ')[0], System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var u) ? u : 0;
        Kv("Uptime", $"{(int)(up / 86400)}d {(int)(up % 86400 / 3600)}h {(int)(up % 3600 / 60)}m");
        if (int.TryParse(N.ReadF("/sys/class/thermal/thermal_zone0/temp"), out var tm)) { double t = tm / 1000.0; Kv("CPU temp", $"{t:0.0} °C", t > 70 ? T.WARN : null); }
        Kv("Load", string.Join(" ", N.ReadF("/proc/loadavg").Split(' ').Take(3)));
        var mem = new Dictionary<string, long>();
        foreach (var line in N.ReadF("/proc/meminfo").Split('\n'))
        {
            var parts = line.Split(':', 2);
            if (parts.Length == 2 && long.TryParse(parts[1].Trim().Split(' ')[0], out var v)) mem[parts[0]] = v;
        }
        if (mem.GetValueOrDefault("MemTotal") > 0) Kv("Memory", $"{(mem["MemTotal"] - mem.GetValueOrDefault("MemAvailable")) / 1024} / {mem["MemTotal"] / 1024} MB used");
        try
        {
            var di = new DriveInfo("/");
            Kv("Disk /", $"{(di.TotalSize - di.AvailableFreeSpace) >> 20} / {di.TotalSize >> 20} MB used");
        }
        catch { }
        if (App.Profile.SupplyMonitor)
        {
            var state = Supply.Read();
            Kv("Battery", SettingsScreen.SupplySummary(state), state.GetValueOrDefault("now") is true ? T.BAD : state.GetValueOrDefault("seen") is true ? T.WARN : state.Count > 0 ? T.GOOD : T.DIM);
            Kv("", "Charge level: the four LEDs beside the screen", T.DIM);
        }
        if (N.Have("vcgencmd"))
        {
            var (_, o) = N.Sh(new[] { "vcgencmd", "get_throttled" }, 3);
            var parts = o.Trim().Split('=');
            if (parts.Length > 1 && int.TryParse(parts[1].Replace("0x", ""), System.Globalization.NumberStyles.HexNumber, null, out var val))
            {
                var flags = ThrottleBits.Where(kv => (val & (1 << kv.Key)) != 0).Select(kv => kv.Value).ToList();
                Kv("Power", flags.Count == 0 ? "OK" : string.Join(", ", flags), flags.Count == 0 ? T.GOOD : T.BAD);
            }
        }
        L.Add(("", null));
        L.Add(("── Interfaces ──", T.HEAD));
        foreach (var d in N.ListIfaces())
        {
            var li = N.Link(d.Name);
            var ip = N.Ipv4Cidr(d.Name);
            Kv(d.Name, $"{d.Label} · {(li.Oper != "" ? li.Oper : "?")} {(li.Speed is int s && s > 0 ? $"{s}M" : "")} {(ip != "" ? ip : "-")}", li.Carrier ? T.GOOD : T.DIM);
            if (d.Product != "" || d.Driver != "") Kv("", $"{d.Product} [{d.Driver}]".Trim(), T.DIM);
        }
        var bts = Bt.ListAdapters();
        if (bts.Count > 0)
        {
            L.Add(("", null));
            L.Add(("── Bluetooth ──", T.HEAD));
            foreach (var a in bts) Kv(a.Hci, $"{a.Label.Split(' ')[0]} · {a.Address} · {(a.Powered ? "on" : "off")}", a.Powered ? T.GOOD : T.DIM);
        }
        L.Add(("", null));
        L.Add(("── PiNetMon ──", T.HEAD));
        Kv("Version", App.Version + " (native)");
        Kv("Runtime", $".NET {Environment.Version} · {System.Runtime.InteropServices.RuntimeInformation.ProcessArchitecture}");
        Kv("Device", App.Profile.Label);
        Kv("Display", App.Display?.Describe() ?? "offscreen");
        Kv("Canvas", $"{App.Canvas.PixelWidth}×{App.Canvas.PixelHeight} px · {W}×{H} design · ×{App.Canvas.Scale:0.##}");
        Kv("Touch", App.TouchInput?.Describe() ?? "none");
        if (App.Profile.Keyboard) Kv("Keyboard", App.KeyInput?.Describe() ?? "none");
        Kv("Config", Cfg.Path);
        Kv("Internet test", "Cloudflare (built in)");
        Kv("Ookla CLI", OoklaTask.OoklaAvailable() ? "installed" : "not installed (optional)", T.DIM);
        var missing = new[] { "ping", "arping", "curl", "traceroute", "dig", "iperf3", "ethtool", "lldpcli", "nmcli", "iw", "tcpdump", "smbd" }.Where(t => !N.Have(t)).ToList();
        Kv("Missing", missing.Count > 0 ? string.Join(", ", missing) : "nothing", missing.Count > 0 ? T.WARN : T.GOOD);
        return L;
    }
}
