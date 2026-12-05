using System.Diagnostics;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;
using Capture = PiNetMon.Tools.Capture;

namespace PiNetMon.Screens;

/// <summary>Device → Make USB ready: erase a USB drive and set it up for PiNetMon.</summary>
public sealed class UsbPrepScreen : Screen
{
    ListView<UsbDisk> list = null!;
    LogView log = null!;
    Button bScan = null!, bGo = null!;
    List<UsbDisk> disks = new();
    string? chosen;
    double armed;
    N.ThreadJob? job;
    volatile bool ok;
    int shown;
    (string, Rgb) message = ("Erases the whole drive", T.WARN);

    public UsbPrepScreen(App app) : base(app) { Title = "Make USB ready"; }
    public override bool KeepAwake => job is { Running: true };

    protected override void Build()
    {
        int m = 6, bh = 40, top = Hdr + 24, listH = 48 * 2 + 4;
        list = Add(new ListView<UsbDisk>(new R(m, top, W - 2 * m, listH), 48, Row, Pick, "Plug in a USB drive, then tap Rescan"));
        int y = top + listH + m;
        log = Add(new LogView(new R(m, y, W - 2 * m, H - y - bh - 2 * m), 11, 4));
        int bw = (W - 3 * m) / 3, by = H - bh - m;
        bScan = Add(new Button(new R(m, by, bw, bh), "Rescan", Scan, fontSize: 15) { Icon = "refresh" });
        bGo = Add(new Button(new R(2 * m + bw, by, W - 3 * m - bw, bh), "Make USB ready", Go, "primary", fontSize: 15) { Icon = "usb" });
        var fs = UsbPrep.Filesystem();
        log.Append("Erases the chosen drive and sets it up for PiNetMon:", T.FG);
        log.Append($"{(fs?.Fs == "exfat" ? "exFAT" : "FAT32")}, labelled {fs?.Label ?? UsbPrep.LabelExfat}; report, heat map and capture readers; AutoTest-ProfileCreator.html; " +
                   "PiNetMon/reports, surveys, profiles, netmon-captures and Share (for Host SMB) folders.", T.DIM);
        if (fs == null) log.Append("exFAT/FAT32 tools are missing: run the installer again (sudo netmon-update --force).", T.BAD);
        Scan();
    }

    void Scan()
    {
        if (job is { Running: true }) return;
        disks = UsbPrep.UsbDisks();
        if (!disks.Any(d => d.Path == chosen)) chosen = disks.Count == 1 ? disks[0].Path : null;
        armed = 0;
        list.SetItems(disks);
        message = (disks.Count == 0 ? "No USB drive found" : chosen == null ? "Tap the drive to erase" : "Erases the whole drive", T.WARN);
        Refresh();
    }

    UsbDisk? Disk() => disks.FirstOrDefault(d => d.Path == chosen);

    void Row(R rect, UsbDisk item, bool pressed)
    {
        bool sel = item.Path == chosen;
        var r = rect.Inflate(0, -4);
        Ui.C.Card(r, 8, pressed || sel ? T.PANEL2 : T.PANEL);
        if (sel) Ui.C.Rect(Accent, r, 2, 8);
        Icons.Draw(Ui.C, "usb", new R(r.X + 8, r.CenterY - 10, 20, 20), sel ? Accent : T.DIM, 2);
        Ui.Text($"{item.Model} · {Capture.Human(item.Size)}", r.X + 36, r.Y + 4, 14, T.FG, true, maxW: r.W - 46);
        var labels = string.Join(", ", item.Parts.Select(p => p.Label != "" ? p.Label : p.FsType != "" ? p.FsType : "unformatted"));
        Ui.Text($"{item.Path} · {(labels != "" ? labels : "no partitions")}", r.X + 36, r.Y + 23, 11, T.DIM, maxW: r.W - 46);
    }

    void Pick(UsbDisk item)
    {
        if (job is { Running: true }) return;
        chosen = item.Path; armed = 0;
        message = ("Erases the whole drive", T.WARN);
        Refresh();
    }

    void Refresh()
    {
        bool busy = job is { Running: true };
        var disk = Disk();
        bool isArmed = armed > App.Now();
        bScan.Enabled = !busy;
        bGo.Enabled = disk != null && !busy && UsbPrep.Filesystem() != null;
        bGo.Label = busy ? "Working…" : isArmed && disk != null ? $"Tap again: erase {Capture.Human(disk.Size)}" : "Make USB ready";
        bGo.Style = isArmed ? "danger" : "primary";
        App.Dirty = true;
    }

    void Go()
    {
        var disk = Disk();
        if (disk == null || job is { Running: true }) return;
        if (armed <= App.Now())
        {
            armed = App.Now() + 4;
            message = ($"All data on {disk.Model} will be erased", T.BAD);
            Refresh();
            return;
        }
        armed = 0;
        log.Append("", null);
        log.Append($"── {disk.Model} · {disk.Path} · {DateTime.Now:HH:mm} ──", T.HEAD);
        shown = 0; ok = false;
        message = ("Preparing… don't remove the drive", T.WARN);
        job = new N.ThreadJob(j => ok = UsbPrep.Prepare(j, disk));
        Refresh();
    }

    public override bool Update()
    {
        bool changed = false;
        if (armed > 0 && armed <= App.Now()) { armed = 0; message = ("Erases the whole drive", T.WARN); Refresh(); changed = true; }
        if (job != null)
        {
            var fresh = job.Lines.From(shown);
            foreach (var l in fresh) log.Append(l.Text, l.Colour ?? T.FG);
            shown += fresh.Count;
            changed |= fresh.Count > 0;
            if (!job.Running)
            {
                message = ok ? ("Ready: safe to remove", T.GOOD) : ("Not finished: see below", T.BAD);
                job = null;
                disks = UsbPrep.UsbDisks();
                list.SetItems(disks);
                Refresh();
                changed = true;
            }
        }
        return changed;
    }

    public override void GoBack()
    {
        if (job is { Running: true }) { message = ("Still working: wait until the drive is ready", T.WARN); App.Dirty = true; return; }
        base.GoBack();
    }

    public override void DrawBody()
    {
        var (msg, colour) = message;
        Ui.Text(msg, 6, Hdr + 4, 13, colour, true, maxW: W - 12);
    }
}

/// <summary>
/// Device → Update: check for and install a new release. Runs the same updater as `sudo netmon-update`,
/// as its own transient systemd unit so it survives the service restart.
/// </summary>
public sealed class UpdateScreen : Screen
{
    const string Log = "/var/log/pinetmon-update.log", Unit = "pinetmon-update";
    static readonly Regex Versions = new(@"Installed:\s*(\S+)\s+Package:\s*(\S+)");
    LogView log = null!;
    Button bCheck = null!, bInstall = null!;
    string? updater;
    N.ThreadJob? job;
    int copied;
    string state = "idle";   // idle | checking | available | current | failed | installing | done
    public string State => state;
    public bool InstallEnabled => bInstall.Enabled;
    public void TapInstall() => Install();
    string? latest;
    double armed, nextPoll;
    long tailPos;
    Process? proc;

    public UpdateScreen(App app) : base(app) { Title = "Update"; }
    public override bool KeepAwake => state == "installing";   // never start the screensaver over an install

    /// <summary>The installed netmon-update, or update.sh beside the binary.</summary>
    static string? FindUpdater()
    {
        var p = N.Which("netmon-update");
        if (p != null) return p;
        foreach (var dir in new[] { AppContext.BaseDirectory, Path.GetDirectoryName(AppContext.BaseDirectory.TrimEnd('/')) ?? "" })
        {
            var here = Path.Combine(dir, "update.sh");
            if (File.Exists(here)) return here;
        }
        return null;
    }

    static Rgb LineColour(string line)
    {
        var low = line.ToLowerInvariant();
        if (line.StartsWith("==>")) return T.FG;
        if (new[] { "failed", "mismatch", "error", "refusing", "not found", "no pinetmon package", "unsafe", "nothing was installed" }.Any(low.Contains)) return T.BAD;
        if (low.Contains("update is available") || low.Contains("updated to") || low.Contains("checksum verified") || low.Contains("already matches")) return T.GOOD;
        return T.DIM;
    }

    protected override void Build()
    {
        int m = 6, bh = 40, top = Hdr + 30;
        log = Add(new LogView(new R(m, top, W - 2 * m, H - top - bh - 2 * m), 11, 4));
        int bw = (W - 3 * m) / 2, by = H - bh - m;
        bCheck = Add(new Button(new R(m, by, bw, bh), "Check again", StartCheck, fontSize: 15) { Icon = "refresh" });
        bInstall = Add(new Button(new R(2 * m + bw, by, W - 3 * m - bw, bh), "Install update", Install, "primary", fontSize: 15) { Icon = "update" });
        updater = FindUpdater();
        RefreshButtons();
    }

    public override void OnEnter() { ShowLastInstall(); StartCheck(); }
    public override void OnExit() => job?.Stop();

    (string, Rgb) StatusLine()
    {
        if (updater == null) return ("Updater not installed - reinstall with install.sh", T.BAD);
        var v = App.Version;
        return state switch
        {
            "idle" => ($"Installed v{v}", T.DIM),
            "checking" => ("Checking for updates…", T.WARN),
            "available" => ($"Update available: v{v} → v{latest ?? "?"}", T.GOOD),
            "current" => ($"Up to date (v{v})", T.GOOD),
            "failed" => ("Couldn't check for updates - see below", T.BAD),
            "installing" => ("Installing… the app restarts when it's done", T.WARN),
            _ => ("Updater finished - see below", T.DIM),
        };
    }

    void RefreshButtons()
    {
        bool busy = state is "checking" or "installing";
        bCheck.Enabled = updater != null && !busy;
        bInstall.Enabled = updater != null && !busy && state != "idle";
        bool isArmed = armed > App.Now();
        bInstall.Label = isArmed ? "Tap again to install" : state is "current" or "done" ? "Reinstall" : "Install update";
        bInstall.Style = isArmed ? "danger" : "primary";
    }

    void StartCheck()
    {
        if (updater == null || state is "checking" or "installing") return;
        log.Append("", null);
        log.Append($"── Check · {DateTime.Now:HH:mm} ──", T.HEAD);
        state = "checking"; latest = null; copied = 0;
        var exe = updater;
        job = new N.ThreadJob(j =>
        {
            var p = new N.Job(new[] { exe, "--check" });
            int seen = 0;
            while (p.Running || seen < p.Lines.All().Count)
            {
                if (((N.ThreadJob)j).Cancel) { p.Stop(); break; }
                var fresh = p.Lines.From(seen);
                seen += fresh.Count;
                foreach (var l in fresh) j.Emit(l.Text.TrimEnd(), LineColour(l.Text));
                if (fresh.Count == 0) Thread.Sleep(100);
            }
        });
        RefreshButtons();
        App.Dirty = true;
    }

    void CheckFinished()
    {
        var o = string.Join("\n", job!.Lines.All().Select(l => l.Text));
        var m = Versions.Match(o);
        if (m.Success) latest = m.Groups[2].Value != "unknown" ? m.Groups[2].Value : null;
        state = o.Contains("update is available") ? "available" : o.Contains("already matches") ? "current" : "failed";
        job = null;
    }

    void Install()
    {
        if (state is "checking" or "installing" or "idle" || updater == null) return;
        if (armed <= App.Now()) { armed = App.Now() + 3; RefreshButtons(); return; }
        armed = 0;
        var args = new List<string> { updater };
        if (state is "current" or "done") args.Add("--force");
        try { File.WriteAllText(Log, $"PiNetMon update started {DateTime.Now:yyyy-MM-dd HH:mm} from v{App.Version}\n"); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { log.Append($"Can't write {Log}: {e.Message}", T.BAD); return; }
        var cmd = $"exec {string.Join(" ", args.Select(a => $"'{a}'"))} >>'{Log}' 2>&1";
        log.Append("", null);
        log.Append($"── Install · {DateTime.Now:HH:mm} ──", T.HEAD);
        if (UnderSystemd)
        {
            N.Sh(new[] { "systemctl", "reset-failed", Unit }, 5);
            var (rc, o) = N.Sh(new[] { "systemd-run", $"--unit={Unit}", "--collect", "--quiet", "--description=PiNetMon update", "/bin/sh", "-c", cmd }, 15);
            if (rc != 0)
            {
                log.Append(o.Trim() != "" ? o.Trim() : $"systemd-run exited {rc}", T.BAD);
                if (o.Contains("already", StringComparison.OrdinalIgnoreCase)) log.Append("An update is already running.", T.WARN);
                return;
            }
        }
        else proc = Process.Start(new ProcessStartInfo("setsid", new[] { "/bin/sh", "-c", cmd }) { UseShellExecute = false });   // not under systemd (development machine)
        state = "installing"; tailPos = 0; nextPoll = App.Now() + 2;
        RefreshButtons();
    }

    /// <summary>systemd-run needs a running systemd, not just the binary (containers, chroots).</summary>
    static bool UnderSystemd => N.Have("systemd-run") && Directory.Exists("/run/systemd/system");

    bool InstallRunning()
    {
        if (proc != null) return !proc.HasExited;
        return N.Sh(new[] { "systemctl", "is-active", Unit }, 3).Out.Trim() is "active" or "activating";
    }

    bool Tail()
    {
        byte[] chunk;
        try
        {
            using var f = File.OpenRead(Log);
            f.Seek(tailPos, SeekOrigin.Begin);
            using var ms = new MemoryStream();
            f.CopyTo(ms);
            chunk = ms.ToArray();
        }
        catch (IOException) { return false; }
        int end = Array.LastIndexOf(chunk, (byte)'\n') + 1;   // whole lines only; the rest waits for next time
        if (end == 0) return false;
        tailPos += end;
        foreach (var line in System.Text.Encoding.UTF8.GetString(chunk, 0, end).Split('\n', StringSplitOptions.RemoveEmptyEntries)) log.Append(line, LineColour(line));
        return true;
    }

    /// <summary>An install ends with the app restarting, so show how the last one finished.</summary>
    void ShowLastInstall()
    {
        try
        {
            var lines = File.ReadAllLines(Log).Where(l => l.Trim() != "").ToList();
            if (lines.Count == 0) return;
            log.Append($"── Last install · {File.GetLastWriteTime(Log):dd MMM HH:mm} ──", T.HEAD);
            foreach (var l in lines.TakeLast(4)) log.Append(l, LineColour(l));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }

    public override bool Update()
    {
        bool changed = false;
        if (armed > 0 && armed <= App.Now()) { armed = 0; RefreshButtons(); changed = true; }
        if (job != null)
        {
            var fresh = job.Lines.From(copied);
            if (fresh.Count > 0) { copied += fresh.Count; foreach (var l in fresh) log.Append(l.Text, l.Colour); changed = true; }
            if (!job.Running && copied == job.Lines.All().Count) { CheckFinished(); RefreshButtons(); changed = true; }
        }
        if (state == "installing" && App.Now() >= nextPoll)
        {
            nextPoll = App.Now() + 0.5;
            changed = Tail() || changed;
            if (!InstallRunning()) { Tail(); state = "done"; RefreshButtons(); changed = true; }
        }
        return changed;
    }

    public override void DrawBody()
    {
        var (msg, col) = StatusLine();
        Ui.Text(msg, 8, Hdr + 15, 14, col, true, anchor: Anchor.MidLeft, maxW: W - 16);
    }
}
