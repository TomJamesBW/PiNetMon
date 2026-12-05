using System.Diagnostics;
using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

public sealed record UsbPart(string Path, string Label, string FsType, long Size, string? Mountpoint)
{
    public JsonObject ToJson(string kind = "usb") => new() { ["kind"] = kind, ["path"] = Path, ["label"] = Label, ["fstype"] = FsType, ["size"] = Size, ["mountpoint"] = Mountpoint };
    public static UsbPart FromJson(JsonObject o) => new(N.S(o, "path"), N.S(o, "label"), N.S(o, "fstype"), o["size"] is JsonValue v && v.TryGetValue<long>(out var s) ? s : 0, o["mountpoint"] is JsonValue m ? m.ToString() : null);
}

/// <summary>Counts packets in a pcap byte stream as it arrives.</summary>
public sealed class PcapCounter
{
    readonly List<byte> buf = new();
    bool header, little = true;
    public long Packets;

    public void Feed(ReadOnlySpan<byte> data)
    {
        buf.AddRange(data.ToArray());
        if (!header)
        {
            if (buf.Count < 24) return;
            little = buf[0] == 0xd4 || buf[0] == 0x4d;
            buf.RemoveRange(0, 24);
            header = true;
        }
        int pos = 0;
        while (buf.Count - pos >= 16)
        {
            uint incl = little ? (uint)(buf[pos + 8] | buf[pos + 9] << 8 | buf[pos + 10] << 16 | buf[pos + 11] << 24) : (uint)(buf[pos + 8] << 24 | buf[pos + 9] << 16 | buf[pos + 10] << 8 | buf[pos + 11]);
            if (buf.Count - pos < 16 + incl) break;
            pos += 16 + (int)incl;
            Packets++;
        }
        buf.RemoveRange(0, pos);
    }
}

/// <summary>Packet capture (tcpdump) with a live decoded view, written straight to a USB drive (capture.py).</summary>
public sealed class Capture
{
    public const string MountPoint = "/media/netmon-usb";
    public static readonly string[] CaptureDirs = { "/var/lib/netmon/captures", System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".local/share/netmon/captures") };

    public static string CaptureDir()
    {
        foreach (var d in CaptureDirs)
            try { Directory.CreateDirectory(d); return d; } catch { }
        return "/tmp";
    }

    public sealed record CapFile(string Name, string Path, long Size, DateTime Mtime);

    public static List<CapFile> ListCaptures(string? d = null)
    {
        d ??= CaptureDir();
        if (!Directory.Exists(d)) return new();
        return Directory.GetFiles(d, "*.pcap").OrderBy(f => f, StringComparer.Ordinal).Select(p => new CapFile(System.IO.Path.GetFileName(p), p, new FileInfo(p).Length, File.GetLastWriteTime(p))).ToList();
    }

    public static string Human(double n)
    {
        foreach (var u in new[] { "B", "KB", "MB", "GB" })
        {
            if (n < 1024 || u == "GB") return u == "B" ? $"{n:0} {u}" : $"{n:0.0} {u}";
            n /= 1024;
        }
        return $"{n:0.0} GB";
    }

    /// <summary>null if tcpdump accepts the filter, else its error message.</summary>
    public static string? CheckFilter(string iface, string expr)
    {
        if (expr.Trim() == "") return null;
        var (rc, o) = N.Sh(new[] { "tcpdump", "-i", iface, "-d", expr }, 10);
        if (rc == 0) return null;
        var lines = o.Trim().Split('\n').Where(l => l.Trim() != "").ToList();
        return (lines.Count > 0 ? lines[^1] : $"tcpdump exit {rc}").Replace("tcpdump: ", "");
    }

    public readonly string Iface, Expr, Path, DestDir;
    readonly long maxBytes;
    public readonly List<string> Lines = new();
    public long Bytes;
    public readonly PcapCounter Counter = new();
    public string? Error;
    public readonly List<string> Notes = new();
    public string StopReason = "";
    public readonly DateTime Started = DateTime.UtcNow;
    public DateTime? Ended;
    public volatile bool Cancel, Finished;
    public volatile int Version;
    Process? p1, p2;
    Thread? thread;

    public long Packets => Counter.Packets;
    public double Elapsed() => ((Ended ?? DateTime.UtcNow) - Started).TotalSeconds;

    public Capture(string iface, string expr = "", int maxMb = 1024, string? destDir = null, string fstype = "")
    {
        Iface = iface; Expr = expr.Trim();
        maxBytes = (long)maxMb * 1024 * 1024;
        if (fstype is "vfat" or "msdos" or "fat" or "fat32") maxBytes = Math.Min(maxBytes, 4000L * 1024 * 1024);   // FAT32 file-size limit
        DestDir = destDir ?? CaptureDir();
        Directory.CreateDirectory(DestDir);
        Path = System.IO.Path.Combine(DestDir, $"capture-{DateTime.Now:yyyyMMdd-HHmmss}-{iface}-{Guid.NewGuid().ToString("N")[..8]}.pcap");
    }

    public void Start() { thread = new Thread(Run) { IsBackground = true, Name = "capture" }; thread.Start(); }
    public void Join(int ms) => thread?.Join(ms);

    public void Stop(string reason = "stopped")
    {
        if (!Cancel) StopReason = reason;
        Cancel = true;
        try { if (p1 is { HasExited: false }) N.Kill(p1.Id, N.SIGINT); } catch { }
    }

    static ProcessStartInfo Psi(IEnumerable<string> args, bool stdin)
    {
        var a = args.ToList();
        var psi = new ProcessStartInfo(a[0]) { RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = stdin, UseShellExecute = false };
        foreach (var x in a.Skip(1)) psi.ArgumentList.Add(x);
        return psi;
    }

    void Run()
    {
        try { RunInner(); }
        catch (IOException e) { Error = $"write failed ({e.Message}); was the USB drive removed or full?"; Stop("write error"); }
        catch (Exception e) { Error = e.Message; }
        finally { FinishProcesses(); }
        Ended = DateTime.UtcNow;
        Finished = true;
        Version++;
    }

    void FinishProcesses()
    {
        try { if (p1 is { HasExited: false } && !Cancel) Stop(StopReason != "" ? StopReason : "capture ended"); } catch { }
        try { p2?.StandardInput.Close(); } catch { }
        foreach (var p in new[] { p1, p2 })
        {
            if (p == null) continue;
            try { if (!p.WaitForExit(2000)) { p.Kill(); p.WaitForExit(); } } catch { }
        }
    }

    void RunInner()
    {
        if (Cancel) return;
        var cmd = new List<string> { "tcpdump", "-i", Iface, "-U", "-s", "0", "-w", "-" };
        if (Expr != "") cmd.Add(Expr);
        if (N.Which("tcpdump") == null) { Error = "tcpdump is not installed (re-run install.sh)"; return; }
        p1 = Process.Start(Psi(cmd, false))!;
        p2 = Process.Start(Psi(new[] { "tcpdump", "-n", "-l", "-q", "-t", "-r", "-" }, true))!;
        if (Cancel) Stop(StopReason);
        p2.OutputDataReceived += (_, e) =>
        {
            if (e.Data == null) return;
            lock (Lines) { Lines.Add(e.Data); if (Lines.Count > 2000) Lines.RemoveRange(0, 500); }
            Version++;
        };
        p2.BeginOutputReadLine();
        p2.ErrorDataReceived += (_, _) => { };
        p2.BeginErrorReadLine();
        p1.ErrorDataReceived += (_, e) => ReadError(e.Data);
        p1.BeginErrorReadLine();
        var src = p1.StandardOutput.BaseStream;
        var sink = p2.StandardInput.BaseStream;
        var buf = new byte[65536];
        using (var f = new FileStream(Path, FileMode.CreateNew, FileAccess.Write))
        {
            while (true)
            {
                int n = src.Read(buf, 0, buf.Length);
                if (n <= 0) break;
                f.Write(buf, 0, n);
                f.Flush();
                long before = Bytes;
                Bytes += n;
                Counter.Feed(buf.AsSpan(0, n));
                try { sink.Write(buf, 0, n); sink.Flush(); } catch { }
                Version++;
                if (Bytes >= maxBytes && !Cancel) Stop($"size limit {Human(maxBytes)} reached");
                if (Bytes / (4 << 20) != before / (4 << 20))
                {
                    try { if (new DriveInfo(DestDir).AvailableFreeSpace < 64 << 20 && !Cancel) Stop("disk nearly full"); } catch { }
                }
            }
        }
        p1.WaitForExit();
        try { p2.StandardInput.Close(); } catch { }
        p2.WaitForExit(10000);
        if (p1.ExitCode is not (0 or 130 or 2) && Bytes <= 24 && Error == null) Error = $"tcpdump exited {p1.ExitCode}";
    }

    static readonly string[] ErrorHints = { "syntax error", "no such device", "permission", "not permitted", "doesn't exist", "can't parse", "that device", "error", "not supported" };

    void ReadError(string? raw)
    {
        if (raw == null) return;
        var line = raw.Trim().Replace("tcpdump: ", "");
        if (line == "" || line.Contains("packets captured") || line.Contains("packets received")) return;
        if (line.Contains("dropped by kernel"))
        {
            if (!line.StartsWith("0 ")) StopReason = (StopReason != "" ? StopReason + "; " : "") + line;
            return;
        }
        var low = line.ToLowerInvariant();
        if (ErrorHints.Any(low.Contains) && !low.Contains("warning")) Error = line;
        else lock (Notes) Notes.Add(line);
        Version++;
    }

    // ---------------------------------------------------------------- USB storage
    public static List<UsbPart> UsbPartitions(JsonNode? lsblk = null)
    {
        if (lsblk == null)
        {
            var (_, o) = N.Sh(new[] { "lsblk", "-J", "-b", "-o", "NAME,PATH,TRAN,RM,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT" }, 5);
            lsblk = N.Json(o);
            if (lsblk == null) return new();
        }
        var outp = new List<UsbPart>();
        if (lsblk["blockdevices"] is not JsonArray disks) return outp;
        foreach (var disk in disks)
        {
            if (disk == null) continue;
            var rm = disk["rm"];
            bool removable = rm is JsonValue rv && (rv.TryGetValue<bool>(out var b) ? b : rv.ToString() is "1" or "true");
            bool usb = N.S(disk, "tran") == "usb" || removable && !N.S(disk, "name").StartsWith("mmcblk");
            if (!usb) continue;
            var parts = disk["children"] is JsonArray ch && ch.Count > 0 ? ch.ToList() : N.S(disk, "fstype") != "" ? new List<JsonNode?> { disk } : new();
            foreach (var p in parts)
            {
                if (p == null) continue;
                var fs = N.S(p, "fstype");
                if (fs is "" or "swap" or "LVM2_member" or "crypto_LUKS" or "null") continue;
                var mpNode = p["mountpoint"];
                string? mp = mpNode is JsonValue mv && mv.TryGetValue<string>(out var ms) ? ms : null;
                if (mp is "/" or "/boot" or "/boot/firmware") continue;
                long size = p["size"] is JsonValue sv ? (sv.TryGetValue<long>(out var l) ? l : long.TryParse(sv.ToString(), out l) ? l : 0) : 0;
                var path = N.S(p, "path");
                var label = N.S(p, "label");
                outp.Add(new UsbPart(path != "" && path != "null" ? path : "/dev/" + N.S(p, "name"), label == "null" ? "" : label, fs, size, mp));
            }
        }
        return outp;
    }

    public static string DriveLabel(UsbPart p) => p.Label != "" ? p.Label : System.IO.Path.GetFileName(p.Path);

    /// <summary>Make sure the partition is mounted. Returns (mountpoint, mounted by us).</summary>
    public static (string, bool) MountDrive(UsbPart part)
    {
        lock (Storage.UsbIoLock)
        {
            if (part.Mountpoint != null && !part.Mountpoint.StartsWith("/run/netmon/report-usb/")) return (part.Mountpoint, false);
            Directory.CreateDirectory(MountPoint);
            if (N.Sh(new[] { "mountpoint", "-q", MountPoint }, 5).Rc == 0) N.Sh(new[] { "umount", MountPoint }, 20);
            bool fat = part.FsType is "vfat" or "exfat" or "ntfs";
            var (rc, o) = N.Sh(new[] { "mount", "-o", fat ? "uid=0,gid=0,umask=000" : "defaults", part.Path, MountPoint }, 20);
            if (rc != 0 && part.FsType == "ntfs") (rc, o) = N.Sh(new[] { "mount", "-t", "ntfs3", part.Path, MountPoint }, 20);
            if (rc != 0) throw new IOException($"could not mount {part.Path} ({part.FsType}): {Reports.Tail(o.Trim(), 80)}");
            return (MountPoint, true);
        }
    }

    /// <summary>sync + unmount. Returns (ok, message).</summary>
    public static (bool, string) EjectDrive(string mountpoint)
    {
        if (mountpoint == SmbShare.Mount && SmbShare.Active()) return (false, "Shared over SMB: turn off Device > Host SMB first.");
        lock (Storage.UsbIoLock)
        {
            var paths = UsbPartitions().Where(p => p.Mountpoint == mountpoint).Select(p => p.Path).ToList();
            N.Sh(new[] { "sync" }, 60);
            var (rc, o) = N.Sh(new[] { "umount", mountpoint }, 30);
            if (rc == 0) { Storage.EjectedPaths.UnionWith(paths); return (true, "USB drive ejected: safe to remove."); }
            return (false, $"Could not unmount ({Reports.Tail(o.Trim(), 60)}). Wait a moment and try again.");
        }
    }

    public static long FreeBytes(string path)
    {
        try { return new DriveInfo(path).AvailableFreeSpace; } catch { return 0; }
    }

    // ---------------------------------------------------------------- pcap analysis
    static readonly Dictionary<int, string> ServicePorts = new()
    {
        [20] = "ftp-data", [21] = "ftp", [22] = "ssh", [23] = "telnet", [25] = "smtp", [53] = "dns", [67] = "dhcp", [68] = "dhcp", [69] = "tftp", [80] = "http",
        [88] = "kerberos", [110] = "pop3", [123] = "ntp", [135] = "msrpc", [137] = "netbios-ns", [138] = "netbios-dgm", [139] = "netbios", [143] = "imap",
        [161] = "snmp", [162] = "snmp-trap", [389] = "ldap", [443] = "https", [445] = "smb", [465] = "smtps", [500] = "ike", [514] = "syslog", [515] = "lpd",
        [554] = "rtsp", [587] = "smtp-sub", [631] = "ipp", [636] = "ldaps", [853] = "dns-tls", [993] = "imaps", [995] = "pop3s", [1194] = "openvpn",
        [1433] = "mssql", [1812] = "radius", [1813] = "radius-acct", [1883] = "mqtt", [1900] = "ssdp", [3268] = "ldap-gc", [3306] = "mysql", [3389] = "rdp",
        [3478] = "stun", [3702] = "ws-discovery", [4500] = "ipsec-nat", [5060] = "sip", [5061] = "sips", [5353] = "mdns", [5355] = "llmnr", [5432] = "postgres",
        [5900] = "vnc", [5985] = "winrm", [8080] = "http-alt", [8443] = "https-alt", [9100] = "jetdirect",
    };
    static readonly Dictionary<int, string> IcmpTypes = new() { [0] = "echo reply", [3] = "unreachable", [5] = "redirect", [8] = "echo request", [11] = "time exceeded" };

    public sealed class Analysis
    {
        public long Packets, Bytes, Bcast, Mcast, ArpReq, TcpSyn, TcpRst, Tcp;
        public double? First, Last;
        public bool Truncated;
        public Counter<string> Proto = new(), ProtoBytes = new(), IpVer = new(), Talkers = new(), Services = new(), Dns = new(), Icmp = new();
        public Counter<(string, string)> Convs = new(), ConvPkts = new();
        public Counter<int> Vlans = new();
        public HashSet<string> Macs = new();
        public uint? LinkType;
        public string? Error;
    }

    static string Svc(string l4, int sport, int dport)
    {
        foreach (var p in new[] { Math.Min(sport, dport), Math.Max(sport, dport) })
            if (ServicePorts.TryGetValue(p, out var name)) return l4 == "UDP" && p == 443 ? "quic" : name;
        int lo = Math.Min(sport, dport);
        return lo < 1024 ? $"{l4.ToLowerInvariant()}/{lo}" : $"{l4.ToLowerInvariant()} high ports";
    }

    static string? DnsQname(ReadOnlySpan<byte> b)
    {
        try
        {
            if ((b[2] & 0x80) != 0) return null;
            int i = 12;
            var labels = new List<string>();
            while (b[i] != 0) { int ln = b[i]; labels.Add(System.Text.Encoding.ASCII.GetString(b.Slice(i + 1, ln))); i += 1 + ln; }
            return string.Join(".", labels).ToLowerInvariant();
        }
        catch (Exception) { return null; }
    }

    static int U16(ReadOnlySpan<byte> b, int o) => b[o] << 8 | b[o + 1];

    public static Analysis Analyze(string path, long limit = 300000, Action<double>? progress = null, Func<bool>? cancel = null)
    {
        var r = new Analysis();
        long size = new FileInfo(path).Length;
        using var f = File.OpenRead(path);
        var gh = new byte[24];
        if (f.Read(gh, 0, 24) < 24) { r.Error = "empty capture"; return r; }
        bool le, nano;
        if (gh[0] == 0xd4 && gh[1] == 0xc3 && gh[2] == 0xb2 && gh[3] == 0xa1) { le = true; nano = false; }
        else if (gh[0] == 0x4d && gh[1] == 0x3c && gh[2] == 0xb2 && gh[3] == 0xa1) { le = true; nano = true; }
        else if (gh[0] == 0xa1 && gh[1] == 0xb2 && gh[2] == 0xc3 && gh[3] == 0xd4) { le = false; nano = false; }
        else if (gh[0] == 0xa1 && gh[1] == 0xb2 && gh[2] == 0x3c && gh[3] == 0x4d) { le = false; nano = true; }
        else { r.Error = "not a pcap file (pcapng is not supported)"; return r; }
        uint U32(byte[] b, int o) => le ? BitConverter.ToUInt32(b, o) : (uint)(b[o] << 24 | b[o + 1] << 16 | b[o + 2] << 8 | b[o + 3]);
        uint lt = U32(gh, 20) & 0x0FFFFFFF;
        r.LinkType = lt;
        var h = new byte[16];
        long pos = 24;
        var data = new byte[262144];
        while (true)
        {
            if (f.Read(h, 0, 16) < 16) break;
            uint tsS = U32(h, 0), tsF = U32(h, 4), incl = U32(h, 8), orig = U32(h, 12);
            if (incl > data.Length) data = new byte[incl];
            int got = 0;
            while (got < incl) { int n = f.Read(data, got, (int)incl - got); if (n <= 0) break; got += n; }
            if (got < incl) break;
            pos += 16 + incl;
            double ts = tsS + tsF / (nano ? 1e9 : 1e6);
            r.First ??= ts;
            r.Last = ts;
            r.Packets++;
            r.Bytes += orig;
            try { One(r, lt, data.AsSpan(0, (int)incl), orig); }
            catch (Exception e) when (e is IndexOutOfRangeException or ArgumentOutOfRangeException or ArgumentException) { r.Proto.Inc("malformed"); }
            if (r.Packets % 5000 == 0)
            {
                progress?.Invoke(pos / (double)Math.Max(1, size));
                if (cancel?.Invoke() == true) break;
            }
            if (r.Packets >= limit) { r.Truncated = true; break; }
        }
        return r;
    }

    static void Count(Analysis r, string label, long orig) { r.Proto.Inc(label); r.ProtoBytes.Inc(label, orig); }

    static void One(Analysis r, uint lt, ReadOnlySpan<byte> d, long orig)
    {
        int? pkttype = null;
        int et, off;
        if (lt == 1)
        {
            var dst = d[..6];
            r.Macs.Add(Discovery.Mac(d.Slice(6, 6)));
            if (dst.ToArray().All(x => x == 0xff)) r.Bcast++;
            else if ((dst[0] & 1) != 0) r.Mcast++;
            et = U16(d, 12); off = 14;
            while (et is 0x8100 or 0x88A8 or 0x9100) { r.Vlans.Inc(U16(d, off) & 0xFFF); et = U16(d, off + 2); off += 4; }
            if (et <= 1500)
            {
                var llc = d.Slice(off, Math.Min(8, d.Length - off));
                if (dst.SequenceEqual(new byte[] { 0x01, 0x80, 0xc2, 0, 0, 0 }) || llc.Length >= 2 && llc[0] == 0x42 && llc[1] == 0x42) { Count(r, "STP", orig); return; }
                if (llc.Length >= 8 && llc[0] == 0xaa && llc[1] == 0xaa && llc[2] == 3 && llc[3] == 0 && llc[4] == 0 && llc[5] == 0x0c)
                {
                    int pid = U16(llc, 6);
                    Count(r, pid switch { 0x2000 => "CDP", 0x2004 => "DTP", 0x010B => "STP", 0x2003 => "VTP", _ => "Cisco L2" }, orig);
                    return;
                }
                Count(r, "LLC", orig);
                return;
            }
        }
        else if (lt == 113) { pkttype = U16(d, 0); et = U16(d, 14); off = 16; }
        else if (lt == 276) { et = U16(d, 0); off = 20; pkttype = d[10]; }
        else if (lt is 101 or 12 or 14) { et = d[0] >> 4 == 6 ? 0x86DD : 0x0800; off = 0; }
        else { Count(r, $"linktype {lt}", orig); return; }
        if (pkttype == 1) r.Bcast++;
        else if (pkttype == 2) r.Mcast++;
        var p = d[off..];
        switch (et)
        {
            case 0x0806: if (p.Length >= 8 && U16(p, 6) == 1) r.ArpReq++; Count(r, "ARP", orig); return;
            case 0x88CC: Count(r, "LLDP", orig); return;
            case 0x888E: Count(r, "802.1X", orig); return;
            case 0x8809: Count(r, "LACP", orig); return;
        }
        int proto; string src, dst2; ReadOnlySpan<byte> l4;
        if (et == 0x0800)
        {
            r.IpVer.Inc("IPv4");
            int ihl = (p[0] & 0x0F) * 4;
            proto = p[9];
            src = new IPAddress(p.Slice(12, 4).ToArray()).ToString(); dst2 = new IPAddress(p.Slice(16, 4).ToArray()).ToString();
            int frag = U16(p, 6) & 0x1FFF;
            l4 = frag == 0 ? p[ihl..] : ReadOnlySpan<byte>.Empty;
        }
        else if (et == 0x86DD)
        {
            r.IpVer.Inc("IPv6");
            proto = p[6];
            src = new IPAddress(p.Slice(8, 16).ToArray()).ToString(); dst2 = new IPAddress(p.Slice(24, 16).ToArray()).ToString();
            l4 = p[40..];
        }
        else { Count(r, $"EtherType 0x{et:x4}", orig); return; }
        r.Talkers.Inc(src, orig);
        if (dst2 != src) r.Talkers.Inc(dst2, orig);
        var key = string.CompareOrdinal(src, dst2) <= 0 ? (src, dst2) : (dst2, src);
        r.Convs.Inc(key, orig);
        r.ConvPkts.Inc(key);
        if (proto is 6 or 17 && l4.Length >= 4)
        {
            var name = proto == 6 ? "TCP" : "UDP";
            int sport = U16(l4, 0), dport = U16(l4, 2);
            r.Services.Inc(Svc(name, sport, dport));
            if (proto == 6 && l4.Length >= 14)
            {
                r.Tcp++;
                int fl = l4[13];
                if ((fl & 0x02) != 0 && (fl & 0x10) == 0) r.TcpSyn++;
                if ((fl & 0x04) != 0) r.TcpRst++;
            }
            if (proto == 17 && (sport == 53 || dport == 53) && l4.Length > 20)
            {
                var q = DnsQname(l4[8..]);
                if (q != null) r.Dns.Inc(q);
            }
            Count(r, name, orig);
            return;
        }
        if (proto == 1)
        {
            r.Icmp.Inc(l4.Length > 0 ? IcmpTypes.GetValueOrDefault(l4[0], $"type {l4[0]}") : "type ?");
            Count(r, "ICMP", orig);
            return;
        }
        if (proto == 58) { Count(r, "ICMPv6", orig); return; }
        Count(r, proto switch { 2 => "IGMP", 47 => "GRE", 50 => "ESP", 89 => "OSPF", 112 => "VRRP", _ => $"IP proto {proto}" }, orig);
    }
}

/// <summary>Offline capture reader for USB drives: summary JSON beside each pcap + capturereader.html (capreader.py).</summary>
public static class CapReader
{
    public const string SchemaName = "pinetmon.capture_summary";
    public const string CaptureSubdir = "netmon-captures";
    const string Suffix = ".summary.json";
    static string Reader => Path.Combine(AppContext.BaseDirectory, "assets", "capturereader.html");
    const string ReaderName = "capturereader.html";
    const int MaxSummaryBytes = 512 * 1024, MaxCaptures = 500, MaxEmbeddedBytes = 20 * 1024 * 1024, Top = 25;

    static JsonArray Pairs<TK>(Counter<TK> c, int n = Top) where TK : notnull =>
        new(c.MostCommon(n).Select(kv => (JsonNode?)new JsonArray(JsonValue.Create(kv.Key.ToString()), kv.Count)).ToArray());

    public static JsonObject SummaryFromAnalysis(Capture.Analysis r) => new()
    {
        ["packets"] = r.Packets, ["bytes"] = r.Bytes, ["first"] = r.First, ["last"] = r.Last, ["truncated"] = r.Truncated, ["linktype"] = r.LinkType, ["error"] = r.Error,
        ["proto"] = new JsonArray(r.Proto.MostCommon(Top).Select(kv => (JsonNode?)new JsonArray(kv.Key, kv.Count, r.ProtoBytes.Get(kv.Key))).ToArray()),
        ["ipver"] = Pairs(r.IpVer), ["talkers"] = Pairs(r.Talkers),
        ["convs"] = new JsonArray(r.Convs.MostCommon(Top).Select(kv => (JsonNode?)new JsonArray(kv.Key.Item1, kv.Key.Item2, kv.Count, r.ConvPkts.Get(kv.Key))).ToArray()),
        ["services"] = Pairs(r.Services), ["dns"] = Pairs(r.Dns, 50), ["dns_names"] = r.Dns.Count, ["icmp"] = Pairs(r.Icmp),
        ["vlans"] = new JsonArray(r.Vlans.OrderBy(k => k.Key).Select(kv => (JsonNode?)new JsonArray(kv.Key, kv.Value)).ToArray()),
        ["macs"] = r.Macs.Count, ["bcast"] = r.Bcast, ["mcast"] = r.Mcast, ["arp_req"] = r.ArpReq, ["tcp"] = r.Tcp, ["tcp_syn"] = r.TcpSyn, ["tcp_rst"] = r.TcpRst,
    };

    public static string SummaryPath(string pcap) => pcap + Suffix;

    public static string? DriveRoot(string pcap)
    {
        var folder = new DirectoryInfo(Path.GetDirectoryName(Path.GetFullPath(pcap))!);
        return folder.Name == CaptureSubdir ? folder.Parent?.FullName : null;
    }

    public static JsonObject ValidateSummary(JsonObject doc)
    {
        if (N.S(doc, "schema") != SchemaName || doc["schema_version"]?.GetValue<int>() != 1) throw new FormatException("not a PiNetMon capture summary");
        if (doc["file"] is not JsonValue fv || !fv.TryGetValue<string>(out _) || doc["size"] is not JsonValue sv || !sv.TryGetValue<long>(out _)) throw new FormatException("summary has no file details");
        if (doc["summary"] is not JsonObject s || s["packets"] is not JsonValue pv || !pv.TryGetValue<long>(out _)) throw new FormatException("summary has no results");
        return doc;
    }

    public static string? SaveSummary(string pcap, Capture.Analysis analysis, string iface = "", string expr = "", string deviceName = "")
    {
        var fi = new FileInfo(pcap);
        JsonObject previous = new();
        try { previous = JsonNode.Parse(File.ReadAllText(SummaryPath(pcap)))!.AsObject(); } catch { }
        var doc = new JsonObject
        {
            ["schema"] = SchemaName, ["schema_version"] = 1, ["file"] = fi.Name, ["size"] = fi.Length,
            ["mtime"] = new DateTimeOffset(fi.LastWriteTimeUtc).ToUnixTimeSeconds(),
            ["iface"] = iface != "" ? iface : N.S(previous, "iface"), ["filter"] = expr != "" ? expr : N.S(previous, "filter"),
            ["device"] = new JsonObject { ["name"] = deviceName != "" ? deviceName : N.S(previous["device"], "name", "PiNetMon"), ["version"] = UI.App.Version },
            ["analysed_at"] = Reports.UtcNow(), ["summary"] = SummaryFromAnalysis(analysis),
        };
        ValidateSummary(doc);
        Reports.Atomic(SummaryPath(pcap), System.Text.Encoding.UTF8.GetBytes(doc.ToJsonString(new JsonSerializerOptions { WriteIndented = true })));
        var root = DriveRoot(pcap);
        return root != null ? RefreshReader(root) : null;
    }

    public static bool HasCaptures(string root)
    {
        try { var d = Reports.Inside(root, CaptureSubdir); return Directory.Exists(d) && Directory.GetFiles(d, "*.pcap").Length > 0; }
        catch { return false; }
    }

    static (List<JsonObject>, List<string>) LoadCaptures(string root)
    {
        var directory = Reports.Inside(root, CaptureSubdir);
        var captures = new List<JsonObject>(); var warnings = new List<string>();
        long used = 0;
        if (!Directory.Exists(directory)) return (captures, warnings);
        var pcaps = Directory.GetFiles(directory, "*.pcap").Where(p => new FileInfo(p).LinkTarget == null).OrderByDescending(p => File.GetLastWriteTimeUtc(p)).ToList();
        foreach (var pcap in pcaps)
        {
            if (captures.Count >= MaxCaptures) { warnings.Add($"Only the newest {MaxCaptures} captures are listed."); break; }
            var fi = new FileInfo(pcap);
            var entry = new JsonObject { ["file"] = fi.Name, ["size"] = fi.Length, ["mtime"] = new DateTimeOffset(fi.LastWriteTimeUtc).ToUnixTimeSeconds() };
            var side = SummaryPath(pcap);
            if (File.Exists(side) && new FileInfo(side).LinkTarget == null)
            {
                try
                {
                    if (new FileInfo(side).Length > MaxSummaryBytes) throw new FormatException("summary exceeds 512 KB");
                    var data = File.ReadAllBytes(side);
                    var doc = ValidateSummary(JsonNode.Parse(data)!.AsObject());
                    if (N.S(doc, "file") != fi.Name || doc["size"]!.GetValue<long>() != fi.Length) throw new FormatException("summary is out of date (the capture changed)");
                    if (used + data.Length > MaxEmbeddedBytes) throw new FormatException("reader size limit reached");
                    used += data.Length;
                    foreach (var k in new[] { "iface", "filter", "device", "analysed_at", "summary" })
                        if (doc[k] != null) entry[k] = doc[k]!.DeepClone();
                }
                catch (Exception e) when (e is IOException or FormatException or JsonException or InvalidOperationException) { warnings.Add(fi.Name + ": " + e.Message); }
            }
            captures.Add(entry);
        }
        return (captures, warnings);
    }

    public static string RefreshReader(string root)
    {
        if (!Directory.Exists(root)) throw new IOException("Storage is not available");
        var (captures, warnings) = LoadCaptures(root);
        var payload = Reports.EmbedJson(new JsonObject
        {
            ["reader_version"] = 1,
            ["captures"] = new JsonArray(captures.Select(c => (JsonNode?)c).ToArray()),
            ["warnings"] = new JsonArray(warnings.Select(w => (JsonNode?)w).ToArray()),
        });
        var document = System.Text.Encoding.UTF8.GetBytes(File.ReadAllText(Reader).Replace("__PINETMON_CAPTURES__", payload));
        var target = Reports.Inside(root, ReaderName);
        if (new FileInfo(target).LinkTarget != null || !File.Exists(target) || !File.ReadAllBytes(target).SequenceEqual(document)) Reports.Atomic(target, document);
        return target;
    }
}
