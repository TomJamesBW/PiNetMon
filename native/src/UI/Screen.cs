using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Platform;

namespace PiNetMon.UI;

public abstract class Screen
{
    public readonly App App;
    public Config Cfg => App.Cfg;
    public int W => App.W;
    public int H => App.H;
    public int Hdr => App.HdrH;
    public int M = 4;
    public bool Portrait => H > W;
    public readonly List<Widget> Widgets = new();
    public Widget? Captured;
    public Rgb Accent;
    public virtual bool Back => true;
    public string Title = "";
    public Button? BackButton;
    public bool Built;
    public virtual int? Fps => null;
    public virtual bool KeepAwake => false;
    public bool HdrTap;
    // D-pad focus memory (see Focus).
    public object? FocusKey;
    public R? FocusRect;

    static readonly Dictionary<string, string> Category = new()
    {
        ["AutoTestScreen"] = "link", ["AutoTestResultsScreen"] = "link", ["ProfileImportScreen"] = "link", ["PortInfoScreen"] = "link",
        ["CableScreen"] = "link", ["DhcpScreen"] = "link", ["DuplicateScreen"] = "link", ["ConnectivityScreen"] = "link", ["BlinkScreen"] = "link",
        ["PingScreen"] = "tests", ["TraceScreen"] = "tests", ["DnsScreen"] = "tests", ["SpeedScreen"] = "tests", ["MtuScreen"] = "tests", ["PortSpoofScreen"] = "tests",
        ["NetScanScreen"] = "discover", ["PortScanScreen"] = "discover", ["CaptureScreen"] = "discover", ["CaptureResultsScreen"] = "discover",
        ["CaptureFilesScreen"] = "discover", ["HostDetailScreen"] = "discover",
        ["WolScreen"] = "device", ["WifiScreen"] = "discover", ["WifiDetailScreen"] = "discover", ["ChannelScreen"] = "discover",
        ["BluetoothScreen"] = "discover", ["BtRadarScreen"] = "discover", ["BtFindScreen"] = "discover", ["BtDetailScreen"] = "discover",
        ["HeatmapSetupScreen"] = "discover", ["SurveyScreen"] = "discover", ["SurveyPointScreen"] = "discover",
        ["NtpScreen"] = "cloud", ["NatScreen"] = "cloud", ["M365Screen"] = "cloud",
        ["MerakiScreen"] = "cloud", ["ProxyScreen"] = "cloud", ["EgressScreen"] = "cloud", ["SnmpScreen"] = "discover",
        ["InterfaceScreen"] = "device", ["SettingsScreen"] = "device", ["UpdateScreen"] = "device", ["RotateScreen"] = "device",
        ["IpConfigScreen"] = "device", ["UsbPrepScreen"] = "device", ["SmbShareScreen"] = "device",
    };

    static readonly Dictionary<string, string> IconFor = new()
    {
        ["AutoTestScreen"] = "autotest", ["AutoTestResultsScreen"] = "autotest", ["ProfileImportScreen"] = "autotest",
        ["PortInfoScreen"] = "portinfo", ["CableScreen"] = "cable", ["DhcpScreen"] = "dhcp", ["DuplicateScreen"] = "dupip",
        ["ConnectivityScreen"] = "connectivity", ["BlinkScreen"] = "blink", ["PingScreen"] = "ping", ["TraceScreen"] = "trace",
        ["DnsScreen"] = "dns", ["SpeedScreen"] = "speed", ["MtuScreen"] = "mtu", ["PortSpoofScreen"] = "portspoof", ["NetScanScreen"] = "netscan", ["HostDetailScreen"] = "netscan",
        ["PortScanScreen"] = "portscan", ["CaptureScreen"] = "capture", ["CaptureResultsScreen"] = "capture", ["CaptureFilesScreen"] = "file",
        ["WolScreen"] = "wol", ["WifiScreen"] = "wifi", ["WifiDetailScreen"] = "wifi", ["ChannelScreen"] = "wifi",
        ["BluetoothScreen"] = "bluetooth", ["BtRadarScreen"] = "radar", ["BtFindScreen"] = "radar", ["BtDetailScreen"] = "bluetooth",
        ["HeatmapSetupScreen"] = "survey", ["SurveyScreen"] = "survey", ["SurveyPointScreen"] = "survey",
        ["NtpScreen"] = "ntp", ["NatScreen"] = "nat", ["M365Screen"] = "m365",
        ["MerakiScreen"] = "meraki", ["ProxyScreen"] = "proxy", ["EgressScreen"] = "egress", ["SnmpScreen"] = "snmp", ["InterfaceScreen"] = "interfaces",
        ["SettingsScreen"] = "settings", ["UpdateScreen"] = "update", ["RotateScreen"] = "rotate", ["IpConfigScreen"] = "ip",
        ["UsbPrepScreen"] = "usb", ["SmbShareScreen"] = "smb", ["KeyboardScreen"] = "keyboard", ["CalibrateScreen"] = "calibrate",
        ["PowerScreen"] = "power", ["ResultDetailScreen"] = "file",
    };

    public virtual string? HeaderIcon => IconFor.GetValueOrDefault(GetType().Name);

    protected Screen(App app)
    {
        App = app;
        var name = GetType().Name;
        if (Category.TryGetValue(name, out var cat)) Accent = T.CATEGORIES[cat];
        else Accent = app.Stack.Count > 0 ? app.Stack[^1].Accent : T.CAT;
    }

    /// <summary>Creates the controls (called once, before the screen is first shown).</summary>
    public void EnsureBuilt()
    {
        if (Built) return;
        Built = true;
        if (Back) BackButton = Add(new Button(new R(4, 3, 40, Hdr - 6), "‹ Back", GoBack, "back", fontSize: 14));
        Build();
    }

    protected virtual void Build() { }
    public virtual void OnEnter() { }
    public virtual void OnExit() { }
    public virtual void OnResume() { }
    /// <summary>Return true if the screen needs redrawing.</summary>
    public virtual bool Update() => false;
    public virtual void GoBack() => App.Pop();

    public T Add<T>(T w) where T : Widget { Widgets.Add(w); return w; }

    public string Iface => App.Iface;

    public void OpenInterfaces()
    {
        if (this is not Screens.InterfaceScreen) App.Push(new Screens.InterfaceScreen(App));
    }

    public void Keyboard(string title, string value, Action<string> onDone, bool allowEmpty = false, bool secret = false) =>
        App.Push(new Screens.KeyboardScreen(App, title, value, onDone, allowEmpty, secret));

    /// <summary>Custom D-pad targets; null uses the widgets.</summary>
    public virtual List<Focus.Target>? FocusTargets() => null;
    /// <summary>Keyboard handler; return true when the key was used.</summary>
    public virtual bool KeyInput(Ev ev) => false;
    /// <summary>L/R / PgUp/PgDn; return true when handled.</summary>
    public virtual bool Scroll(int delta) => false;

    public virtual void TouchEv(Ev ev)
    {
        if (ev.Kind == "down")
        {
            Captured = null;
            for (int i = Widgets.Count - 1; i >= 0; i--)
            {
                var w = Widgets[i];
                if (w.Visible && w.Touch(TK.Down, ev.X, ev.Y)) { Captured = w; break; }
            }
            if (Captured == null && ev.Y < Hdr && ev.X > W * 0.45) HdrTap = true;   // status area opens the interface picker
            return;
        }
        if (ev.Kind == "up" && HdrTap)
        {
            HdrTap = false;
            if (ev.Y < Hdr + 10 && ev.X > W * 0.4) OpenInterfaces();
            return;
        }
        if (Captured != null)
        {
            var w = Captured;
            if (ev.Kind == "up") Captured = null;
            w.Touch(ev.Kind == "move" ? TK.Move : TK.Up, ev.X, ev.Y);
        }
    }

    public virtual void Draw()
    {
        var c = Ui.C;
        T.SetAccent(Accent);
        c.Fill(T.BG);
        DrawHeader();
        DrawBody();
        foreach (var w in Widgets) if (w.Visible) w.Draw();
        DrawOverlay();
    }

    public virtual void DrawBody() { }
    /// <summary>Drawn after the widgets (badges over a list or log).</summary>
    public virtual void DrawOverlay() { }

    /// <summary>Status pill (dot + interface + IP), right-aligned at `right`. Returns its left edge.</summary>
    public int DrawStatusPill(int right, int cy, int maxW, bool @long = false)
    {
        var c = Ui.C;
        var (colour, full) = App.StatusText(!@long);
        var f = T.Font(11);
        var txt = c.Ellipsize(f, full, maxW - 26);
        int tw = f.Size(txt).W;
        var pill = new R(right - tw - 26, cy - 12, tw + 26, 24);
        c.Card(pill, 12, T.PANEL);
        c.Circle(colour.WithAlpha(0.25), pill.X + 12, cy, 6.5);
        c.Circle(colour, pill.X + 12, cy, 3.5);
        var r = c.Blit(f, txt, T.DIM.Mix(T.FG, 0.3), pill.X + 21, cy, Anchor.MidLeft);
        if (txt != full) Ui.RegisterOverflow(r, full);
        return pill.X;
    }

    public static R DrawSupplyPill(int right, int cy, string warning)
    {
        var c = Ui.C;
        var f = T.Font(10, true);
        int w = f.Size(warning).W + 26, h = Math.Max(f.Height + 2, 20);
        var r = new R(right - w, cy - h / 2, w, h);
        c.Rect(T.WARN, r, 0, h / 2.0);
        Icons.Draw(c, "bolt", r.X + 4, r.CenterY - 7, 14, 14, T.INK_ON_ACCENT);
        c.Blit(f, warning, T.INK_ON_ACCENT, r.X + 19, r.CenterY, Anchor.MidLeft);
        return r;
    }

    public virtual void DrawHeader()
    {
        var c = Ui.C;
        int cy = Hdr / 2;
        c.Rect(T.HEADER, new R(0, 0, W, Hdr));
        int right = W - 6;
        var supply = App.SupplyWarning();
        if (supply != "") right = DrawSupplyPill(right, cy, supply).X - 6;
        int statusW = Portrait ? 130 : 178;
        int pillX = DrawStatusPill(right, cy, statusW);
        int x0 = Back ? 48 : 12;
        if (HeaderIcon is string icon && Icons.Has(icon))
        {
            Icons.Draw(c, icon, x0, cy - 9, 18, 18, Accent, 2.2);
            x0 += 26;
        }
        else
        {
            c.Wire(new R(x0, cy - 4, 18, 8), Accent, 2);
            x0 += 26;
        }
        int width = Math.Max(20, pillX - 10 - x0);
        var ft = Ui.FitFont(Title, width, 16, true, 11);
        var shown = c.Ellipsize(ft, Title, width);
        var tr = c.Blit(new Font(ft.Px * 1.06, FontFace.Bold), shown, T.FG, x0, cy, Anchor.MidLeft);
        if (shown != Title) Ui.RegisterOverflow(tr, Title);
    }
}
