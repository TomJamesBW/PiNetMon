using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Records straight onto a chosen USB drive, then shows a results summary.</summary>
public sealed class CaptureScreen : Screen
{
    const string MirrorTip = "Tip: a switch only sends this port traffic to/from the Pi plus broadcasts. To see other devices, set up a mirror (SPAN) session on the switch with this port as the destination.";
    static string Subdir => CapReader.CaptureSubdir;
    List<string> ifaces = new();
    string ifc = "", expr = "";
    public Capture? Cap;
    List<UsbPart> drives = new();
    UsbPart? drive;
    (string Path, bool Ours)? mount;
    int idx, tick;
    (string Text, Rgb Colour)? msg;
    Button bIface = null!, bFilter = null!, bDrive = null!, bEject = null!, bGo = null!, bFiles = null!;
    R statR;
    LogView log = null!;
    ResultViews? rv;

    public CaptureScreen(App app) : base(app) { Title = "Packet Capture"; }

    protected override void Build()
    {
        int y = Hdr + M;
        ifaces = N.ListIfaces().Select(d => d.Name).Append("any").ToList();
        ifc = ifaces.Contains(App.Iface) ? App.Iface : ifaces[0];
        expr = Cfg.Str("capture_filter");
        int iw = 96;
        bIface = Add(new Button(new R(M, y, iw, 32), "", CycleIface, "chip", fontSize: 14));
        bFilter = Add(new Button(new R(2 * M + iw, y, W - 3 * M - iw, 32), "", EditFilter, "field", fontSize: 14, align: "left"));
        y += 32 + M;
        int ew = 92;
        bDrive = Add(new Button(new R(M, y, W - 3 * M - ew, 32), "", CycleDrive, "chip", fontSize: 13, align: "left"));
        bEject = Add(new Button(new R(W - M - ew, y, ew, 32), "Eject", Eject, fontSize: 14) { Icon = "eject" });
        y += 32 + M;
        int fw = 104;
        bGo = Add(new Button(new R(M, y, W - 3 * M - fw, 34), "Record to USB", Toggle, "primary", fontSize: 15) { Icon = "capture" });
        bFiles = Add(new Button(new R(W - M - fw, y, fw, 34), "Files", Files, fontSize: 14) { Icon = "file" });
        y += 34 + M;
        statR = new R(M, y, W - 2 * M, 18);
        y += 18 + M;
        log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 11, 2));
        log.Append(MirrorTip, T.WARN);
        log.Append("Captures are written straight to the USB drive (not the SD card) and summarised when you stop.", T.DIM);
        ScanDrives();
        Refresh();
        rv = new ResultViews(this, "capture", log, Data);
    }

    void ScanDrives()
    {
        drives = Capture.UsbPartitions();
        var want = Cfg.Str("capture_drive");
        var cur = drive?.Path;
        drive = drives.FirstOrDefault(d => d.Path == cur) ?? drives.FirstOrDefault(d => Capture.DriveLabel(d) == want) ?? drives.FirstOrDefault();
    }

    void CycleDrive()
    {
        if (Busy()) return;
        if (mount != null) { log.Append("Eject the current drive before switching.", T.WARN); return; }
        ScanDrives();
        if (drives.Count > 1 && drive != null)
        {
            int i = drives.FindIndex(d => d.Path == drive.Path);
            drive = drives[(i + 1) % drives.Count];
        }
        if (drive != null) Cfg.Set("capture_drive", Capture.DriveLabel(drive));
        msg = null;
        Refresh();
    }

    string EnsureMounted()
    {
        if (mount is { } m && (!m.Ours || N.Sh(new[] { "mountpoint", "-q", m.Path }, 5).Rc == 0)) return m.Path;
        if (drive == null) throw new IOException("no USB drive selected");
        mount = Capture.MountDrive(drive);
        return mount.Value.Path;
    }

    void Eject()
    {
        if (Busy()) { log.Append("Stop the recording first.", T.WARN); return; }
        if (mount == null)
        {
            ScanDrives();
            if (drive?.Mountpoint != null) mount = (drive.Mountpoint, false);
            else { msg = ("Nothing mounted: safe to remove.", T.GOOD); Refresh(); return; }
        }
        var (ok, m) = Capture.EjectDrive(mount.Value.Path);
        log.Append((ok ? "✓ " : "! ") + m, ok ? T.GOOD : T.WARN);
        if (ok) { mount = null; msg = (m, T.GOOD); ScanDrives(); }
        Refresh();
    }

    public override void OnExit()
    {
        if (Cap != null) { Cap.Stop("left screen"); Cap.Join(5000); }
        if (mount is { Ours: true } m) { Capture.EjectDrive(m.Path); mount = null; }   // never leave our own mount behind
    }

    string? DestDir() => mount is { } m ? Path.Combine(m.Path, Subdir) : null;

    void Refresh()
    {
        bIface.Label = $"{ifc} ▸";
        bFilter.Label = expr != "" ? $"Filter: {expr}" : "Filter: everything";
        if (drive != null)
        {
            long free = mount is { } m ? Capture.FreeBytes(m.Path) : drive.Size;
            var what = mount != null ? "free" : "drive";
            var n = drives.Count > 1 ? $" · 1 of {drives.Count}" : "";
            bDrive.Label = $"USB: {Capture.DriveLabel(drive)} · {drive.FsType} · {Capture.Human(free)} {what}{n} ▸";
        }
        else bDrive.Label = "No USB drive found: insert one, then tap to rescan ▸";
        bGo.Enabled = drive != null || Busy();
        bEject.Enabled = drive != null && !Busy();
        bFiles.Enabled = drive != null;
    }

    void CycleIface()
    {
        if (Busy()) return;
        ifc = ifaces[(ifaces.IndexOf(ifc) + 1) % ifaces.Count];
        Refresh();
    }

    void EditFilter()
    {
        if (Busy()) return;
        Keyboard("Capture filter (blank = everything)", expr, v =>
        {
            v = v.Trim();
            var err = v != "" ? Capture.CheckFilter(ifc, v) : null;
            if (err != null) { log.Append($"✗ Filter rejected: {err}", T.BAD); return; }
            expr = v;
            Cfg.Set("capture_filter", v);
            Refresh();
        }, allowEmpty: true);
    }

    bool Busy() => Cap is { Finished: false };

    void Toggle()
    {
        if (Busy()) { Cap!.Stop(); return; }
        if (drive == null)
        {
            ScanDrives(); Refresh();
            if (drive == null) { log.Append("Insert a USB drive (FAT32, exFAT, ext4 or NTFS) to record.", T.BAD); return; }
        }
        try { EnsureMounted(); }
        catch (IOException e) { log.Append($"✗ {e.Message}", T.BAD); return; }
        if (Capture.FreeBytes(mount!.Value.Path) < 64L << 20) { log.Append("✗ The USB drive is full (under 64 MB free).", T.BAD); return; }
        log.Clear();
        log.Append(MirrorTip, T.WARN);
        log.Append($"Recording {ifc}" + (expr != "" ? $" · filter: {expr}" : " · everything") + $" → {Capture.DriveLabel(drive!)}:/{Subdir}", T.HEAD);
        try { Cap = new Capture(ifc, expr, Cfg.Int("capture_max_mb", 1024), DestDir(), drive!.FsType); }
        catch (Exception e) { log.Append($"✗ {e.Message}", T.BAD); return; }
        idx = 0;
        msg = null;
        Cap.Start();
    }

    void Files()
    {
        if (Busy() || drive == null) return;
        try { EnsureMounted(); }
        catch (IOException e) { log.Append($"✗ {e.Message}", T.BAD); return; }
        App.Push(new CaptureFilesScreen(App, DestDir()!, Capture.DriveLabel(drive)));
    }

    public override bool Update()
    {
        bool changed = false, busy = Busy();
        var lbl = busy ? "Stop" : "Record to USB";
        if (lbl != bGo.Label)
        {
            bGo.Label = lbl; bGo.Style = busy ? "stop" : "primary"; bGo.Icon = busy ? "stop" : "capture";
            changed = true;
            Refresh();
            if (!busy && Cap != null)
            {
                var c = Cap;
                N.Sh(new[] { "sync" }, 30);
                if (c.Error != null) log.Append($"✗ {c.Error}", T.BAD);
                log.Append($"Saved {c.Packets} packets ({Capture.Human(c.Bytes)}) to {Capture.DriveLabel(drive!)}:/{Subdir}/{Path.GetFileName(c.Path)}" + (c.StopReason != "" ? $": {c.StopReason}" : ""), T.GOOD);
                if (c.Packets > 0 && File.Exists(c.Path)) App.Push(new CaptureResultsScreen(App, c.Path, Capture.DriveLabel(drive!), c.Iface, c.Expr));
            }
        }
        if (Cap != null)
        {
            List<string> fresh;
            lock (Cap.Lines) { fresh = idx <= Cap.Lines.Count ? Cap.Lines.Skip(idx).ToList() : Cap.Lines.ToList(); idx = Cap.Lines.Count; }
            if (fresh.Count > 0) { foreach (var line in fresh.TakeLast(300)) log.Append(line, Colour(line)); changed = true; }
            int t = (int)(App.Now() * 2);
            if (busy && t != tick) { tick = t; changed = true; }
        }
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    public override void OnResume() => Refresh();

    static Rgb? Colour(string line)
    {
        var l = line.ToLowerInvariant();
        if (l.StartsWith("arp") || l.Contains("who-has")) return T.WARN;
        if (l.Contains("icmp")) return T.HEAD;
        if (l.Contains(".53:") || l.Contains(".53 ") || l.Contains(" domain")) return T.GOOD;
        if (l.StartsWith("stp") || l.StartsWith("lldp") || l.StartsWith("cdp") || l.StartsWith("802.1") || l.Contains("llc")) return T.ACCENT;
        return null;
    }

    (List<Card>, string) Data()
    {
        var cards = new List<Card>();
        var c = Cap;
        if (c != null)
        {
            cards.Add(new Card(!c.Finished ? "RECORDING" : "CAPTURE STOPPED", $"{c.Packets:N0} packets", $"{c.Bytes:N0} bytes · {c.Elapsed():0}s · {c.Iface}", c.Error != null ? T.BAD : T.ACCENT));
            cards.Add(new Card("FILE", Path.GetFileName(c.Path), c.Error ?? (c.StopReason != "" ? c.StopReason : "Recording to selected USB drive"), c.Error != null ? T.WARN : T.HEAD));
            // Live counters are indicative decoded line counts, not complete protocol accounting.
            List<string> lines; lock (c.Lines) lines = c.Lines.ToList();
            var counts = new Counter<string>();
            foreach (var line in lines)
            {
                var l = line.ToLowerInvariant();
                counts.Inc(l.Contains("arp") ? "ARP" : l.Contains("icmp") ? "ICMP" : l.Contains("udp") ? "UDP" : l.Contains("tcp") ? "TCP" : "Other");
            }
            long total = Math.Max(1, counts.Values.Sum());
            cards.AddRange(counts.MostCommon().Select(kv => new Card($"LIVE DECODE SAMPLE · {kv.Key}", $"{kv.Count} lines", "Sample only; full protocol analysis appears after stop", T.HEAD, kv.Count / (double)total)));
        }
        var raw = "Live decoded packet listing (bounded display buffer; full packets saved to PCAP)\n" + string.Join("\n", log.Src.Select(l => l.Item1));
        var src = log.Src.Select(l => (l.Item1, l.Item2)).ToList();
        cards.AddRange(ResultViews.Alerts(src));
        if (cards.Count == 0) cards = ResultViews.Details(src);
        return (cards, raw);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var r = statR;
        var cap = Cap;
        if (msg is { } m && !Busy()) { Ui.Text(m.Text, r.X + 2, r.Y + 1, 12, m.Colour, true, maxW: r.W - 4); return; }
        if (cap == null)
        {
            var where = mount is { } mm ? $"{mm.Path}/{Subdir}" : "USB drive (mounted when you record)";
            Ui.Text($"Saves to {where}", r.X + 2, r.Y + 1, 11, T.DIM, maxW: r.W - 4);
            return;
        }
        int el = (int)cap.Elapsed();
        double pps = cap.Packets / Math.Max(1, cap.Elapsed());
        if (Busy())
        {
            bool on = (int)(App.Now() * 2) % 2 == 0;
            c.Circle(on ? T.BAD : T.PANEL2, r.X + 7, r.CenterY, 5);
            long free = mount is { } mm ? Capture.FreeBytes(mm.Path) : 0;
            Ui.Text($"{cap.Packets} pkts · {Capture.Human(cap.Bytes)} · {el / 60}:{el % 60:00} · {pps:0}/s · {Capture.Human(free)} free", r.X + 18, r.Y + 1, 12, T.FG, true, maxW: r.W - 20);
        }
        else Ui.Text($"Last: {cap.Packets} pkts · {Capture.Human(cap.Bytes)} · {el}s", r.X + 2, r.Y + 1, 12, T.DIM, true, maxW: r.W - 4);
    }
}

/// <summary>Captures on the USB drive; tap one to see its results.</summary>
public sealed class CaptureFilesScreen : Screen
{
    readonly string dir, label;
    public CaptureFilesScreen(App app, string directory, string label) : base(app) { Title = "Captures on USB"; dir = directory; this.label = label; }

    protected override void Build()
    {
        var list = Add(new ListView<Capture.CapFile>(new R(M, Hdr + M, W - 2 * M, H - Hdr - 2 * M), 40, Render, Open, "No captures on this drive yet"));
        list.SetItems(Capture.ListCaptures(dir).OrderByDescending(f => f.Mtime));
    }

    void Render(R r, Capture.CapFile f, bool pressed)
    {
        Ui.C.Card(r, 7, pressed ? T.PANEL2 : T.PANEL);
        Ui.TextF(T.Font(13, true), f.Name, T.FG, r.X + 8, r.Y + 4, Anchor.TopLeft, r.W - 16);
        Ui.TextF(T.Font(11), $"{Capture.Human(f.Size)} · {f.Mtime:yyyy-MM-dd HH:mm} · {label}:/{CapReader.CaptureSubdir}", T.DIM, r.X + 8, r.Y + 22, Anchor.TopLeft, r.W - 16);
    }

    void Open(Capture.CapFile f) => App.Push(new CaptureResultsScreen(App, f.Path, label));
}

/// <summary>Summary of a recorded capture: protocols, talkers, conversations, services, DNS, L2.</summary>
public sealed class CaptureResultsScreen : Screen
{
    readonly string path, label, capIface, expr;
    LogView log = null!;
    volatile Capture.Analysis? res;
    object? reader;
    double progress;
    volatile bool cancel;
    bool shown;
    int t;
    ResultViews? rv;
    N.ThreadJob? packetJob;

    public CaptureResultsScreen(App app, string path, string label = "", string iface = "", string expr = "") : base(app)
    {
        Title = "Capture results"; this.path = path; this.label = label; capIface = iface; this.expr = expr;
    }

    protected override void Build()
    {
        log = Add(new LogView(new R(M, Hdr + M, W - 2 * M, H - Hdr - 2 * M), 11, 4));
        log.Append($"Analysing {Path.GetFileName(path)}…", T.DIM);
        new Thread(Work) { IsBackground = true }.Start();
        rv = new ResultViews(this, "capture_results", log, Data);
        rv.OnRawShown = EnsurePacketOutput;
        rv.PacketVersion = () => packetJob?.Version ?? -1;
    }

    void Work()
    {
        var r = Capture.Analyze(path, progress: f => progress = f, cancel: () => cancel);
        if (!cancel && r.Error == null && r.Packets > 0)
        {
            // Summary beside the .pcap + capturereader.html at the drive root.
            try { lock (Storage.UsbIoLock) reader = CapReader.SaveSummary(path, r, capIface, expr, Cfg.Str("device_name")); }
            catch (Exception e) when (e is IOException or FormatException or UnauthorizedAccessException) { reader = e; }
        }
        res = r;
    }

    void EnsurePacketOutput()
    {
        if (packetJob != null) return;
        var p = path;
        packetJob = new N.ThreadJob(j =>
        {
            j.Emit("Decoded packet listing (first 1,000 packets). Full capture remains in the PCAP.", T.HEAD);
            var (rc, o) = N.Sh(new[] { "tcpdump", "-n", "-tttt", "-v", "-r", p, "-c", "1000" }, 20);
            j.Emit(o != "" ? o : $"tcpdump exited {rc}", rc == 0 ? T.FG : T.WARN);
        });
    }

    public override void OnExit() => cancel = true;

    public override bool Update()
    {
        bool changed = false;
        if (res != null && !shown) { shown = true; log.SetLines(Lines(res), false); changed = true; }
        else if (res == null && (int)(App.Now() * 4) != t) { t = (int)(App.Now() * 4); changed = true; }
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    static string Bar(double frac, int width = 10) { int full = (int)Math.Round(frac * width); return new string('█', full) + new string('·', width - full); }

    List<(string, Rgb?)> Lines(Capture.Analysis r)
    {
        var L = new List<(string, Rgb?)>();
        void Add(string s, Rgb? c = null) => L.Add((s, c));
        void Head(string s) { Add(""); Add($"── {s} ──", T.HEAD); }
        if (r.Error != null) { Add($"✗ {r.Error}", T.BAD); return L; }
        double dur = r.First != null ? r.Last!.Value - r.First.Value : 0;
        Add(Path.GetFileName(path), T.HEAD);
        if (label != "") Add($"on {label}:/{CapReader.CaptureSubdir}" + (capIface != "" ? $" · {capIface}" : "") + (expr != "" ? $" · filter '{expr}'" : ""), T.DIM);
        double rate = dur > 0 ? r.Bytes * 8 / dur / 1e6 : 0;
        Add($"{r.Packets:N0} packets · {Capture.Human(r.Bytes)} · {dur:0.0} s · avg {rate:0.00} Mbps · {(dur > 0 ? r.Packets / dur : 0):0} pkt/s");
        if (r.Truncated) Add($"(summary covers the first {r.Packets:N0} packets)", T.WARN);
        double total = Math.Max(1, r.Packets);
        var warn = new List<string>();
        if (r.Packets > 500 && r.Bcast / total > 0.2) warn.Add($"⚠ {100 * r.Bcast / total:0}% broadcast traffic: check for a loop or broadcast storm");
        if (r.Tcp > 50 && r.TcpRst / (double)r.Tcp > 0.05) warn.Add($"⚠ {r.TcpRst} TCP resets ({100.0 * r.TcpRst / r.Tcp:0}% of TCP): refused or blocked connections");
        if (r.TcpSyn > 200 && r.TcpSyn > r.Tcp * 0.5) warn.Add($"⚠ {r.TcpSyn} connection attempts: scanning or a failing service?");
        if (r.Proto.Get("malformed") > 0) warn.Add($"⚠ {r.Proto.Get("malformed")} malformed/truncated frames");
        foreach (var w in warn) Add(w, T.BAD);
        Head("Protocols");
        foreach (var (name, n) in r.Proto.MostCommon(8)) Add($"{name,-9}{Bar(n / total)} {100 * n / total,5:0.0}%  {n:N0} · {Capture.Human(r.ProtoBytes.Get(name))}");
        if (r.IpVer.Count > 0) Add("   " + string.Join(" · ", r.IpVer.MostCommon().Select(kv => $"{kv.Key} {kv.Count:N0}")), T.DIM);
        if (r.Talkers.Count > 0)
        {
            Head("Top talkers (bytes sent + received)");
            foreach (var (ip, b) in r.Talkers.MostCommon(6)) Add($"{ip,-16} {Capture.Human(b),9}  {100.0 * b / Math.Max(1, r.Bytes),4:0}%");
        }
        if (r.Convs.Count > 0)
        {
            Head("Top conversations");
            foreach (var ((a, b), byts) in r.Convs.MostCommon(5)) { Add($"{a} ↔ {b}"); Add($"    {r.ConvPkts.Get((a, b)):N0} pkts · {Capture.Human(byts)}", T.DIM); }
        }
        if (r.Services.Count > 0)
        {
            Head("Services (packets)");
            var items = r.Services.MostCommon(10);
            for (int i = 0; i < items.Count; i += 2) Add(string.Join("   ", items.Skip(i).Take(2).Select(kv => $"{kv.Key,-13}{kv.Count,7:N0}")));
        }
        if (r.Dns.Count > 0)
        {
            Head($"DNS names queried ({r.Dns.Count})");
            foreach (var (q, n) in r.Dns.MostCommon(8)) Add($"{n,5}  {q}");
        }
        if (r.Icmp.Count > 0) { Head("ICMP"); Add(string.Join("   ", r.Icmp.MostCommon(5).Select(kv => $"{kv.Key}: {kv.Count}"))); }
        Head("Layer 2");
        if (r.LinkType == 1) Add($"Unique MACs     {r.Macs.Count}");
        Add($"Broadcast       {r.Bcast:N0} ({100 * r.Bcast / total:0.0}%)");
        Add($"Multicast       {r.Mcast:N0} ({100 * r.Mcast / total:0.0}%)");
        Add($"ARP requests    {r.ArpReq:N0}");
        Add(r.Vlans.Count > 0 ? "VLAN tags       " + string.Join(", ", r.Vlans.OrderBy(k => k.Key).Select(kv => $"{kv.Key} ({kv.Value})")) : "VLAN tags       none (untagged / access port)");
        Add("");
        if (reader is Exception ex) Add($"! Couldn't update capturereader.html: {ex.Message}", T.WARN);
        else if (reader != null) Add("For packet-level detail open capturereader.html at the root of the drive in any browser (or the .pcap in Wireshark).", T.DIM);
        else Add("Open the .pcap in Wireshark for packet-level detail.", T.DIM);
        return L;
    }

    (List<Card>, string) Data()
    {
        var cards = new List<Card>();
        var r = res;
        if (r != null && r.Error == null)
        {
            double dur = r.First != null ? r.Last!.Value - r.First.Value : 0;
            cards.Add(new Card("CAPTURE TOTALS", $"{r.Packets:N0} packets · {Capture.Human(r.Bytes)}", $"{dur:0.00}s" + (r.Truncated ? " · analysis limit reached" : ""), T.HEAD));
            cards.AddRange(ResultViews.Alerts(log.Src.Select(l => (l.Item1, l.Item2))));
            double pk = Math.Max(1, r.Packets);
            cards.AddRange(r.Proto.MostCommon().Select(kv => new Card($"PROTOCOL · {kv.Key}", $"{100 * kv.Count / pk:0.0}%", $"{kv.Count:N0} packets · {Capture.Human(r.ProtoBytes.Get(kv.Key))}", T.ACCENT, kv.Count / pk)));
            cards.AddRange(r.Talkers.MostCommon(10).Select(kv => new Card("TOP TALKER · sent + received", kv.Key, Capture.Human(kv.Count), T.GOOD, kv.Count / (double)Math.Max(1, r.Bytes))));
            cards.AddRange(r.Convs.MostCommon(10).Select(kv => new Card("CONVERSATION", $"{kv.Key.Item1} ↔ {kv.Key.Item2}", Capture.Human(kv.Count), T.HEAD)));
            cards.AddRange(r.Services.MostCommon(10).Select(kv => new Card("SERVICE", kv.Key, $"{kv.Count:N0} packets", T.ACCENT)));
            cards.AddRange(r.Dns.MostCommon(10).Select(kv => new Card("DNS QUERY", kv.Key, $"{kv.Count} queries", T.HEAD)));
        }
        var raw = packetJob != null ? string.Join("\n", packetJob.Lines.All().Select(l => l.Text)) : "Switch to RAW to decode the saved capture.";
        if (packetJob is { Running: true }) raw += "\nDecoding…";
        if (cards.Count == 0) cards = ResultViews.Details(log.Src.Select(l => (l.Item1, l.Item2)));
        return (cards, raw);
    }

    public override void DrawOverlay()
    {
        if (res != null) return;
        var c = Ui.C;
        var r = rv != null && rv.Graph.Visible ? rv.Graph.Rect : log.Rect;
        var bar = new R(r.X + 20, r.CenterY, r.W - 40, 8);
        c.Rect(T.PANEL2, bar, 0, 4);
        c.Rect(T.ACCENT, new R(bar.X, bar.Y, (int)(bar.W * progress), 8), 0, 4);
    }
}
