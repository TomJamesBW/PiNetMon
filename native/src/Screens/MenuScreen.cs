using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class ResultDetailScreen : Screen
{
    readonly Card item;
    public ResultDetailScreen(App app, Card item) : base(app) { this.item = item; }

    protected override void Build()
    {
        Title = Ui.NiceTitle(item.Title);
        var log = Add(new PagedLogView(new R(8, Hdr + 8, W - 16, H - Hdr - 16), 13) { Follow = false });
        var value = item.Value != "" ? item.Value : string.Join(" → ", item.Nodes ?? Array.Empty<string>());
        log.Append(value, item.Col);
        log.Append("");
        log.Append(item.Detail, T.FG);
        if (item.Expected != null) log.Append("Expected: " + item.Expected, T.HEAD);
        if (!string.IsNullOrEmpty(item.Evidence)) { log.Append(""); log.Append("Diagnostic evidence", T.HEAD); log.Append(item.Evidence, T.FG); }
        if (item.Stages != null) log.Append(string.Join(", ", item.Stages.Select(s => s.Label)), T.DIM);
    }
}

public sealed record ToolSpec(string Name, string Subtitle, string Icon, Func<App, Screen> Create);
public sealed record Category(string Name, string Caption, Rgb Colour, ToolSpec[] Tools);

/// <summary>Instant, fixed-page navigation: category rail + 2x3 tool tiles.</summary>
public sealed class MenuScreen : Screen
{
    public override bool Back => false;
    public Category[] Pages = Array.Empty<Category>();
    public int Tab;
    readonly List<Widget> tiles = new();
    readonly List<TabButton> tabs = new();
    static readonly Dictionary<string, string> Short = new() { ["Discover"] = "Scan" };

    public MenuScreen(App app) : base(app) { Title = "PiNetMon"; }

    public static Category[] BuildPages() => new[]
    {
        new Category("Link", "Cable & connection", T.CATEGORIES["link"], new ToolSpec[]
        {
            new("AutoTest", "Run, diagnose, report", "autotest", a => new AutoTestScreen(a)),
            new("Port Info", "Switch, VLAN, PoE", "portinfo", a => new PortInfoScreen(a)),
            new("Cable Test", "Pi 4 copper diagnostics", "cable", a => new CableScreen(a)),
            new("DHCP Test", "Offers & leases", "dhcp", a => new DhcpScreen(a)),
            new("Duplicate IP", "Find address conflicts", "dupip", a => new DuplicateScreen(a)),
            new("Connectivity", "Gateway to HTTPS", "connectivity", a => new ConnectivityScreen(a)),
        }),
        new Category("Tests", "Measure the network", T.CATEGORIES["tests"], new ToolSpec[]
        {
            new("Ping", "Latency & packet loss", "ping", a => new PingScreen(a)),
            new("Traceroute", "Follow every hop", "trace", a => new TraceScreen(a)),
            new("DNS Lookup", "Resolve & compare", "dns", a => new DnsScreen(a)),
            new("Speed Test", "Internet & LAN", "speed", a => new SpeedScreen(a)),
            new("MTU / Path MTU", "Find packet size limits", "mtu", a => new MtuScreen(a)),
            new("Port Spoof", "Open & shut ports here", "portspoof", a => new PortSpoofScreen(a)),
        }),
        new Category("Cloud", "Internet services & firewalls", T.CATEGORIES["cloud"], new ToolSpec[]
        {
            new("365 / Teams", "Microsoft 365 readiness", "m365", a => new M365Screen(a)),
            new("NAT / STUN", "NAT type & UDP path", "nat", a => new NatScreen(a)),
            new("NTP Check", "Time sources & offset", "ntp", a => new NtpScreen(a)),
            new("Meraki Cloud", "Dashboard & AutoVPN", "meraki", a => new MerakiScreen(a)),
            new("Proxy / Captive", "Portals, proxies & TLS", "proxy", a => new ProxyScreen(a)),
            new("Egress Ports", "Outbound firewall rules", "egress", a => new EgressScreen(a)),
        }),
        new Category("Discover", "Explore & capture", T.CATEGORIES["discover"], new ToolSpec[]
        {
            new("Network Scan", "Find nearby devices", "netscan", a => new NetScanScreen(a)),
            new("Port Scan", "Services & certificates", "portscan", a => new PortScanScreen(a)),
            new("Capture", "Record & inspect traffic", "capture", a => new CaptureScreen(a)),
            new("Wi-Fi", "Survey & connect", "wifi", a => new WifiScreen(a)),
            new("Bluetooth", "Devices & beacons", "bluetooth", a => new BluetoothScreen(a)),
            new("SNMP", "Switch info & MAC to port", "snmp", a => new SnmpScreen(a)),
        }),
        new Category("Device", "Connect & configure", T.CATEGORIES["device"], new ToolSpec[]
        {
            new("Wake-on-LAN", "Wake a sleeping device", "wol", a => new WolScreen(a)),
            new("Interfaces", "Choose a network adapter", "interfaces", a => new InterfaceScreen(a)),
            new("Settings", "Display, system & power", "settings", a => new SettingsScreen(a)),
            new("Update", "Get the latest PiNetMon", "update", a => new UpdateScreen(a)),
            new("Make USB ready", "Set up a USB drive", "usb", a => new UsbPrepScreen(a)),
            new("Host SMB", "Share files over SMB", "smb", a => new SmbShareScreen(a)),
        }),
    };

    protected override void Build()
    {
        Pages = BuildPages();
        int top = 42, n = Pages.Length;
        var rects = new List<R>();
        if (Portrait)
        {
            int gap = 3, margin = 4, width = (W - margin * 2 - gap * (n - 1)) / n;
            for (int i = 0; i < n; i++) rects.Add(new R(margin + i * (width + gap), top, width, 44));
        }
        else
        {
            int height = (H - top - 22) / n;
            for (int i = 0; i < n; i++) rects.Add(new R(6, top + i * height, 100, height - 5));
        }
        for (int i = 0; i < n; i++)
        {
            int k = i;
            tabs.Add(Add(new TabButton(rects[i], Pages[i].Name, Pages[i].Colour, () => SelectTab(k)) { Rail = !Portrait }));
        }
        SelectTab(0);
    }

    public void SelectTab(int number)
    {
        Tab = number;
        foreach (var t in tiles) Widgets.Remove(t);
        tiles.Clear();
        var page = Pages[number];
        int cols = 2, rows = 3, gap = 6;
        int left = Portrait ? 6 : 112, top = Portrait ? 94 : 42, right = W - 6, bottom = H - 22;
        int width = (right - left - (cols - 1) * gap) / cols, height = (bottom - top - (rows - 1) * gap) / rows;
        for (int i = 0; i < page.Tools.Length; i++)
        {
            var spec = page.Tools[i];
            tiles.Add(Add(new ToolTile(new R(left + (i % cols) * (width + gap), top + (i / cols) * (height + gap), width, height), spec, page.Colour,
                () => App.Push(spec.Create(App)))));
        }
        Accent = page.Colour;
        for (int i = 0; i < tabs.Count; i++) tabs[i].Selected = i == number;
        App.Dirty = true;
    }

    public override void DrawHeader()
    {
        var c = Ui.C;
        int cy = 21;
        c.Rect(T.HEADER, new R(0, 0, W, 40));
        var nameF = T.FontPx(23, "bold");
        var nr = c.Blit(nameF, "PiNetMon", T.FG, 12, cy, Anchor.MidLeft);
        int right = W - 8;
        var supply = App.SupplyWarning();
        if (supply != "") right = DrawSupplyPill(right, cy, supply).X - 8;
        int pillX = DrawStatusPill(right, cy, right - nr.Right - 26);
        var device = string.Join(' ', Cfg.Str("device_name").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        if (device != "" && !Portrait)
        {
            int room = pillX - 16 - (nr.Right + 10);
            if (room > 40) Ui.Text(device, nr.Right + 10, cy + 1, 11, T.FAINT, anchor: Anchor.MidLeft, maxW: room);
        }
    }

    public override void DrawBody()
    {
        var page = Pages[Tab];
        int left = Portrait ? 6 : 112;
        Ui.Text(page.Caption, left + 2, H - 11, 11, T.DIM, anchor: Anchor.MidLeft);
        Ui.Text($"v{App.Version}", W - 8, H - 11, 11, T.FAINT, anchor: Anchor.MidRight);
    }

    sealed class TabButton : Button
    {
        readonly Rgb colour;
        public bool Selected, Rail;
        public TabButton(R r, string label, Rgb colour, Action tap) : base(r, label, tap, "chip", fontSize: 12) { this.colour = colour; }

        public override void Draw()
        {
            var c = Ui.C;
            var r = Rect;
            if (Selected || Pressed) c.Card(r, 9, Selected ? T.PANEL2 : T.PANEL, Selected ? Rgb.Hex(0x3C434D) : T.EDGE);
            var weight = Selected ? "bold" : "semibold";
            double px = Rail ? 19 : 17;
            int pad = Rail ? 16 : 8;
            var label = Label;
            if (T.FontPx(13, "bold").Size(label).W > r.W - pad) label = Short.GetValueOrDefault(label, label);
            while (px > 13 && T.FontPx(px, weight).Size(label).W > r.W - pad) px -= 1;
            var f = T.FontPx(px, weight);
            var col = Selected ? T.FG : T.DIM;
            label = c.Ellipsize(f, label, r.W - pad);
            R bar;
            if (Rail)
            {
                c.Blit(f, label, col, r.X + 12, r.Y + r.H * 0.42, Anchor.MidLeft);
                int by = (int)(r.Y + r.H * 0.42 + 15);
                bar = Selected ? new R(r.X + 12, by, r.W - 24, 6) : new R(r.X + 12, by + 1, 22, 4);
            }
            else
            {
                c.Blit(f, label, col, r.CenterX, r.Y + 6, Anchor.MidTop);
                int w = Selected ? r.W - 20 : 22;
                bar = new R(r.CenterX - w / 2, r.Bottom - 11, w, Selected ? 6 : 4);
            }
            if (Selected) c.Wire(bar, colour);
            else c.Rect(colour, bar, 0, 2);
        }

        public override bool Touch(TK kind, int x, int y)
        {
            // Tabs select on press: they should feel instant.
            if (kind == TK.Down && Rect.Collide(x, y)) { OnTap?.Invoke(); return true; }
            return false;
        }
    }

    sealed class ToolTile : Button
    {
        readonly ToolSpec spec;
        readonly Rgb colour;
        (int X, int Y)? origin;
        bool moved;
        public ToolTile(R r, ToolSpec spec, Rgb colour, Action tap) : base(r, spec.Name, tap) { this.spec = spec; this.colour = colour; }

        public override bool Touch(TK kind, int x, int y)
        {
            if (kind == TK.Down) { origin = (x, y); moved = false; }
            else if (kind == TK.Move && origin is { } o) moved = moved || Math.Abs(x - o.X) + Math.Abs(y - o.Y) > 12;
            else if (kind == TK.Up && origin is { } u)
            {
                bool mv = moved || Math.Abs(x - u.X) + Math.Abs(y - u.Y) > 12;
                origin = null;
                if (mv) { Pressed = false; return true; }
            }
            return base.Touch(kind, x, y);
        }

        public override void Draw()
        {
            var c = Ui.C;
            var r = Rect;
            c.Card(r, 10, Pressed ? T.Tint(colour, 0.20) : T.PANEL, Pressed ? colour : T.EDGE);
            bool stacked = r.W < 170;
            int x, y, w;
            R badge;
            if (stacked)
            {
                badge = new R(r.X + 10, r.Y + 10, 32, 32);
                x = r.X + 12; y = r.Y + 48; w = r.W - 20;
            }
            else
            {
                badge = new R(r.X + 9, r.CenterY - 17, 34, 34);
                x = badge.Right + 10; w = r.Right - x - 6; y = r.CenterY - 21;
            }
            c.Rect(T.Tint(colour, Pressed ? 0.34 : 0.17), badge, 0, 9);
            Icons.Draw(c, spec.Icon, badge.Inflate(-13, -13), colour, 2.0);
            double ts = 18; while (ts > 14 && T.FontPx(ts, "semibold").Size(spec.Name).W > w) ts -= 0.5;
            Ui.TextF(T.FontPx(ts, "semibold"), spec.Name, T.FG, x, y + 12, Anchor.MidLeft, w);
            double ss = 14; while (ss > 12 && T.FontPx(ss).Size(spec.Subtitle).W > w) ss -= 0.5;
            Ui.TextF(T.FontPx(ss), spec.Subtitle, T.DIM, x, y + 33, Anchor.MidLeft, w);
        }
    }
}
