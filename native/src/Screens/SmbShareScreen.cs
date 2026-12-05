using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Device → Host SMB: share the Share folder of a prepared USB drive over the network.</summary>
public sealed class SmbShareScreen : Screen
{
    Button bDrive = null!, bUser = null!, bPass = null!, bProto = null!, bScan = null!, bGo = null!;
    LogView log = null!;
    List<UsbPart> drives = new();
    int driveI, shown;
    SmbShare.Job? job;
    Dictionary<string, string> state = new();
    (string Text, Rgb Colour) message = ("", T.DIM);

    public SmbShareScreen(App app) : base(app) { Title = "Host SMB"; }

    protected override void Build()
    {
        int m = 6, y = Hdr + 24, fh = 32;
        bDrive = Add(new Button(new R(m, y, W - 2 * m, fh), "", NextDrive, "field", fontSize: 13, align: "left"));
        y += fh + m;
        int half = (W - 3 * m) / 2;
        bUser = Add(new Button(new R(m, y, half, fh), "", EditUser, "field", fontSize: 13, align: "left"));
        bPass = Add(new Button(new R(2 * m + half, y, W - 3 * m - half, fh), "", EditPassword, "field", fontSize: 13, align: "left"));
        y += fh + m;
        bProto = Add(new Button(new R(m, y, W - 2 * m, fh), "", NextProtocol, "chip", fontSize: 13));
        y += fh + m;
        int bh = 40;
        log = Add(new LogView(new R(m, y, W - 2 * m, H - y - bh - 2 * m), 11, 4));
        int by = H - bh - m, bw = (W - 3 * m) / 3;
        bScan = Add(new Button(new R(m, by, bw, bh), "Rescan", Scan, fontSize: 15) { Icon = "refresh" });
        bGo = Add(new Button(new R(2 * m + bw, by, W - 3 * m - bw, bh), "", Toggle, "primary", fontSize: 15));
        state = SmbShare.Status();
        Scan();
        if (state.Count > 0) ShowConnection(); else Intro();
    }

    string User() => Cfg.Str("smb_user");
    string Protocol() { var v = Cfg.Str("smb_min_protocol", "SMB2_02"); return SmbShare.Protocols.ContainsKey(v) ? v : "SMB2_02"; }
    UsbPart? Drive() => drives.Count > 0 ? drives[driveI] : null;
    bool Busy() => job is { Running: true };

    void Scan()
    {
        if (Busy()) return;
        var chosen = Drive();
        drives = SmbShare.PreparedDrives();
        int i = chosen != null ? drives.FindIndex(d => d.Path == chosen.Path) : -1;
        driveI = Math.Max(0, i);
        state = SmbShare.Status();
        Refresh();
    }

    void Intro()
    {
        log.Append("Shares the Share folder of a USB drive prepared with Make USB ready.", T.FG);
        log.Append("Stays on until you turn it off here or the unit restarts or shuts down. The password is kept in memory only.", T.DIM);
        log.Append("Anyone on this network with the username and password can read and change files in Share.", T.WARN);
    }

    void ShowConnection()
    {
        log.Append("", null);
        log.Append($"── Sharing since {state.GetValueOrDefault("started_at", "?")} ──", T.HEAD);
        var addrs = SmbShare.Addresses();
        if (addrs.Count == 0) log.Append("No IPv4 address yet: connect a network adapter.", T.WARN);
        foreach (var (iface, ip) in addrs)
        {
            log.Append($"{iface}  Windows  \\\\{ip}\\{SmbShare.ShareName}", T.FG);
            log.Append($"{new string(' ', iface.Length)}  macOS    smb://{ip}/{SmbShare.ShareName}", T.FG);
        }
        log.Append($"User {state.GetValueOrDefault("user", "?")} · {SmbShare.Protocols.GetValueOrDefault(state.GetValueOrDefault("protocol", ""), "?")} · drive {state.GetValueOrDefault("label", "?")}", T.DIM);
    }

    void Refresh()
    {
        bool on = state.Count > 0, busy = Busy();
        var d = Drive();
        if (on) bDrive.Label = $"USB  {state.GetValueOrDefault("label", "?")} · {state.GetValueOrDefault("drive", "")} (shared)";
        else if (d != null) bDrive.Label = $"USB  {Capture.DriveLabel(d)} · {d.Path} · {Capture.Human(d.Size)}" + (drives.Count > 1 ? $"  ({driveI + 1}/{drives.Count}) ▸" : "");
        else bDrive.Label = "USB  no prepared drive: use Make USB ready, then Rescan";
        bUser.Label = "User: " + (User() != "" ? User() : "tap to set");
        bPass.Label = "Password: " + (App.SmbPassword != null ? "••••••••" : "tap to set");
        bProto.Label = "Minimum: " + SmbShare.Protocols[on ? state.GetValueOrDefault("protocol", "SMB2_02") : Protocol()] + " ▸";
        foreach (var b in new[] { bDrive, bUser, bPass, bProto }) b.Enabled = !on && !busy;
        bScan.Enabled = !busy;
        bGo.Label = busy ? "Working…" : on ? "Turn off sharing" : "Turn on sharing";
        bGo.Style = on ? "danger" : "primary";
        bGo.Enabled = !busy && (on || d != null);
        if (!busy)
        {
            if (on) { var a = SmbShare.Addresses(); message = ("Sharing  \\\\" + (a.Count > 0 ? a[0].Ip : "?") + "\\" + SmbShare.ShareName, T.GOOD); }
            else if (message.Text == "" || T.Same(message.Colour, T.GOOD)) message = ("Off", T.DIM);
        }
        App.Dirty = true;
    }

    void NextDrive() { if (drives.Count > 0) { driveI = (driveI + 1) % drives.Count; Refresh(); } }

    void NextProtocol()
    {
        var keys = SmbShare.Protocols.Keys.ToList();
        Cfg.Set("smb_min_protocol", keys[(keys.IndexOf(Protocol()) + 1) % keys.Count]);
        Refresh();
    }

    void EditUser() => Keyboard("SMB username", User(), v =>
    {
        try { Cfg.Set("smb_user", SmbShare.ValidateUser(v)); message = ("", T.DIM); }
        catch (FormatException e) { message = (e.Message, T.BAD); }
        Refresh();
    }, allowEmpty: true);

    void EditPassword() => Keyboard("SMB password (8–64, memory only)", "", v =>
    {
        try { App.SmbPassword = SmbShare.ValidatePassword(v); message = ("", T.DIM); }
        catch (FormatException e) { message = (e.Message, T.BAD); }
        Refresh();
    }, allowEmpty: true, secret: true);

    void Toggle()
    {
        if (Busy()) return;
        if (state.Count > 0) { log.Append("", null); job = new SmbShare.Job(SmbShare.StopShare); }
        else
        {
            try { SmbShare.ValidateUser(User()); SmbShare.ValidatePassword(App.SmbPassword); }
            catch (FormatException e) { message = (e.Message, T.BAD); Refresh(); return; }
            var d = Drive();
            if (d == null) return;
            log.Append("", null);
            var (u, p, pr, dn) = (User(), App.SmbPassword!, Protocol(), Cfg.Str("device_name"));
            job = new SmbShare.Job(j => SmbShare.Start(j, d, u, p, pr, dn));
        }
        shown = 0;
        message = ("Working…", T.WARN);
        Refresh();
    }

    public override bool Update()
    {
        if (job == null) return false;
        bool changed = false;
        foreach (var (line, colour) in job.Lines.From(shown)) { log.Append(line, colour ?? T.FG); shown++; changed = true; }
        if (!job.Running)
        {
            bool ok = job.Ok;
            job = null;
            state = SmbShare.Status();
            drives = SmbShare.PreparedDrives();
            driveI = Math.Min(driveI, Math.Max(0, drives.Count - 1));
            if (state.Count > 0) ShowConnection();
            message = ok ? ("", T.DIM) : ("Not finished: see below", T.BAD);
            Refresh();
            changed = true;
        }
        return changed;
    }

    public override void GoBack()
    {
        if (Busy()) { message = ("Still working: wait a moment", T.WARN); App.Dirty = true; return; }
        base.GoBack();
    }

    public override void DrawBody() => Ui.Text(message.Text, 6, Hdr + 4, 13, message.Colour, true, maxW: W - 12);
}
