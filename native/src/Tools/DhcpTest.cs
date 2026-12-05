using System.Net;
using System.Net.Sockets;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Native;

namespace PiNetMon.Tools;

public sealed class DhcpPacket
{
    public int Op, Hops;
    public uint Xid;
    public string Ciaddr = "", Yiaddr = "", Siaddr = "", Giaddr = "", Chaddr = "", Sname = "", File = "", Type = "";
    public SortedDictionary<int, byte[]> Opts = new();
    public object Plain() => new { op = Op, xid = Xid, ciaddr = Ciaddr, yiaddr = Yiaddr, siaddr = Siaddr, giaddr = Giaddr, chaddr = Chaddr, sname = Sname, file = File, type = Type, hops = Hops, opts = Opts.ToDictionary(k => k.Key.ToString(), k => Convert.ToHexString(k.Value).ToLowerInvariant()) };
}

/// <summary>
/// DHCP test client (dhcptest.py). Broadcast mode sends a real client DISCOVER from 0.0.0.0 via a raw
/// socket and collects every OFFER (several = rogue DHCP warning). Server mode acts as a relay agent
/// (giaddr = this Pi) and unicasts to the server's UDP 67. Optional full DORA, then RELEASE.
/// A random locally-administered client MAC is used by default so the Pi's own lease is untouched.
/// </summary>
public sealed class DhcpTest
{
    static readonly byte[] Magic = { 0x63, 0x82, 0x53, 0x63 };
    static readonly Dictionary<int, string> MsgTypes = new() { [1] = "DISCOVER", [2] = "OFFER", [3] = "REQUEST", [4] = "DECLINE", [5] = "ACK", [6] = "NAK", [7] = "RELEASE", [8] = "INFORM" };
    static readonly int[] ParamRequest = { 1, 3, 6, 15, 26, 28, 42, 43, 44, 51, 54, 58, 59, 66, 67, 119, 121, 150, 252 };
    static readonly Dictionary<int, string> OptNames = new()
    {
        [1] = "Subnet mask", [3] = "Router", [6] = "DNS servers", [12] = "Hostname", [15] = "Domain", [26] = "MTU", [28] = "Broadcast", [42] = "NTP servers",
        [43] = "Vendor specific (43)", [44] = "WINS servers", [46] = "NetBIOS node type", [51] = "Lease time", [53] = "Message type", [54] = "Server identifier",
        [58] = "Renewal (T1)", [59] = "Rebinding (T2)", [60] = "Vendor class", [66] = "TFTP server (66)", [67] = "Boot file (67)", [82] = "Relay agent info (82)",
        [119] = "Domain search", [121] = "Classless routes", [150] = "TFTP servers (150)", [252] = "WPAD (252)",
    };

    public readonly string Iface;
    public readonly string? Server;
    public readonly string Mac;
    public readonly bool Dora;
    readonly double wait;
    readonly uint xid = (uint)Random.Shared.NextInt64(1, 0xFFFFFFFF);
    public readonly List<(double Ms, DhcpPacket P, string Src)> Replies = new();
    public readonly Lines Lines = new();
    public volatile bool Cancel, Finished;
    public volatile int Version;
    public DateTime? T0;

    public DhcpTest(string iface, string? server = null, string? mac = null, bool dora = false, double wait = 8.0)
    {
        Iface = iface; Server = string.IsNullOrEmpty(server) ? null : server; Mac = mac ?? RandomMac(); Dora = dora; this.wait = wait;
    }

    public static string RandomMac() => "02:" + string.Join(":", Enumerable.Range(0, 5).Select(_ => Random.Shared.Next(256).ToString("x2")));

    void Emit(string t, Rgb? c = null) { Lines.Add(t, c); Version++; }
    public void Stop() => Cancel = true;
    public void Start() => new Thread(Run) { IsBackground = true, Name = "dhcp" }.Start();

    public List<(double Ms, DhcpPacket P, string Src)> RepliesCopy() { lock (Replies) return Replies.ToList(); }

    static byte[] Aton(string ip) => IPAddress.Parse(ip).GetAddressBytes();
    static byte[] MacBytes(string mac) => Convert.FromHexString(mac.Replace(":", ""));

    public static byte[] BuildPacket(int msgType, uint xid, string mac, string giaddr = "0.0.0.0", string ciaddr = "0.0.0.0", string? requested = null,
        string? serverId = null, bool broadcast = true, string hostname = "netmon-dhcptest")
    {
        var hw = MacBytes(mac);
        var pkt = new List<byte> { 1, 1, 6, (byte)(giaddr != "0.0.0.0" ? 1 : 0), (byte)(xid >> 24), (byte)(xid >> 16), (byte)(xid >> 8), (byte)xid, 0, 0, (byte)(broadcast ? 0x80 : 0), 0 };
        pkt.AddRange(Aton(ciaddr)); pkt.AddRange(new byte[8]); pkt.AddRange(Aton(giaddr));
        pkt.AddRange(hw); pkt.AddRange(new byte[10 + 64 + 128]); pkt.AddRange(Magic);
        pkt.AddRange(new byte[] { 53, 1, (byte)msgType, 61, 7, 1 }); pkt.AddRange(hw);
        if (requested != null) { pkt.AddRange(new byte[] { 50, 4 }); pkt.AddRange(Aton(requested)); }
        if (serverId != null) { pkt.AddRange(new byte[] { 54, 4 }); pkt.AddRange(Aton(serverId)); }
        if (msgType is 1 or 3 or 8)
        {
            var hn = System.Text.Encoding.ASCII.GetBytes(hostname).Take(60).ToArray();
            pkt.Add(12); pkt.Add((byte)hn.Length); pkt.AddRange(hn);
            pkt.Add(55); pkt.Add((byte)ParamRequest.Length); pkt.AddRange(ParamRequest.Select(p => (byte)p));
        }
        pkt.Add(0xff);
        while (pkt.Count < 300) pkt.Add(0);   // BOOTP minimum size
        return pkt.ToArray();
    }

    static string Ntoa(ReadOnlySpan<byte> b) => new IPAddress(b[..4].ToArray()).ToString();
    static string Cstr(ReadOnlySpan<byte> b) { int z = b.IndexOf((byte)0); if (z >= 0) b = b[..z]; return System.Text.Encoding.Latin1.GetString(b); }

    public static DhcpPacket? Parse(ReadOnlySpan<byte> d)
    {
        if (d.Length < 240 || !d.Slice(236, 4).SequenceEqual(Magic)) return null;
        var p = new DhcpPacket
        {
            Op = d[0], Hops = d[3], Xid = (uint)(d[4] << 24 | d[5] << 16 | d[6] << 8 | d[7]),
            Ciaddr = Ntoa(d[12..]), Yiaddr = Ntoa(d[16..]), Siaddr = Ntoa(d[20..]), Giaddr = Ntoa(d[24..]),
            Chaddr = string.Join(":", d.Slice(28, 6).ToArray().Select(b => b.ToString("x2"))), Sname = Cstr(d.Slice(44, 64)), File = Cstr(d.Slice(108, 128)),
        };
        int i = 240;
        while (i < d.Length)
        {
            int code = d[i];
            if (code == 255) break;
            if (code == 0) { i++; continue; }
            if (i + 1 >= d.Length) break;
            int ln = d[i + 1];
            p.Opts[code] = d.Slice(i + 2, Math.Min(ln, d.Length - i - 2)).ToArray();
            i += 2 + ln;
        }
        int mt = p.Opts.TryGetValue(53, out var t) && t.Length > 0 ? t[0] : 0;
        p.Type = MsgTypes.GetValueOrDefault(mt, mt.ToString());
        return p;
    }

    static string Ips(byte[] b) => string.Join(", ", Enumerable.Range(0, b.Length / 4).Select(i => Ntoa(b.AsSpan(i * 4))));
    static string Dur(byte[] b)
    {
        uint s = (uint)(b[0] << 24 | b[1] << 16 | b[2] << 8 | b[3]);
        if (s == 0xFFFFFFFF) return "infinite";
        return s >= 3600 ? $"{s}s ({s / 3600.0:0.0} h)" : $"{s}s";
    }
    static string Txt(byte[] b) { var t = System.Text.Encoding.Latin1.GetString(b).TrimEnd('\0'); return t.All(c => !char.IsControl(c)) ? t : Convert.ToHexString(b).ToLowerInvariant(); }

    static string DomainSearch(byte[] b)
    {
        var outp = new List<string>(); var labels = new List<string>();
        int i = 0;
        try
        {
            while (i < b.Length)
            {
                int ln = b[i];
                if (ln == 0) { outp.Add(string.Join(".", labels)); labels.Clear(); i++; }
                else if ((ln & 0xC0) != 0) { outp.Add(string.Join(".", labels) + ".*"); labels.Clear(); i += 2; }
                else { labels.Add(System.Text.Encoding.Latin1.GetString(b, i + 1, ln)); i += 1 + ln; }
            }
        }
        catch (ArgumentException) { }
        var s = string.Join(", ", outp.Where(x => x != ""));
        return s != "" ? s : Convert.ToHexString(b).ToLowerInvariant();
    }

    static string Routes(byte[] b)
    {
        var outp = new List<string>();
        int i = 0;
        while (i < b.Length)
        {
            int w = b[i], n = (w + 7) / 8;
            var net = new byte[4];
            Array.Copy(b, i + 1, net, 0, n);
            var gw = b.AsSpan(i + 1 + n, 4);
            outp.Add($"{new IPAddress(net)}/{w} via {Ntoa(gw)}");
            i += 5 + n;
        }
        return string.Join("; ", outp);
    }

    /// <summary>[(label, value)] for display, in a sensible order.</summary>
    public static List<(string, string)> DescribeOptions(IDictionary<int, byte[]> opts)
    {
        int[] order = { 54, 1, 3, 6, 15, 119, 51, 58, 59, 42, 44, 26, 28, 66, 67, 150, 43, 252, 121, 60, 82 };
        var outp = new List<(string, string)>();
        foreach (var code in order.Concat(opts.Keys.Where(c => !order.Contains(c)).OrderBy(c => c)))
        {
            if (!opts.TryGetValue(code, out var b) || code is 53 or 61 or 255) continue;
            var name = OptNames.GetValueOrDefault(code, $"Option {code}");
            string v;
            try
            {
                v = code switch
                {
                    1 or 3 or 6 or 28 or 42 or 44 or 54 or 150 => Ips(b),
                    51 or 58 or 59 => Dur(b),
                    26 => (b[0] << 8 | b[1]).ToString(),
                    119 => DomainSearch(b),
                    121 => Routes(b),
                    12 or 15 or 60 or 66 or 67 or 252 => Txt(b).TrimEnd('\0'),
                    _ => Convert.ToHexString(b).ToLowerInvariant(),
                };
            }
            catch (Exception) { v = Convert.ToHexString(b).ToLowerInvariant(); }
            outp.Add((name, v));
        }
        return outp;
    }

    static ushort Checksum(byte[] b, int off, int len)
    {
        uint s = 0;
        for (int i = 0; i < len; i += 2) s += (uint)(b[off + i] << 8 | (i + 1 < len ? b[off + i + 1] : 0));
        s = (s >> 16) + (s & 0xFFFF); s += s >> 16;
        return (ushort)~s;
    }

    /// <summary>Ethernet broadcast / IPv4 0.0.0.0 → 255.255.255.255 / UDP 68 → 67.</summary>
    static byte[] Frame(byte[] payload, string srcMac)
    {
        int udpLen = 8 + payload.Length;
        var f = new byte[14 + 20 + udpLen];
        for (int i = 0; i < 6; i++) f[i] = 0xff;
        MacBytes(srcMac).CopyTo(f, 6);
        f[12] = 0x08; f[13] = 0x00;
        int ip = 14;
        f[ip] = 0x45; f[ip + 1] = 0x10; f[ip + 2] = (byte)((20 + udpLen) >> 8); f[ip + 3] = (byte)(20 + udpLen);
        ushort id = (ushort)Random.Shared.Next(65536); f[ip + 4] = (byte)(id >> 8); f[ip + 5] = (byte)id;
        f[ip + 8] = 64; f[ip + 9] = 17;
        for (int i = 16; i < 20; i++) f[ip + i] = 0xff;
        var ck = Checksum(f, ip, 20); f[ip + 10] = (byte)(ck >> 8); f[ip + 11] = (byte)ck;
        int u = ip + 20;
        f[u] = 0; f[u + 1] = 68; f[u + 2] = 0; f[u + 3] = 67; f[u + 4] = (byte)(udpLen >> 8); f[u + 5] = (byte)udpLen;
        payload.CopyTo(f, u + 8);
        return f;
    }

    List<(double, DhcpPacket, string)> Collect(RawPacket rx, HashSet<string> want, DateTime until)
    {
        var got = new List<(double, DhcpPacket, string)>();
        var buf = new byte[2048];
        while (DateTime.UtcNow < until && !Cancel)
        {
            int n = rx.Receive(buf, out _, out _);
            if (n <= 0) continue;
            var f = buf.AsSpan(0, n);
            if (f.Length < 42 || f[23] != 17) continue;
            int ihl = (f[14] & 0x0F) * 4;
            int sport = f[14 + ihl] << 8 | f[15 + ihl], dport = f[16 + ihl] << 8 | f[17 + ihl];
            if (sport != 67 || dport is not (67 or 68)) continue;
            var p = Parse(f[(14 + ihl + 8)..]);
            if (p == null || p.Op != 2 || p.Xid != xid || !want.Contains(p.Type)) continue;
            var src = Ntoa(f[26..]);
            byte[]? sid = p.Opts.GetValueOrDefault(54);
            bool dup;
            lock (Replies) dup = Replies.Concat(got).Any(r => r.Item2.Type == p.Type && (r.Item2.Opts.GetValueOrDefault(54) ?? Array.Empty<byte>()).AsSpan().SequenceEqual(sid ?? Array.Empty<byte>()));
            if (dup) continue;
            got.Add(((DateTime.UtcNow - T0!.Value).TotalMilliseconds, p, src));
        }
        lock (Replies) Replies.AddRange(got);
        return got;
    }

    void Run()
    {
        try { RunInner(); }
        catch (UnauthorizedAccessException) { Emit("Needs root (runs as root under the service).", T.BAD); }
        catch (Exception e) when (e is IOException or SocketException) { Emit($"Error: {e.Message}", T.BAD); }
        Finished = true;
        Version++;
    }

    void Send(byte[] pkt, Socket? relay, string myMac)
    {
        if (Server != null) relay!.SendTo(pkt, new IPEndPoint(IPAddress.Parse(Server), 67));
        else
        {
            using var tx = new RawPacket(Iface, 0x0800, promiscuous: false);
            tx.Send(Frame(pkt, myMac));
        }
    }

    void RunInner()
    {
        var li = N.Link(Iface);
        if (!li.Exists) { Emit($"{Iface} not found", T.BAD); return; }
        var myIp = N.Ipv4Cidr(Iface).Split('/')[0];
        Socket? relay = null;
        string giaddr = "0.0.0.0";
        if (Server != null)
        {
            if (myIp == "") { Emit("Server mode needs an IP on this interface (it acts as a relay).", T.BAD); return; }
            giaddr = myIp;
            relay = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
            relay.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true);
            try { relay.SetRawSocketOption(1, 25, System.Text.Encoding.ASCII.GetBytes(Iface)); } catch { }
            relay.Bind(new IPEndPoint(IPAddress.Parse(myIp), 67));
        }
        using var rx = new RawPacket(Iface, 0x0800, promiscuous: true, timeoutS: 0.2);   // some servers unicast the OFFER to the client MAC
        var mode = Server != null ? $"relay to {Server} (giaddr {giaddr})" : "broadcast";
        Emit($"DISCOVER on {Iface} · {mode}", T.HEAD);
        Emit($"client MAC {Mac} · xid 0x{xid:x8}", T.DIM);
        T0 = DateTime.UtcNow;
        var disc = BuildPacket(1, xid, Mac, giaddr);
        Send(disc, relay, li.Mac);
        // Servers often ping-check the address before offering it (~3 s): wait 4 s first.
        var offers = Collect(rx, new() { "OFFER" }, DateTime.UtcNow.AddSeconds(Math.Min(4.0, wait)));
        if (offers.Count == 0 && !Cancel && wait > 4)
        {
            Emit("no reply in 4 s, retrying…", T.DIM);
            Send(disc, relay, li.Mac);
            offers.AddRange(Collect(rx, new() { "OFFER" }, DateTime.UtcNow.AddSeconds(wait - 4.0)));
        }
        else if (offers.Count > 0) offers.AddRange(Collect(rx, new() { "OFFER" }, DateTime.UtcNow.AddSeconds(1.5)));
        if (Cancel) { relay?.Dispose(); return; }
        if (offers.Count == 0)
        {
            Emit("✗ No DHCP OFFER received.", T.BAD);
            Emit(Server != null ? "Check the server is reachable, has a scope for this subnet, and that firewalls allow UDP 67." : "No DHCP server on this network/VLAN, or DHCP snooping dropped it.", T.WARN);
            relay?.Dispose();
            return;
        }
        string Sid((double, DhcpPacket P, string Src) o) => o.P.Opts.TryGetValue(54, out var b) ? Ntoa(b) : o.Src;
        var servers = offers.Select(o => Convert.ToHexString(o.Item2.Opts.GetValueOrDefault(54) ?? Array.Empty<byte>())).ToHashSet();
        if (servers.Count > 1) Emit($"⚠ {servers.Count} DHCP servers answered: check for a ROGUE DHCP server!", T.BAD);
        foreach (var o in offers) Show(o.Item2, o.Item3, o.Item1);
        if (servers.Count > 1)
        {
            Emit("", null);
            Emit($"⚠ ROGUE CHECK: {servers.Count} servers offered addresses: {string.Join(", ", offers.Select(Sid).Distinct())}. Only one should.", T.BAD);
        }
        if (!Dora) { Emit("Discover only: no address was leased.", T.DIM); relay?.Dispose(); return; }
        var offer = offers[0];
        var sid = Sid(offer);
        Emit("", null);
        Emit($"REQUEST {offer.Item2.Yiaddr} from {sid}", T.HEAD);
        Send(BuildPacket(3, xid, Mac, giaddr, requested: offer.Item2.Yiaddr, serverId: sid), relay, li.Mac);
        var acks = Collect(rx, new() { "ACK", "NAK" }, DateTime.UtcNow.AddSeconds(wait));
        if (acks.Count == 0) { Emit("✗ No ACK/NAK received.", T.BAD); relay?.Dispose(); return; }
        var (ms, ack, src) = acks[0];
        if (ack.Type == "NAK")
        {
            var msg = ack.Opts.TryGetValue(56, out var m) ? System.Text.Encoding.Latin1.GetString(m) : "";
            Emit($"✗ NAK from {src}" + (msg != "" ? $": {msg}" : ""), T.BAD);
            relay?.Dispose();
            return;
        }
        Emit($"✓ ACK in {ms:0} ms: {ack.Yiaddr} is leased to {Mac}", T.GOOD);
        // Tidy up: hand the test lease back.
        var rel = BuildPacket(7, (uint)Random.Shared.NextInt64(1, 0xFFFFFFFF), Mac, ciaddr: ack.Yiaddr, serverId: sid, broadcast: false);
        try
        {
            var s = relay ?? new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
            s.SendTo(rel, new IPEndPoint(IPAddress.Parse(sid), 67));
            Emit("RELEASE sent: test lease handed back.", T.DIM);
            s.Dispose();
        }
        catch (Exception e) { Emit($"Could not send RELEASE ({e.Message}); the test lease will expire on its own.", T.WARN); }
    }

    void Show(DhcpPacket p, string src, double ms)
    {
        var sid = p.Opts.TryGetValue(54, out var b) ? Ntoa(b) : src;
        Emit("", null);
        Emit($"✓ OFFER from {sid} in {ms:0} ms", T.GOOD);
        var rows = new List<(string, string)> { ("Offered IP", p.Yiaddr) };
        if (src != sid) rows.Add(("Sent from", src));
        if (p.Giaddr != "0.0.0.0") rows.Add(("Relay (giaddr)", p.Giaddr));
        if (p.Siaddr != "0.0.0.0") rows.Add(("Next server", p.Siaddr));
        if (p.Sname != "") rows.Add(("Server name", p.Sname));
        if (p.File != "") rows.Add(("Boot file", p.File));
        rows.AddRange(DescribeOptions(p.Opts));
        foreach (var (k, v) in rows) Emit($"{k,-17} {v}");
    }
}
