using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Tests → Port Spoof: toggle TCP ports open or shut on this unit for firewall/VLAN tests.</summary>
public sealed class PortSpoofScreen : Screen
{
    sealed record Row(int Port, string Name, bool Added);

    ListView<Row> list = null!;
    Button bClear = null!, bShut = null!;
    R sumR;
    HashSet<int> system = new();
    DateTime systemAt;
    int seen = -1;
    (string Text, Rgb Colour) message = ("", T.DIM);

    public PortSpoofScreen(App app) : base(app) { Title = "Port Spoof"; }

    protected override void Build()
    {
        int m = 6, y = Hdr + m, bh = 38;
        PortSpoof.Label = BannerName();
        sumR = new R(m, y, W - 2 * m, 42);
        y += 42 + m;
        list = Add(new ListView<Row>(new R(m, y, W - 2 * m, H - y - bh - 2 * m), 44, RenderRow, TapPort, "No ports"));
        int by = H - bh - m, bw = (W - 4 * m) / 3;
        Add(new Button(new R(m, by, bw, bh), "+ Add ports", AddPorts, "primary", fontSize: 14));
        bClear = Add(new Button(new R(2 * m + bw, by, bw, bh), "Clear added", ClearCustom, "chip", fontSize: 14));
        bShut = Add(new Button(new R(3 * m + 2 * bw, by, W - 4 * m - 2 * bw, bh), "Shut all", ShutAll, "danger", fontSize: 14));
        RefreshSystem(true);
        Refresh();
    }

    string BannerName()
    {
        var name = string.Join(' ', Cfg.Str("device_name").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        if (name == "") { try { name = Environment.MachineName; } catch { } }
        return name != "" ? name : "PiNetMon";
    }

    List<int> Custom()
    {
        try { return TcpPortScan.ParsePorts(Cfg.Str("portspoof_custom")); }
        catch (FormatException) { return new(); }
    }

    List<Row> Rows()
    {
        var common = PortSpoof.Common.Select(c => c.Port).ToHashSet();
        var extra = Custom().Concat(PortSpoof.OpenPorts()).Where(p => !common.Contains(p)).Distinct().OrderBy(p => p);
        return extra.Select(p => new Row(p, PortSpoof.Name(p), true))
            .Concat(PortSpoof.Common.Select(c => new Row(c.Port, c.Name, false))).ToList();
    }

    bool RefreshSystem(bool force = false)
    {
        var now = DateTime.UtcNow;
        if (!force && (now - systemAt).TotalSeconds < 2) return false;
        systemAt = now;
        var found = PortSpoof.SystemListeners();
        found.ExceptWith(PortSpoof.OpenPorts());
        if (found.SetEquals(system)) return false;
        system = found;
        return true;
    }

    void Refresh()
    {
        list.SetItems(Rows());
        bShut.Enabled = PortSpoof.OpenPorts().Count > 0;
        bClear.Enabled = Custom().Count > 0;
        App.Dirty = true;
    }

    void Say(string text, Rgb colour) { message = (text, colour); App.Dirty = true; }

    void TapPort(Row row)
    {
        int port = row.Port;
        if (!PortSpoof.IsOpen(port) && system.Contains(port))
        {
            Say($"{port} is already open: another service on this unit listens there", T.WARN);
            return;
        }
        var error = PortSpoof.Toggle(port);
        bool open = PortSpoof.IsOpen(port);
        if (error != null) Say($"{port}: {error}", T.BAD);
        else Say($"{port} {(open ? "open" : "shut")}", open ? T.GOOD : T.DIM);
        RefreshSystem(true);
        Refresh();
    }

    void AddPorts() => Keyboard("Ports to open, e.g. 8000,9000-9005", "", SetCustom);

    void SetCustom(string value)
    {
        List<int> ports;
        try { ports = PortSpoof.ParseCustom(value); }
        catch (FormatException e) { Say($"Invalid port list: {e.Message}", T.BAD); return; }
        var keep = Custom().Concat(ports).Distinct().ToList();
        if (keep.Count > PortSpoof.MaxCustom) { Say($"Up to {PortSpoof.MaxCustom} added ports: clear some first", T.BAD); return; }
        Cfg.Set("portspoof_custom", PortSpoof.CustomToText(keep));
        RefreshSystem(true);
        var failed = new List<string>();
        foreach (var port in ports)
        {
            if (system.Contains(port)) { failed.Add($"{port} in use"); continue; }
            var error = PortSpoof.Open(port);
            if (error != null) failed.Add($"{port} {error}");
        }
        if (failed.Count > 0) Say("Not opened: " + string.Join("; ", failed.Take(3)) + (failed.Count > 3 ? " …" : ""), T.WARN);
        else Say($"Opened {ports.Count} port{(ports.Count != 1 ? "s" : "")}", T.GOOD);
        Refresh();
    }

    void ClearCustom()
    {
        var common = PortSpoof.Common.Select(c => c.Port).ToHashSet();
        foreach (var port in Custom()) if (!common.Contains(port)) PortSpoof.Shut(port);
        Cfg.Set("portspoof_custom", "");
        Say("Added ports shut and removed", T.DIM);
        Refresh();
    }

    void ShutAll()
    {
        PortSpoof.ShutAll();
        Say("All ports shut", T.DIM);
        RefreshSystem(true);
        Refresh();
    }

    public override void OnResume() => Refresh();

    public override bool Update()
    {
        bool changed = RefreshSystem();
        if (PortSpoof.Version != seen) { seen = PortSpoof.Version; Refresh(); changed = true; }
        return changed;
    }

    void RenderRow(R r, Row row, bool pressed)
    {
        var c = Ui.C;
        int port = row.Port;
        bool open = PortSpoof.IsOpen(port);
        var info = open ? PortSpoof.Info(port) : null;
        var error = PortSpoof.Error(port);
        bool busy = !open && system.Contains(port);
        c.Card(r, 8, pressed ? T.PANEL2 : T.PANEL);
        var (pill, col) = open ? ("OPEN", T.GOOD) : busy ? ("IN USE", T.WARN) : ("SHUT", T.FAINT);
        int pw = 62;
        var pr = new R(r.Right - pw - 6, r.CenterY - 12, pw, 24);
        if (open) c.Rect(T.Tint(col, 0.30), pr, 0, 12);
        c.Rect(col, pr, 2, 12);
        Ui.Text(pill, pr.CenterX, pr.CenterY, 11, open ? T.FG : col, true, anchor: Anchor.Center);
        int x = r.X + 10, width = pr.X - x - 8;
        var hr = Ui.Text(port.ToString(), x, r.Y + 4, 16, T.FG, true, mono: true);
        var label = string.Join(" · ", new[] { row.Name, row.Added ? "added" : "" }.Where(s => s != ""));
        Ui.Text(label, hr.Right + 8, r.Y + 6, 13, T.HEAD, maxW: Math.Max(20, width - hr.W - 8));
        string sub; Rgb sc;
        if (error != null && !open) (sub, sc) = (error, T.BAD);
        else if (busy) (sub, sc) = ("Another service listens here", T.WARN);
        else if (info is { Hits: > 0 })
        {
            int ago = (int)(DateTime.UtcNow - info.LastAt).TotalSeconds;
            (sub, sc) = ($"{info.Hits} hit{(info.Hits != 1 ? "s" : "")} · last {info.Last} · {ago}s ago", T.GOOD);
        }
        else if (open) (sub, sc) = ("Listening · no connections yet", T.DIM);
        else (sub, sc) = ("Tap to open", T.FAINT);
        Ui.Text(sub, x, r.Y + 25, 11, sc, maxW: width);
    }

    (string Iface, string Ip, DateTime At)? addr;

    /// <summary>IPv4 address to scan: the app's cached status, else a fresh lookup (cached for 5 s).</summary>
    string Address()
    {
        var st = App.Status;
        if (st.Iface == Iface && st.Ip != "") return st.Ip.Split('/')[0];
        var now = DateTime.UtcNow;
        if (addr is not { } a || a.Iface != Iface || (now - a.At).TotalSeconds > 5)
            addr = (Iface, N.Ipv4Cidr(Iface).Split('/')[0], now);
        return addr.Value.Ip;
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var r = sumR;
        c.Card(r, 8, T.PANEL);
        var ip = Address();
        int n = PortSpoof.OpenPorts().Count;
        var where = ip != "" ? $"Scan {ip} ({Iface})" : $"No IPv4 address on {Iface}";
        var (head, col) = n > 0 ? ($"{n} open · {where}", T.GOOD) : ($"All shut · {where}", T.FG);
        Ui.Text(head, r.X + 8, r.Y + 4, 13, col, true, maxW: r.W - 16);
        var (msg, mcol) = message;
        if (msg == "")
        {
            if (PortSpoof.Last is { } last) (msg, mcol) = ($"Last hit {last.Ip} → {last.Port} · {(int)(DateTime.UtcNow - last.At).TotalSeconds}s ago", T.DIM);
            else (msg, mcol) = ("Tap a port to open or shut it. Open ports stay open when you leave.", T.DIM);
        }
        Ui.Text(msg, r.X + 8, r.Y + 23, 11, mcol, maxW: r.W - 16);
    }
}
