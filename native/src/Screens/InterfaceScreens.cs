using System.Text.Json.Nodes;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class InterfaceScreen : Screen
{
    sealed record Row(string Key, string Title, string Sub, Rgb Dot, string Kind, bool Sel);

    ListView<Row> list = null!;
    R msgR;
    (string, Rgb) msg = ("Auto uses any wired port with link (onboard first, then USB).", T.DIM);
    double next;
    N.ThreadJob? job;

    public InterfaceScreen(App app) : base(app) { Title = "Interfaces"; }

    /// <summary>(title, subtitle, dot colour) for one interface.</summary>
    static (string, string, Rgb) Describe(N.IfaceInfo d)
    {
        var n = d.Name;
        var li = N.Link(n);
        var ip = N.Ipv4Cidr(n);
        var title = $"{n}  ·  {d.Label}" + (d.Product != "" ? $" ({d.Product})" : "");
        if (d.Kind == "wifi" && WifiTool.AdapterCaps(n).Std is { Length: > 0 } std) title += $" · {std}";
        if (!li.Carrier) return (title, (li.Oper == "down" ? "down" : "no link") + (d.Driver != "" ? $" · {d.Driver}" : ""), T.BAD);
        var bits = new List<string>();
        if (li.Speed is int sp && sp > 0) bits.Add($"{sp} Mb/s {li.Duplex}".Trim());
        if (d.Kind == "wifi")
        {
            var lk = WifiTool.Link(n);
            if (lk.Ssid != "") bits.Add($"{lk.Ssid} {lk.Signal?.ToString() ?? ""} dBm".Trim());
        }
        bits.Add(ip != "" ? ip : "no IP");
        return (title, string.Join(" · ", bits), ip != "" ? T.GOOD : T.WARN);
    }

    protected override void Build()
    {
        int bh = 36, yBtn = H - M - bh;
        list = Add(new ListView<Row>(new R(M, Hdr + M, W - 2 * M, yBtn - Hdr - 3 * M - 16), 46, RenderRow, Select, "No interfaces found"));
        msgR = new R(M, yBtn - M - 16, W - 2 * M, 16);
        int w = (W - 4 * M) / 3;
        Add(new Button(new R(M, yBtn, w, bh), "IP settings…", () => App.Push(new IpConfigScreen(App)), "primary", fontSize: 14) { Icon = "ip" });
        Add(new Button(new R(2 * M + w, yBtn, w, bh), "Renew DHCP", Renew, fontSize: 14) { Icon = "refresh" });
        Add(new Button(new R(3 * M + 2 * w, yBtn, W - 4 * M - 2 * w, bh), "Wi-Fi…", () => App.Push(new WifiScreen(App)), fontSize: 14) { Icon = "wifi" });
    }

    public override bool Update()
    {
        bool changed = false;
        if (job is { Running: false })
        {
            var lines = job.Lines.All();
            if (lines.Count > 0) msg = (lines[^1].Text, lines[^1].Colour ?? T.FG);
            job = null; next = 0; changed = true;
        }
        if (App.Now() >= next) { next = App.Now() + 2; Refresh(); changed = true; }
        return changed;
    }

    void Refresh()
    {
        var cur = Cfg.Str("interface", "auto");
        var autoNow = cur == "auto" ? N.PickAuto() : null;
        var items = new List<Row> { new("auto", "Auto  ·  any Ethernet with link", autoNow is { Length: > 0 } ? $"using {autoNow}" : "picks onboard or USB Ethernet", T.ACCENT, "auto", cur == "auto") };
        foreach (var d in N.ListIfaces())
        {
            var (title, sub, dot) = Describe(d);
            items.Add(new(d.Name, title, sub, dot, d.Kind, cur == d.Name));
        }
        list.SetItems(items);
    }

    void RenderRow(R r, Row it, bool pressed)
    {
        var c = Ui.C;
        c.Card(r, 8, pressed ? T.PANEL2 : T.PANEL, it.Sel ? T.CAT : null);
        if (it.Sel) c.Rect(T.CAT, r, 2, 8);
        var icon = it.Kind switch { "wifi" => "wifi", "ethernet" => "interfaces", "auto" => "bolt", _ => "interfaces" };
        Icons.Draw(c, icon, new R(r.X + 5, r.CenterY - 9, 18, 18), it.Dot, 2);
        Ui.TextF(T.Font(14, true), it.Title, T.FG, r.X + 30, r.Y + 5, Anchor.TopLeft, r.W - 60);
        Ui.TextF(T.Font(12), it.Sub, T.DIM, r.X + 30, r.Y + 24, Anchor.TopLeft, r.W - 40);
        if (it.Sel) Icons.Draw(c, "check", new R(r.Right - 22, r.Y + 5, 15, 15), T.CAT, 2.6);
    }

    void Select(Row it)
    {
        Cfg.Set("interface", it.Key);
        App.RefreshStatus();
        msg = ($"Tools now use {App.Iface}" + (it.Key == "auto" ? " (auto)" : ""), T.GOOD);
        Refresh();
    }

    void Renew()
    {
        if (job != null) return;
        var iface = App.Iface;
        msg = ($"Renewing DHCP on {iface}…", T.ACCENT);
        job = new N.ThreadJob(j =>
        {
            var (ok, o) = N.RenewDhcp(iface);
            Thread.Sleep(2000);
            var ip = N.Ipv4Cidr(iface);
            var line = $"{iface}: {(ip != "" ? ip : "no IP yet")} — {o}";
            j.Emit(line[..Math.Min(120, line.Length)], ok && ip != "" ? T.GOOD : T.WARN);
        });
    }

    public override void OnResume() => next = 0;

    public override void DrawBody()
    {
        var (t, c) = msg;
        Ui.Text(t, msgR.X + 2, msgR.Y, 12, c, maxW: msgR.W - 4);
    }
}

public sealed class IpConfigScreen : Screen
{
    static readonly (string Key, string Label, string Hint)[] Fields =
    {
        ("ip", "Address", "e.g. 10.100.12.50"), ("mask", "Subnet", "255.255.255.0 or /24"), ("gw", "Gateway", "optional"), ("dns", "DNS", "optional, space separated"),
    };

    List<N.IfaceInfo> ifaces = new();
    string? ifc;
    Button bIface = null!, bDhcp = null!, bStatic = null!, bPersist = null!, bApply = null!;
    readonly Dictionary<string, Button> fields = new();
    readonly List<(string, R)> labels = new();
    LogView log = null!;
    bool persistent = true;
    N.ThreadJob? job;
    int idx;
    Dictionary<string, string> vals = new() { ["ip"] = "", ["mask"] = "", ["gw"] = "", ["dns"] = "" };
    string mode = "dhcp";
    IpPlan? pending;

    public IpConfigScreen(App app) : base(app) { Title = "IP Settings"; }

    protected override void Build()
    {
        int y = Hdr + M;
        ifaces = N.ListIfaces().Where(d => d.Kind == "ethernet").ToList();
        var names = ifaces.Select(d => d.Name).ToList();
        ifc = names.Contains(App.Iface) ? App.Iface : names.FirstOrDefault();
        int half = (W - 3 * M) / 2, qw = (half - M) / 2;
        bIface = Add(new Button(new R(M, y, half, 30), "", CycleIface, "chip", fontSize: 13));
        bDhcp = Add(new Button(new R(2 * M + half, y, qw, 30), "DHCP", () => SetMode("dhcp"), "chip", fontSize: 14));
        bStatic = Add(new Button(new R(3 * M + half + qw, y, W - 4 * M - half - qw, 30), "Static", () => SetMode("static"), "chip", fontSize: 14));
        y += 30 + M;
        int lw = 78, fh = Portrait ? 36 : 30;
        foreach (var (key, label, _) in Fields)
        {
            labels.Add((label, new R(M, y, lw, fh)));
            var k = key;
            fields[key] = Add(new Button(new R(M + lw, y, W - 2 * M - lw, fh), "", () => Edit(k), "field", align: "left", fontSize: 14));
            y += fh + M;
        }
        int aw = 96;
        bPersist = Add(new Button(new R(M, y, W - 3 * M - aw, 34), "", () => { persistent = !persistent; Refresh(); }, "chip", fontSize: 13));
        bApply = Add(new Button(new R(W - M - aw, y, aw, 34), "Apply", Apply, "primary", fontSize: 16));
        y += 34 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 2));
        Load();
    }

    void Load()
    {
        log.Clear();
        if (ifc == null) { mode = "dhcp"; log.Append("No Ethernet interface found.", T.BAD); Refresh(); return; }
        var cur = IpConfig.Current(ifc);
        mode = cur.Method == "static" ? "static" : "dhcp";
        var saved = (Cfg.Get("ip_static") as JsonObject)?[ifc] as JsonObject;
        if (cur.Method == "static" || saved == null)
        {
            var parsed = Diagnostics.ParseCidr(cur.Cidr);
            if (parsed != null)
            {
                uint m = parsed.Prefix == 0 ? 0 : uint.MaxValue << (32 - parsed.Prefix);
                vals = new() { ["ip"] = parsed.Ip.ToString(), ["mask"] = Diagnostics.FromU(m).ToString(), ["gw"] = cur.Gw, ["dns"] = string.Join(", ", cur.Dns) };
            }
            else vals = new() { ["ip"] = "", ["mask"] = "255.255.255.0", ["gw"] = "", ["dns"] = "" };
        }
        else vals = Fields.ToDictionary(f => f.Key, f => N.S(saved, f.Key));
        if (cur.Persistent != null && cur.Method == "static") persistent = cur.Persistent.Value;
        var be = new Dictionary<string, string> { ["nm"] = "NetworkManager", ["dhcpcd"] = "dhcpcd", ["ip"] = "ip only (no persistence)" };
        var meth = cur.Method switch { "dhcp" => "DHCP", "static" => "Static", _ => "unknown" };
        var extra = cur.Persistent == null || cur.Method != "static" ? "" : cur.Persistent.Value ? " · permanent" : " · until reboot";
        log.Append($"Now: {meth}{extra} · {(cur.Cidr != "" ? cur.Cidr : "no IP")}" + (cur.Source != "" ? $" · {cur.Source}" : ""), T.HEAD);
        log.Append($"Managed by {be[cur.Backend]}", T.DIM);
        Refresh();
    }

    void Refresh()
    {
        var d = ifaces.FirstOrDefault(x => x.Name == ifc);
        bIface.Label = d != null ? $"{ifc} · {d.Label.Replace(" Ethernet", "")} ▸" : "No Ethernet";
        bIface.Enabled = ifaces.Count > 1;
        bDhcp.Style = mode == "dhcp" ? "active" : "chip";
        bStatic.Style = mode == "static" ? "active" : "chip";
        bool st = mode == "static";
        foreach (var (key, _, hint) in Fields)
        {
            var b = fields[key];
            b.Enabled = st;
            var v = vals.GetValueOrDefault(key, "");
            b.Label = v != "" ? v : st ? hint : "–";
        }
        bPersist.Label = st ? (persistent ? "Keep: permanently" : "Keep: until reboot") : "Use DHCP (normal)";
        bPersist.Enabled = st;
        bApply.Label = st ? "Apply" : "Use DHCP";
        bApply.Enabled = ifc != null;
    }

    bool Busy => job is { Running: true };

    void CycleIface()
    {
        if (Busy || ifaces.Count < 2) return;
        var names = ifaces.Select(d => d.Name).ToList();
        ifc = names[(names.IndexOf(ifc!) + 1) % names.Count];
        Load();
    }

    void SetMode(string m) { if (!Busy) { mode = m; Refresh(); } }

    void Edit(string key)
    {
        var (_, label, hint) = Fields.First(f => f.Key == key);
        var title = key == "ip" ? "IP address" : label;
        Keyboard($"{title} ({hint})", vals.GetValueOrDefault(key, ""), v =>
        {
            vals[key] = v.Trim();
            if (key == "ip" && vals["ip"] != "" && vals["gw"] == "") SuggestGateway();
            Refresh();
        }, allowEmpty: key is "gw" or "dns");
    }

    void SuggestGateway()
    {
        try
        {
            int prefix = IpConfig.ParseMask(vals["mask"]);
            var ip = Diagnostics.ParseCidr($"{vals["ip"]}/{prefix}");
            if (ip == null || prefix > 29) return;
            uint m = uint.MaxValue << (32 - prefix);
            vals["gw"] = Diagnostics.FromU((Diagnostics.ToU(ip.Ip) & m) + 1).ToString();
            log.Append($"Gateway guessed as {vals["gw"]}. Tap it to change.", T.DIM);
        }
        catch (FormatException) { }
    }

    void Apply()
    {
        if (Busy || ifc == null) return;
        IpPlan? c = null;
        if (mode == "static")
        {
            try { c = IpConfig.Validate(vals["ip"], vals["mask"], vals["gw"], vals["dns"]); }
            catch (FormatException e) { log.Append($"✗ {e.Message}", T.BAD); return; }
        }
        log.Append("", null);
        var iface = ifc; var p = persistent;
        job = new N.ThreadJob(j => { if (!IpConfig.Apply(j, iface, c, p)) j.Rc = 1; });
        idx = 0;
        pending = c;
    }

    public override bool Update()
    {
        var lbl = Busy ? "…" : mode == "static" ? "Apply" : "Use DHCP";
        bool changed = lbl != bApply.Label;
        bApply.Label = lbl;
        if (job != null)
        {
            var fresh = job.Lines.From(idx);
            if (fresh.Count > 0) { idx += fresh.Count; log.Extend(fresh.Select(l => (l.Text, l.Colour))); changed = true; }
            if (!job.Running)
            {
                if (pending != null && job.Lines.All().Any(l => l.Text.Contains("✓ ")))
                {
                    var saved = (Cfg.Get("ip_static") as JsonObject)?.DeepClone().AsObject() ?? new JsonObject();
                    saved[ifc!] = new JsonObject(vals.Select(kv => KeyValuePair.Create(kv.Key, (JsonNode?)kv.Value)));
                    Cfg.Set("ip_static", saved);
                }
                job = null;
                App.RefreshStatus();
                changed = true;
            }
        }
        return changed;
    }

    public override void DrawBody()
    {
        foreach (var (label, r) in labels) Ui.Text(label, r.X + 2, r.CenterY, 13, mode == "dhcp" ? T.DIM : T.FG, true, anchor: Anchor.MidLeft);
    }
}
