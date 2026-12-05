using System.Net;
using System.Net.Sockets;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Native;

namespace PiNetMon.Tools;

public sealed class Host
{
    public string Ip = "", Mac = "", Vendor = "", Workgroup = "", NbUser = "", Name = "";
    public Dictionary<string, string> Names = new();
    public List<int> Ports = new();
    public double? Rtt;
    public double First;
    public bool IsGateway, IsSelf;
    public List<string> Hints = new();
    public object Plain() => new { ip = Ip, mac = Mac, vendor = Vendor, names = Names, ports = Ports, rtt = Rtt, is_gateway = IsGateway, is_self = IsSelf, workgroup = Workgroup, nb_user = NbUser, hints = Hints, name = Name };
}

/// <summary>Subnet discovery: ARP sweep (local) or ping sweep (routed), then names, vendors and hints (netscan.py).</summary>
public sealed class NetScan
{
    public const int MaxHosts = 4096;
    public static readonly int[] QuickPorts = { 22, 53, 80, 443, 445, 515, 554, 631, 3389, 8080, 9100, 5900 };
    static readonly (string[] Keys, string Label)[] VendorHints =
    {
        (new[] { "ricoh", "kyocera", "canon", "brother", "epson", "lexmark", "xerox", "konica", "sharp", "zebra", "hewlett packard", "hp inc" }, "printer?"),
        (new[] { "hikvision", "dahua", "axis comm", "hanwha", "uniview", "reolink" }, "camera"),
        (new[] { "cisco", "juniper", "aruba", "hewlett packard enterprise", "ubiquiti", "meraki", "mikrotik", "netgear", "tp-link", "zyxel", "fortinet", "palo alto", "sophos" }, "network"),
        (new[] { "apple" }, "Apple"), (new[] { "raspberry" }, "Raspberry Pi"), (new[] { "vmware" }, "VM"), (new[] { "microsoft" }, "Hyper-V/MS"), (new[] { "sonos" }, "Sonos"),
        (new[] { "polycom", "yealink", "avaya", "mitel", "snom", "grandstream" }, "VoIP phone"), (new[] { "synology", "qnap" }, "NAS"),
        (new[] { "samsung", "lg electronics" }, "TV/phone?"), (new[] { "intel", "dell", "lenovo", "hp", "asustek", "micro-star", "gigabyte" }, "PC"),
    };

    public readonly string Iface, Spec;
    readonly bool quickPorts;
    public readonly Dictionary<string, Host> Hosts = new();
    public volatile string Phase = "starting";
    public string Method = "", Note = "", NetLabel = "";
    public string? Error;
    public volatile int Sent, Total, Version;
    public volatile bool Cancel, Finished;
    readonly DateTime started = DateTime.UtcNow;
    public double Elapsed;
    public double Running => (DateTime.UtcNow - started).TotalSeconds;

    public NetScan(string iface, string spec = "auto", bool quickPorts = true) { Iface = iface; Spec = spec; this.quickPorts = quickPorts; }

    public void Stop() => Cancel = true;
    public void Start() => new Thread(Run) { IsBackground = true, Name = "netscan" }.Start();

    public List<Host> HostsCopy() { lock (Hosts) return Hosts.Values.ToList(); }

    static uint U(IPAddress a) => Diagnostics.ToU(a);

    /// <summary>Targets for a spec: auto (own subnet, big ones narrowed to the /24 around us), CIDR, or a range.</summary>
    public static (List<string> Targets, string Label, string Note, uint Net, uint Mask) TargetNetwork(string iface, string spec = "auto")
    {
        string note = "";
        if (string.IsNullOrEmpty(spec) || spec == "auto")
        {
            var cidr = N.Ipv4Cidr(iface);
            var a = Diagnostics.ParseCidr(cidr) ?? throw new ArgumentException($"{iface} has no IPv4 address");
            int pre = a.Prefix;
            if (pre < 22)
            {
                note = $"{Diagnostics.FromU(a.Network)}/{pre} is large; scanning {Diagnostics.FromU(a.U & 0xFFFFFF00)}/24 (enter a CIDR to override)";
                pre = 24;
            }
            uint mask = pre == 0 ? 0 : uint.MaxValue << (32 - pre);
            uint net = a.U & mask;
            return (HostRange(net, pre), $"{Diagnostics.FromU(net)}/{pre}", note, net, mask);
        }
        spec = spec.Trim();
        if (spec.Contains('-') && !spec.Contains('/'))
        {
            var parts = spec.Split('-', 2);
            var start = IPAddress.Parse(parts[0].Trim());
            var endS = parts[1].Contains('.') ? parts[1].Trim() : parts[0].Trim()[..parts[0].Trim().LastIndexOf('.')] + "." + parts[1].Trim();
            var end = IPAddress.Parse(endS);
            uint s0 = U(start), e0 = U(end);
            if (e0 < s0) throw new ArgumentException("range end is before its start");
            long count = (long)e0 - s0 + 1;
            if (count > MaxHosts) throw new ArgumentException($"range too large ({count} addresses, max {MaxHosts})");
            var list = new List<string>();
            for (uint u = s0; u <= e0 && u >= s0; u++) { list.Add(Diagnostics.FromU(u).ToString()); if (u == uint.MaxValue) break; }
            return (list, $"{start}-{end}", note, s0, 0);
        }
        var p2 = spec.Contains('/') ? spec.Split('/') : new[] { spec, "32" };
        if (!IPAddress.TryParse(p2[0], out var ip) || ip.AddressFamily != AddressFamily.InterNetwork) throw new ArgumentException("only IPv4 ranges are supported");
        int prefix = int.Parse(p2[1]);
        long num = 1L << (32 - prefix);
        if (num > MaxHosts) throw new ArgumentException($"{Diagnostics.FromU(U(ip) & (prefix == 0 ? 0 : uint.MaxValue << (32 - prefix)))}/{prefix} has {num} addresses (max {MaxHosts}, i.e. /20)");
        uint m2 = prefix == 0 ? 0 : uint.MaxValue << (32 - prefix);
        uint n2 = U(ip) & m2;
        return (HostRange(n2, prefix), $"{Diagnostics.FromU(n2)}/{prefix}", note, n2, m2);
    }

    static List<string> HostRange(uint net, int prefix)
    {
        long num = 1L << (32 - prefix);
        var outp = new List<string>();
        if (num <= 2) { for (long i = 0; i < num; i++) outp.Add(Diagnostics.FromU((uint)(net + i)).ToString()); return outp; }
        for (long i = 1; i < num - 1; i++) outp.Add(Diagnostics.FromU((uint)(net + i)).ToString());
        return outp;
    }

    // ------------------------------------------------------------------ packet builders/parsers
    public static byte[] ArpRequest(string srcMac, string srcIp, string dstIp)
    {
        var sm = Convert.FromHexString(srcMac.Replace(":", ""));
        var f = new List<byte>();
        f.AddRange(Enumerable.Repeat((byte)0xff, 6)); f.AddRange(sm); f.Add(0x08); f.Add(0x06);
        f.AddRange(new byte[] { 0, 1, 0x08, 0x00, 6, 4, 0, 1 });
        f.AddRange(sm); f.AddRange(IPAddress.Parse(srcIp).GetAddressBytes());
        f.AddRange(new byte[6]); f.AddRange(IPAddress.Parse(dstIp).GetAddressBytes());
        return f.ToArray();
    }

    public static (int Op, string Mac, string Ip)? ParseArp(ReadOnlySpan<byte> frame)
    {
        if (frame.Length < 42 || frame[12] != 0x08 || frame[13] != 0x06) return null;
        int op = frame[20] << 8 | frame[21];
        return (op, Discovery.Mac(frame.Slice(22, 6)), new IPAddress(frame.Slice(28, 4).ToArray()).ToString());
    }

    public static byte[] NbstatQuery(ushort tid = 0x4E4D)
    {
        var name = new byte[16]; name[0] = (byte)'*';
        var enc = name.SelectMany(b => new[] { (byte)(0x41 + (b >> 4)), (byte)(0x41 + (b & 0xF)) }).ToArray();
        var q = new List<byte> { (byte)(tid >> 8), (byte)tid, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0x20 };
        q.AddRange(enc); q.Add(0); q.AddRange(new byte[] { 0, 0x21, 0, 1 });
        return q.ToArray();
    }

    public static Dictionary<string, string>? ParseNbstat(byte[] data)
    {
        try
        {
            int off = 12 + 34 + 2 + 2 + 4 + 2;
            int n = data[off++];
            var res = new Dictionary<string, string>();
            for (int i = 0; i < n; i++)
            {
                var nm = System.Text.Encoding.ASCII.GetString(data, off, 15).Trim();
                int suffix = data[off + 15], flags = data[off + 16] << 8 | data[off + 17];
                off += 18;
                bool group = (flags & 0x8000) != 0;
                if (suffix == 0 && !group && !res.ContainsKey("name")) res["name"] = nm;
                else if (suffix == 0 && group && !res.ContainsKey("workgroup")) res["workgroup"] = nm;
                else if (suffix == 3 && !group && nm != res.GetValueOrDefault("name") && !res.ContainsKey("user")) res["user"] = nm;
            }
            return res.Count > 0 ? res : null;
        }
        catch (Exception) { return null; }
    }

    public static byte[] DnsPtrQuery(string ip, ushort tid = 0)
    {
        var q = new List<byte> { (byte)(tid >> 8), (byte)tid, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0 };
        foreach (var l in ip.Split('.').Reverse().Concat(new[] { "in-addr", "arpa" })) { q.Add((byte)l.Length); q.AddRange(System.Text.Encoding.ASCII.GetBytes(l)); }
        q.Add(0); q.AddRange(new byte[] { 0, 12, 0, 1 });
        return q.ToArray();
    }

    static (string, int) ReadName(byte[] msg, int off, int depth = 0)
    {
        var labels = new List<string>();
        while (true)
        {
            if (off >= msg.Length || depth > 20) throw new FormatException("bad name");
            int ln = msg[off];
            if (ln == 0) return (string.Join(".", labels), off + 1);
            if ((ln & 0xC0) == 0xC0)
            {
                int ptr = (msg[off] << 8 | msg[off + 1]) & 0x3FFF;
                var (name, _) = ReadName(msg, ptr, depth + 1);
                labels.Add(name);
                return (string.Join(".", labels.Where(l => l != "")), off + 2);
            }
            labels.Add(System.Text.Encoding.UTF8.GetString(msg, off + 1, ln));
            off += 1 + ln;
        }
    }

    public static string? ParsePtrAnswer(byte[] msg)
    {
        try
        {
            int qd = msg[4] << 8 | msg[5], an = msg[6] << 8 | msg[7];
            int off = 12;
            for (int i = 0; i < qd; i++) { (_, off) = ReadName(msg, off); off += 4; }
            for (int i = 0; i < an; i++)
            {
                (_, off) = ReadName(msg, off);
                int typ = msg[off] << 8 | msg[off + 1], rdlen = msg[off + 8] << 8 | msg[off + 9];
                off += 10;
                if (typ == 12) return ReadName(msg, off).Item1.TrimEnd('.');
                off += rdlen;
            }
        }
        catch (Exception) { }
        return null;
    }

    public static List<string> HintsFor(Host h)
    {
        var hints = new List<string>();
        var p = h.Ports.ToHashSet();
        var v = h.Vendor.ToLowerInvariant();
        if (h.IsGateway) hints.Add("gateway");
        if (h.IsSelf) hints.Add("this Pi");
        if (p.Overlaps(new[] { 9100, 515, 631 })) hints.Add("printer");
        if (p.Contains(3389)) hints.Add("Windows/RDP");
        else if (p.Contains(445)) hints.Add("SMB");
        if (p.Contains(554)) hints.Add("camera/RTSP");
        if (p.Contains(22) && hints.Count == 0) hints.Add("SSH");
        if (p.Contains(53) && !h.IsGateway) hints.Add("DNS server");
        if (p.Contains(5900)) hints.Add("VNC");
        foreach (var (keys, label) in VendorHints)
        {
            if (keys.Any(v.Contains))
            {
                if (label == "printer?" && hints.Contains("printer")) break;
                if (!hints.Contains(label)) hints.Add(label);
                break;
            }
        }
        if (h.Mac.Length >= 2 && (Convert.ToInt32(h.Mac[..2], 16) & 2) != 0) hints.Add("random MAC");
        return hints;
    }

    // ------------------------------------------------------------------ scanner
    Host Put(string ip, string? mac = null, double? rtt = null, bool? isSelf = null)
    {
        lock (Hosts)
        {
            if (!Hosts.TryGetValue(ip, out var h)) Hosts[ip] = h = new Host { Ip = ip, First = DateTime.UtcNow.Subtract(DateTime.UnixEpoch).TotalSeconds };
            if (!string.IsNullOrEmpty(mac)) h.Mac = mac;
            if (rtt != null) h.Rtt = rtt;
            if (isSelf == true) h.IsSelf = true;
            Version++;
            return h;
        }
    }

    void Run()
    {
        try { RunInner(); }
        catch (Exception e) { Error = $"{e.GetType().Name}: {e.Message}"; }
        Elapsed = (DateTime.UtcNow - started).TotalSeconds;
        if (Error == null) Phase = Cancel ? "cancelled" : "done";
        Finished = true;
        Version++;
    }

    void RunInner()
    {
        List<string> targets; uint net, mask;
        try { (targets, NetLabel, Note, net, mask) = TargetNetwork(Iface, Spec); }
        catch (Exception e) when (e is ArgumentException or FormatException) { Error = e.Message; return; }
        Total = targets.Count;
        var cidr = N.Ipv4Cidr(Iface);
        var mine = Diagnostics.ParseCidr(cidr);
        string? myIp = mine?.Ip.ToString();
        var li = N.Link(Iface);
        var gw = N.GatewayFor(Iface);
        bool local = false;
        if (mine != null && targets.Count > 0)
        {
            // Our subnet overlaps the target range.
            uint first = U(IPAddress.Parse(targets[0])), last = U(IPAddress.Parse(targets[^1]));
            local = !(last < mine.Network || first > mine.Broadcast);
        }
        Phase = "sweep"; Version++;
        if (local && li.Mac != "")
        {
            try { Method = "ARP"; ArpSweep(targets, myIp!, li.Mac); }
            catch (UnauthorizedAccessException) { Method = "ping"; PingSweep(targets); }
        }
        else { Method = "ping"; PingSweep(targets); }
        if (Cancel) return;
        if (myIp != null && targets.Contains(myIp)) Put(myIp, li.Mac, isSelf: true);
        foreach (var h in HostsCopy())
        {
            if (h.Mac != "" && h.Vendor == "") h.Vendor = N.OuiVendor(h.Mac);
            if (h.Ip == gw) h.IsGateway = true;
        }
        var ips = HostsCopy().Select(h => h.Ip).ToList();
        Phase = "names"; Version++;
        Names(ips);
        if (quickPorts && !Cancel)
        {
            Phase = "ports"; Version++;
            Ports(HostsCopy().Where(h => !h.IsSelf).Select(h => h.Ip).ToList()).GetAwaiter().GetResult();
        }
        foreach (var h in HostsCopy())
        {
            h.Hints = HintsFor(h);
            h.Name = h.Names.GetValueOrDefault("dns") ?? h.Names.GetValueOrDefault("netbios") ?? h.Names.GetValueOrDefault("mdns") ?? "";
        }
        Version++;
    }

    void ArpSweep(List<string> targets, string myIp, string myMac)
    {
        using var s = new RawPacket(Iface, 0x0806, promiscuous: false, timeoutS: 0.2);
        var tset = targets.ToHashSet();
        var sentAt = new System.Collections.Concurrent.ConcurrentDictionary<string, DateTime>();
        bool stopRx = false;
        var rx = new Thread(() =>
        {
            var buf = new byte[128];
            while (!stopRx)
            {
                int n = s.Receive(buf, out _, out _);
                if (n <= 0) { if (n < 0) return; continue; }
                var r = ParseArp(buf.AsSpan(0, n));
                if (r is not { } a) continue;
                if (tset.Contains(a.Ip) && a.Ip != myIp && a.Mac != "00:00:00:00:00:00")
                {
                    double? rtt = a.Op == 2 && sentAt.TryGetValue(a.Ip, out var t0) ? (DateTime.UtcNow - t0).TotalMilliseconds : null;
                    Host? h; lock (Hosts) Hosts.TryGetValue(a.Ip, out h);
                    if (h == null || h.Rtt == null) Put(a.Ip, a.Mac, rtt);
                }
            }
        }) { IsBackground = true };
        rx.Start();
        var order = targets.ToList();
        for (int rnd = 0; rnd < 2; rnd++)   // two passes catch hosts that drop the first ARP
        {
            order = order.OrderBy(_ => Random.Shared.Next()).ToList();
            foreach (var ip in order)
            {
                if (Cancel) break;
                bool known; lock (Hosts) known = Hosts.ContainsKey(ip);
                if (rnd > 0 && known) continue;
                if (ip == myIp) continue;
                sentAt.TryAdd(ip, DateTime.UtcNow);
                s.Send(ArpRequest(myMac, myIp, ip));
                Sent++;
                Thread.Sleep(3);
            }
            if (Cancel) break;
            Thread.Sleep(800);
        }
        Thread.Sleep(1000);
        stopRx = true;
        rx.Join(1000);
        // Merge anything the kernel already knows (hosts answering slowly).
        foreach (var n in N.IpNeigh(Iface))
        {
            bool known; lock (Hosts) known = Hosts.ContainsKey(n.Ip);
            if (tset.Contains(n.Ip) && !known && n.State is "REACHABLE" or "STALE" or "DELAY") Put(n.Ip, n.Mac);
        }
    }

    void PingSweep(List<string> targets)
    {
        Parallel.ForEach(targets, new ParallelOptions { MaxDegreeOfParallelism = 64 }, ip =>
        {
            if (Cancel) return;
            var (rc, o) = N.Sh(new[] { "ping", "-n", "-c", "1", "-W", "1", ip }, 3);
            Sent++; Version++;
            if (rc == 0)
            {
                var m = Regex.Match(o, @"time=([\d.]+)");
                Put(ip, rtt: m.Success ? N.ParseD(m.Groups[1].Value) : null);
            }
        });
        foreach (var n in N.IpNeigh(Iface))
            lock (Hosts) if (Hosts.TryGetValue(n.Ip, out var h) && n.Mac != "") h.Mac = n.Mac;
    }

    void Names(List<string> ips)
    {
        if (ips.Count == 0) return;
        var threads = new[] { new Thread(() => Rdns(ips)), new Thread(() => Netbios(ips)), new Thread(() => Mdns(ips)) };
        foreach (var t in threads) { t.IsBackground = true; t.Start(); }
        foreach (var t in threads) t.Join(10000);
    }

    void Rdns(List<string> ips)
    {
        var tasks = ips.Select(ip => Task.Run(async () =>
        {
            try
            {
                var e = await Dns.GetHostEntryAsync(IPAddress.Parse(ip));
                if (!string.IsNullOrEmpty(e.HostName) && e.HostName != ip)
                    lock (Hosts) if (Hosts.TryGetValue(ip, out var h)) { h.Names["dns"] = e.HostName; Version++; }
            }
            catch { }
        })).ToArray();
        Task.WaitAll(tasks, 8000);
    }

    void UdpCollect(List<string> ips, int port, Func<string, byte[]> payload, Func<byte[], object?> parse, Action<Host, object> store, double waitS = 2.0)
    {
        using var s = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
        foreach (var ip in ips) try { s.SendTo(payload(ip), new IPEndPoint(IPAddress.Parse(ip), port)); } catch { }
        var end = DateTime.UtcNow.AddSeconds(waitS);
        var buf = new byte[2048];
        while (DateTime.UtcNow < end && !Cancel)
        {
            if (!s.Poll(200_000, SelectMode.SelectRead)) continue;
            EndPoint from = new IPEndPoint(IPAddress.Any, 0);
            int n;
            try { n = s.ReceiveFrom(buf, ref from); } catch { break; }
            var src = ((IPEndPoint)from).Address.ToString();
            Host? h; lock (Hosts) Hosts.TryGetValue(src, out h);
            if (h == null) continue;
            var r = parse(buf[..n]);
            if (r != null) { lock (Hosts) store(h, r); Version++; }
        }
    }

    void Netbios(List<string> ips) => UdpCollect(ips, 137, _ => NbstatQuery(), d => ParseNbstat(d), (h, r) =>
    {
        var d = (Dictionary<string, string>)r;
        if (d.TryGetValue("name", out var nm)) h.Names["netbios"] = nm;
        if (d.TryGetValue("workgroup", out var wg)) h.Workgroup = wg;
        if (d.TryGetValue("user", out var u)) h.NbUser = u;
    });

    void Mdns(List<string> ips) => UdpCollect(ips, 5353, ip => DnsPtrQuery(ip, (ushort)Random.Shared.Next(1, 65535)), d => ParsePtrAnswer(d), (h, r) => h.Names["mdns"] = (string)r);

    async Task Ports(List<string> ips)
    {
        var sem = new SemaphoreSlim(200);
        async Task Probe(string ip, int port)
        {
            await sem.WaitAsync();
            try
            {
                if (Cancel) return;
                using var s = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
                using var cts = new CancellationTokenSource(600);
                await s.ConnectAsync(IPAddress.Parse(ip), port, cts.Token);
                lock (Hosts) Hosts[ip].Ports.Add(port);
                Version++;
            }
            catch { }
            finally { sem.Release(); }
        }
        await Task.WhenAll(ips.SelectMany(ip => QuickPorts.Select(p => Probe(ip, p))));
        lock (Hosts) foreach (var ip in ips) Hosts[ip].Ports.Sort();
    }
}
