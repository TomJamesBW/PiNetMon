using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

/// <summary>SNMP v1/v2c queries (snmp.py): system details, interfaces and MAC to switch port.
/// A small self-contained BER client; only GET-type requests are ever sent.</summary>
public static class Snmp
{
    public const byte INT = 0x02, OCTETS = 0x04, NULL = 0x05, OID = 0x06, SEQ = 0x30;
    public const byte IPADDR = 0x40, COUNTER32 = 0x41, GAUGE32 = 0x42, TICKS = 0x43, COUNTER64 = 0x46;
    public const byte NO_SUCH_OBJECT = 0x80, NO_SUCH_INSTANCE = 0x81, END_OF_MIB = 0x82;
    public const byte GET = 0xA0, GETNEXT = 0xA1, RESPONSE = 0xA2, GETBULK = 0xA5;
    public const int V1 = 0, V2C = 1;
    public static int Port = 161;

    // --- BER ------------------------------------------------------------------------------
    static byte[] EncLen(int n)
    {
        if (n < 0x80) return new[] { (byte)n };
        var b = new List<byte>();
        for (int v = n; v > 0; v >>= 8) b.Insert(0, (byte)v);
        b.Insert(0, (byte)(0x80 | b.Count));
        return b.ToArray();
    }

    public static byte[] Tlv(byte tag, byte[] value) => new[] { tag }.Concat(EncLen(value.Length)).Concat(value).ToArray();

    public static byte[] EncInt(long n)
    {
        var b = new List<byte>();
        long v = n;
        do { b.Insert(0, (byte)v); v >>= 8; } while (!(v == 0 && (b[0] & 0x80) == 0) && !(v == -1 && (b[0] & 0x80) != 0));
        return Tlv(INT, b.ToArray());
    }

    public static byte[] EncOid(string oid)
    {
        var p = oid.Trim('.').Split('.').Select(long.Parse).ToArray();
        var outp = new List<byte> { (byte)(p[0] * 40 + p[1]) };
        foreach (var x in p.Skip(2))
        {
            var chunk = new List<byte> { (byte)(x & 0x7F) };
            for (long v = x >> 7; v > 0; v >>= 7) chunk.Insert(0, (byte)(0x80 | (v & 0x7F)));
            outp.AddRange(chunk);
        }
        return Tlv(OID, outp.ToArray());
    }

    public static string DecOid(byte[] b)
    {
        if (b.Length == 0) return "";
        var parts = new List<long>();
        if (b[0] < 80) { parts.Add(b[0] / 40); parts.Add(b[0] % 40); } else { parts.Add(2); parts.Add(b[0] - 80); }
        long n = 0;
        foreach (var x in b.Skip(1))
        {
            n = (n << 7) | (uint)(x & 0x7F);
            if ((x & 0x80) == 0) { parts.Add(n); n = 0; }
        }
        return string.Join('.', parts);
    }

    public static (byte Tag, byte[] Value, int Next) DecTlv(byte[] d, int pos)
    {
        if (pos + 2 > d.Length) throw new FormatException("truncated");
        byte tag = d[pos]; int n = d[pos + 1]; pos += 2;
        if ((n & 0x80) != 0)
        {
            int k = n & 0x7F;
            if (k is 0 or > 4 || pos + k > d.Length) throw new FormatException("bad length");
            n = 0;
            for (int i = 0; i < k; i++) n = (n << 8) | d[pos + i];
            pos += k;
        }
        if (n < 0 || pos + n > d.Length) throw new FormatException("truncated");
        return (tag, d[pos..(pos + n)], pos + n);
    }

    public static List<(byte Tag, byte[] Value)> DecChildren(byte[] v)
    {
        var outp = new List<(byte, byte[])>();
        int pos = 0;
        while (pos < v.Length) { var (t, x, p) = DecTlv(v, pos); outp.Add((t, x)); pos = p; }
        return outp;
    }

    static long Signed(byte[] b) { long v = b.Length > 0 && (b[0] & 0x80) != 0 ? -1 : 0; foreach (var x in b) v = (v << 8) | x; return v; }
    static ulong Unsigned(byte[] b) { ulong v = 0; foreach (var x in b) v = (v << 8) | x; return v; }

    public static byte[] Build(int version, string community, byte pdu, int reqId, IEnumerable<string> oids, int nonRep = 0, int maxRep = 0)
    {
        var binds = oids.SelectMany(o => Tlv(SEQ, EncOid(o).Concat(Tlv(NULL, Array.Empty<byte>())).ToArray())).ToArray();
        var p = Tlv(pdu, EncInt(reqId).Concat(EncInt(nonRep)).Concat(EncInt(maxRep)).Concat(Tlv(SEQ, binds)).ToArray());
        return Tlv(SEQ, EncInt(version).Concat(Tlv(OCTETS, Encoding.UTF8.GetBytes(community))).Concat(p).ToArray());
    }

    public sealed record Bind(string Oid, byte Tag, byte[] Raw);

    public static (int ReqId, int Error, List<Bind> Binds) ParseResponse(byte[] data)
    {
        var (tag, msg, _) = DecTlv(data, 0);
        if (tag != SEQ) throw new FormatException("not SNMP");
        var parts = DecChildren(msg);
        if (parts.Count < 3 || parts[2].Tag != RESPONSE) throw new FormatException("not a response");
        var f = DecChildren(parts[2].Value);
        var binds = new List<Bind>();
        foreach (var (_, vb) in DecChildren(f[3].Value))
        {
            var kids = DecChildren(vb);
            binds.Add(new Bind(DecOid(kids[0].Value), kids[1].Tag, kids[1].Value));
        }
        return ((int)Signed(f[0].Value), (int)Signed(f[1].Value), binds);
    }

    public static bool Missing(byte tag) => tag is NO_SUCH_OBJECT or NO_SUCH_INSTANCE or END_OF_MIB or NULL;

    public static long Num(Bind b) => b.Tag == INT ? Signed(b.Raw) : (long)Unsigned(b.Raw);

    public static string Text(byte[] raw) => Encoding.UTF8.GetString(raw).Replace('\r', ' ').Replace('\n', ' ').Trim('\0', ' ');

    public static int[] OidKey(string oid) => oid.Split('.', StringSplitOptions.RemoveEmptyEntries).Select(int.Parse).ToArray();

    public static int Compare(int[] a, int[] b)
    {
        for (int i = 0; i < Math.Min(a.Length, b.Length); i++) if (a[i] != b[i]) return a[i].CompareTo(b[i]);
        return a.Length.CompareTo(b.Length);
    }

    public sealed class TimeoutException : Exception { }

    public sealed class Client : IDisposable
    {
        readonly DiagJob job;
        readonly Socket sock;
        readonly string ip;
        readonly string community;
        readonly double timeout;
        readonly int retries;
        public readonly int Version;
        int req;

        public Client(DiagJob job, string iface, IPAddress source, string ip, string community, int version = V2C, double timeout = 2.0, int retries = 1)
        {
            this.job = job; this.ip = ip; this.community = community; Version = version; this.timeout = timeout; this.retries = retries;
            sock = Cloud.UdpSocket(iface, source);
            req = RandomNumberGenerator.GetInt32(1, 1 << 24);
        }

        public void Dispose() => sock.Dispose();

        public (int Error, List<Bind> Binds) Request(byte pdu, IList<string> oids, int nonRep = 0, int maxRep = 0, string? comm = null)
        {
            var buf = new byte[65535];
            for (int attempt = 0; attempt <= retries; attempt++)
            {
                job.Check();
                req = (req + 1) & 0x7FFFFFFF;
                sock.SendTo(Build(Version, comm ?? community, pdu, req, oids, nonRep, maxRep), new IPEndPoint(IPAddress.Parse(ip), Port));
                var sw = Stopwatch.StartNew();
                while (true)
                {
                    double left = timeout - sw.Elapsed.TotalSeconds;
                    if (left <= 0 || !sock.Poll((int)(left * 1e6), SelectMode.SelectRead)) break;
                    EndPoint from = new IPEndPoint(IPAddress.Any, 0);
                    int n;
                    try { n = sock.ReceiveFrom(buf, ref from); } catch (SocketException) { break; }
                    if (((IPEndPoint)from).Address.ToString() != ip) continue;
                    try
                    {
                        var (rid, err, binds) = ParseResponse(buf[..n]);
                        if (rid == req) return (err, binds);
                    }
                    catch (Exception e) when (e is FormatException or ArgumentException or IndexOutOfRangeException) { }
                }
            }
            throw new TimeoutException();
        }

        public Dictionary<string, Bind> Get(IList<string> oids, string? comm = null)
        {
            var (err, binds) = Request(GET, oids, comm: comm);
            if (err != 0 && Version == V1)
            {
                var outp = new Dictionary<string, Bind>();
                foreach (var o in oids)
                {
                    var (e, b) = Request(GET, new[] { o }, comm: comm);
                    if (e == 0) foreach (var x in b) if (!Missing(x.Tag)) outp[x.Oid] = x;
                }
                return outp;
            }
            return binds.Where(b => !Missing(b.Tag)).GroupBy(b => b.Oid).ToDictionary(g => g.Key, g => g.First());
        }

        public List<Bind> Walk(string baseOid, int limit = 5000, string? comm = null, Stopwatch? clock = null, double seconds = 0)
        {
            var prefix = baseOid.Trim('.') + ".";
            var outp = new List<Bind>();
            var cur = baseOid.Trim('.');
            int[] last = Array.Empty<int>();
            while (outp.Count < limit)
            {
                if (clock != null && clock.Elapsed.TotalSeconds > seconds) break;
                var (err, binds) = Version == V2C ? Request(GETBULK, new[] { cur }, 0, 40, comm) : Request(GETNEXT, new[] { cur }, comm: comm);
                if (err != 0 || binds.Count == 0) break;
                bool done = false;
                foreach (var b in binds)
                {
                    if (b.Tag == END_OF_MIB || !b.Oid.StartsWith(prefix) || Compare(OidKey(b.Oid), last) <= 0) { done = true; break; }
                    outp.Add(b);
                    last = OidKey(b.Oid); cur = b.Oid;
                }
                if (done) break;
            }
            return outp;
        }
    }

    // --- MIB objects ---------------------------------------------------------------------
    static readonly (string Key, string Oid)[] Sys =
    {
        ("descr", "1.3.6.1.2.1.1.1.0"), ("object", "1.3.6.1.2.1.1.2.0"), ("uptime", "1.3.6.1.2.1.1.3.0"),
        ("contact", "1.3.6.1.2.1.1.4.0"), ("name", "1.3.6.1.2.1.1.5.0"), ("location", "1.3.6.1.2.1.1.6.0"),
    };
    const string IfDescr = "1.3.6.1.2.1.2.2.1.2", IfOper = "1.3.6.1.2.1.2.2.1.8", IfName = "1.3.6.1.2.1.31.1.1.1.1",
        IfSpeed = "1.3.6.1.2.1.31.1.1.1.15", IfAlias = "1.3.6.1.2.1.31.1.1.1.18", BasePortIfIndex = "1.3.6.1.2.1.17.1.4.1.2",
        Dot1dFdbPort = "1.3.6.1.2.1.17.4.3.1.2", Dot1qFdbPort = "1.3.6.1.2.1.17.7.1.2.2.1.2", ArpPhys = "1.3.6.1.2.1.4.22.1.2",
        CiscoVtpVlans = "1.3.6.1.4.1.9.9.46.1.3.1.1.2";
    static readonly Dictionary<int, string> Enterprises = new()
    {
        [9] = "Cisco", [29671] = "Cisco Meraki", [11] = "HPE", [25506] = "HPE (H3C)", [47196] = "HPE Aruba", [14823] = "Aruba", [2636] = "Juniper",
        [4526] = "Netgear", [171] = "D-Link", [6486] = "Alcatel-Lucent", [1916] = "Extreme", [1991] = "Brocade", [12356] = "Fortinet", [25461] = "Palo Alto",
        [8072] = "Net-SNMP (Linux)", [311] = "Microsoft", [2011] = "Huawei", [41112] = "Ubiquiti", [14988] = "MikroTik", [674] = "Dell", [6027] = "Dell (Force10)",
        [11863] = "TP-Link", [3375] = "F5", [5596] = "Sophos", [2620] = "Check Point", [6876] = "VMware", [24681] = "QNAP", [6574] = "Synology", [1588] = "Brocade",
        [30065] = "Arista", [13464] = "Ruckus", [25053] = "Ruckus", [2] = "IBM", [232] = "HPE (Compaq)", [3076] = "Cisco (Altiga)", [367] = "Ricoh", [1602] = "Canon",
        [2435] = "Brother", [1248] = "Epson", [253] = "Xerox", [641] = "Lexmark",
    };

    public static string NormMac(string? s)
    {
        var h = Regex.Replace(s ?? "", "[^0-9a-fA-F]", "");
        return h.Length == 12 ? string.Join(':', Enumerable.Range(0, 6).Select(i => h.Substring(i * 2, 2))).ToLowerInvariant() : "";
    }

    public static string MacIndex(string mac) => string.Join('.', mac.Split(':').Select(x => Convert.ToInt32(x, 16)));

    static string MacFromRaw(byte[] raw) => raw.Length == 6 ? string.Join(':', raw.Select(b => b.ToString("x2"))) : "";

    public static string UptimeText(long ticks)
    {
        long s = ticks / 100, d = s / 86400; s %= 86400;
        long h = s / 3600; s %= 3600;
        return (d > 0 ? $"{d} d " : "") + $"{h} h {s / 60} m";
    }

    public static string VendorOf(string? objectId)
    {
        var m = Regex.Match(objectId ?? "", @"^1\.3\.6\.1\.4\.1\.(\d+)");
        if (!m.Success) return "";
        int n = int.Parse(m.Groups[1].Value);
        return Enterprises.GetValueOrDefault(n, $"Enterprise {n}");
    }

    static string Short(string s, int n = 90) => s.Length <= n ? s : s[..(n - 1)] + "…";

    static string Last(string oid) => oid[(oid.LastIndexOf('.') + 1)..];

    public static void Run(DiagJob job, string iface, string target, string community, string find)
    {
        try { RunInner(job, iface, target, community, find); }
        catch (Cancelled) { job.Result("Test", "Stopped", "Partial results retained"); }
    }

    static void RunInner(DiagJob job, string iface, string target, string community, string find)
    {
        var address = Diagnostics.Context(job, iface);
        if (address == null) return;
        if (community == "") community = "public";
        target = target.Trim();
        if (target == "" || target.ToLowerInvariant() is "gateway" or "gw")
        {
            target = N.GatewayFor(iface) ?? "";
            if (target == "") { job.Result("Target", "No gateway", "Enter a switch or device IP", "fail"); return; }
        }
        var ip = Diagnostics.Resolve(job, target, address.Ip);
        if (ip == null) { job.Result("Target", "Not resolved", target, "fail"); return; }

        Client? client = null;
        Dictionary<string, Bind> sys = new();
        foreach (var version in new[] { V2C, V1 })
        {
            job.Emit($"SNMP v{(version == V2C ? "2c" : "1")} GET system to {ip}:{Port}", T.DIM);
            var c = new Client(job, iface, address.Ip, ip, community, version);
            try { sys = c.Get(Sys.Select(x => x.Oid).ToList()); client = c; break; }
            catch (TimeoutException) { c.Dispose(); }
        }
        if (client == null)
        {
            job.Result("SNMP", "No reply", $"{ip} UDP 161: wrong community, an ACL, or SNMP is off. v3 is not supported.", "fail");
            return;
        }
        using (client) Report(job, client, iface, community, find, sys);
    }

    static void Report(DiagJob job, Client client, string iface, string community, string find, Dictionary<string, Bind> sys)
    {
        Bind? S(string key) => sys.GetValueOrDefault(Sys.First(x => x.Key == key).Oid);
        job.Result("SNMP", $"Answering ({(client.Version == V2C ? "v2c" : "v1")})", "Community accepted", "pass");
        var obj = S("object");
        var vendor = VendorOf(obj != null && obj.Tag == OID ? DecOid(obj.Raw) : "");
        var name = S("name") is { } n ? Text(n.Raw) : "";
        job.Result("Name", name != "" ? name : "(not set)", vendor, "pass");
        if (S("descr") is { } d) job.Result("Description", Short(Text(d.Raw)), "", "pass");
        if (S("uptime") is { } u) job.Result("Uptime", UptimeText(Num(u)), "Since the SNMP agent last restarted", "pass");
        var loc = S("location") is { } l ? Text(l.Raw) : "";
        var con = S("contact") is { } k ? Text(k.Raw) : "";
        if (loc != "" || con != "") job.Result("Location", loc != "" ? loc : "(not set)", con != "" ? $"Contact: {con}" : "", "pass");

        var clock = Stopwatch.StartNew();
        Dictionary<string, long> opers;
        try { opers = client.Walk(IfOper, 1000, null, clock, 25).ToDictionary(b => Last(b.Oid), Num); }
        catch (TimeoutException) { opers = new(); }
        var names = new Dictionary<string, string>();
        if (opers.Count > 0)
        {
            Dictionary<string, string> aliases = new();
            Dictionary<string, long> speeds = new();
            try
            {
                names = client.Walk(IfName, 1000, null, clock, 25).ToDictionary(b => Last(b.Oid), b => Text(b.Raw));
                if (names.Count == 0) names = client.Walk(IfDescr, 1000, null, clock, 25).ToDictionary(b => Last(b.Oid), b => Text(b.Raw));
                aliases = client.Walk(IfAlias, 1000, null, clock, 25).ToDictionary(b => Last(b.Oid), b => Text(b.Raw));
                speeds = client.Walk(IfSpeed, 1000, null, clock, 25).ToDictionary(b => Last(b.Oid), Num);
            }
            catch (TimeoutException) { }
            job.Result("Interfaces", $"{opers.Count(o => o.Value == 1)} up of {opers.Count}", "Full list in RAW", "pass");
            job.Emit("Interfaces (name · state · speed · description):", T.HEAD);
            foreach (var i in opers.Keys.OrderBy(int.Parse))
            {
                var state = opers[i] switch { 1 => "up", 2 => "down", 3 => "testing", 5 => "dormant", 6 => "not present", 7 => "lower down", var x => x.ToString() };
                var sp = speeds.GetValueOrDefault(i);
                var spText = sp > 0 ? (sp >= 1000 ? $"{sp / 1000} G" : $"{sp} M") : "";
                var line = $"  {names.GetValueOrDefault(i, "if" + i)} · {state}" + (spText != "" ? $" · {spText}" : "") + (aliases.GetValueOrDefault(i, "") != "" ? $" · {aliases[i]}" : "");
                job.Emit(line, opers[i] == 1 ? T.GOOD : T.DIM);
            }
        }
        else job.Result("Interfaces", "Not readable", "The agent did not return IF-MIB", "unknown");

        FindPort(job, client, iface, community, find, vendor, names);
    }

    static (string Mac, string Label) TargetMac(Client client, string iface, string find)
    {
        find = find.Trim();
        if (find == "") return (NormMac(N.Link(iface).Mac), $"this Pi ({iface})");
        var mac = NormMac(find);
        if (mac != "") return (mac, mac);
        if (N.IsIp(find))
        {
            N.Sh(new[] { "ping", "-4", "-n", "-c", "1", "-W", "1", "-I", iface, find }, 3);
            foreach (var nb in N.IpNeigh(iface))
                if (nb.Ip == find && NormMac(nb.Mac) != "") return (NormMac(nb.Mac), $"{find} (from this Pi's ARP)");
            try
            {
                var clock = Stopwatch.StartNew();
                foreach (var b in client.Walk(ArpPhys, 4000, null, clock, 15))
                    if (b.Oid.EndsWith("." + find) && MacFromRaw(b.Raw) != "") return (MacFromRaw(b.Raw), $"{find} (from the device's ARP)");
            }
            catch (TimeoutException) { }
        }
        return ("", find);
    }

    static void FindPort(DiagJob job, Client client, string iface, string community, string find, string vendor, Dictionary<string, string> names)
    {
        var (mac, label) = TargetMac(client, iface, find);
        if (mac == "") { job.Result("Find", "No MAC address", $"{label}: enter a MAC, or an IP on this subnet", "unknown"); return; }
        job.Emit($"Looking for {mac} in the forwarding tables", T.HEAD);
        var idx = MacIndex(mac);
        (long Port, string Vlan, string Comm)? found = null;
        var portMacs = new Dictionary<long, int>();
        var clock = Stopwatch.StartNew();
        try
        {
            foreach (var b in client.Walk(Dot1qFdbPort, 20000, null, clock, 30))
            {
                long port = Num(b);
                portMacs[port] = portMacs.GetValueOrDefault(port) + 1;
                var rest = b.Oid[(Dot1qFdbPort.Length + 1)..];
                int dot = rest.IndexOf('.');
                if (dot > 0 && rest[(dot + 1)..] == idx && port != 0) found = (port, rest[..dot], community);
            }
        }
        catch (TimeoutException) { }
        if (found == null)
        {
            try
            {
                var got = client.Get(new[] { $"{Dot1dFdbPort}.{idx}" });
                if (got.Count > 0 && Num(got.Values.First()) is var p && p != 0) found = (p, "", community);
            }
            catch (TimeoutException) { }
        }
        if (found == null && vendor.StartsWith("Cisco"))
        {
            List<string> vlans;
            try { vlans = client.Walk(CiscoVtpVlans, 512, null, clock, 30).Select(b => Last(b.Oid)).ToList(); }
            catch (TimeoutException) { vlans = new(); }
            vlans = vlans.Where(v => int.TryParse(v, out var x) && !(x >= 1002 && x <= 1005)).Take(32).ToList();
            if (vlans.Count > 0) job.Emit($"Cisco per-VLAN tables: {string.Join(", ", vlans)}", T.DIM);
            foreach (var vlan in vlans)
            {
                job.Check();
                try
                {
                    var got = client.Get(new[] { $"{Dot1dFdbPort}.{idx}" }, $"{community}@{vlan}");
                    if (got.Count > 0 && Num(got.Values.First()) is var p && p != 0) { found = (p, vlan, $"{community}@{vlan}"); break; }
                }
                catch (TimeoutException) { }
            }
        }
        if (found == null)
        {
            job.Result($"Find {label}", "Not in the MAC table", "Not seen on this device (another switch, aged out, or tables not exposed)", "unknown");
            return;
        }
        var (bport, fvlan, comm) = found.Value;
        string? ifIndex = null;
        try
        {
            var got = client.Get(new[] { $"{BasePortIfIndex}.{bport}" }, comm);
            if (got.Count > 0) ifIndex = Num(got.Values.First()).ToString();
        }
        catch (TimeoutException) { }
        string name = "", alias = "";
        if (ifIndex != null)
        {
            name = names.GetValueOrDefault(ifIndex, "");
            try
            {
                var got = client.Get(new[] { $"{IfName}.{ifIndex}", $"{IfAlias}.{ifIndex}", $"{IfDescr}.{ifIndex}" });
                string G(string o) => got.TryGetValue(o, out var b) ? Text(b.Raw) : "";
                if (name == "") name = G($"{IfName}.{ifIndex}") is { Length: > 0 } x ? x : G($"{IfDescr}.{ifIndex}");
                alias = G($"{IfAlias}.{ifIndex}");
            }
            catch (TimeoutException) { }
        }
        var where = name != "" ? name : ifIndex != null ? $"ifIndex {ifIndex}" : $"bridge port {bport}";
        var bits = new[] { fvlan != "" ? $"VLAN {fvlan}" : "", alias != "" ? $"\"{alias}\"" : "", $"bridge port {bport}" };
        job.Result($"Find {label}", where, string.Join(" · ", bits.Where(b => b != "")), "pass");
        int count = portMacs.GetValueOrDefault(bport);
        if (count > 4) job.Result("Port carries", $"{count} MAC addresses", "Probably an uplink or another switch: query the next device down", "unknown");
    }
}
