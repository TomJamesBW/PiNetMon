using System.Net;
using PiNetMon.Native;

namespace PiNetMon.Tools;

/// <summary>Parsed frame: every field received (Kv) plus headline facts (S).</summary>
public sealed class Parsed
{
    public List<(string Label, string Value)> Kv = new();
    public Dictionary<string, object?> S = new();
    public string Seen = "";
    public string KvSig => string.Join("\u0001", Kv.Select(k => k.Label + "=" + k.Value));
    public string? Str(string k) => S.TryGetValue(k, out var v) ? v?.ToString() : null;
    public int? Int(string k) => S.TryGetValue(k, out var v) && v is int i ? i : null;
}

/// <summary>Passive layer-2 discovery: LLDP, CDP, STP/RSTP/PVST+, DTP, VTP, LACP, 802.1X, VLAN tags (discovery.py).</summary>
public static class Discovery
{
    static readonly byte[] StpMac = Convert.FromHexString("0180c2000000");
    static readonly byte[] PvstMac = Convert.FromHexString("01000ccccccd");

    public static string Mac(ReadOnlySpan<byte> b) => string.Join(":", b.ToArray().Select(x => x.ToString("x2")));
    static string Txt(ReadOnlySpan<byte> b) { int z = b.IndexOf((byte)0); if (z >= 0) b = b[..z]; return System.Text.Encoding.UTF8.GetString(b).Trim(); }
    static string Ip(ReadOnlySpan<byte> b) => b.Length is 4 or 16 ? new IPAddress(b.ToArray()).ToString() : Convert.ToHexString(b).ToLowerInvariant();
    static string Hex(ReadOnlySpan<byte> b) => Convert.ToHexString(b).ToLowerInvariant();
    static int U16(ReadOnlySpan<byte> b, int o) => b[o] << 8 | b[o + 1];
    static uint U32(ReadOnlySpan<byte> b, int o) => (uint)(b[o] << 24 | b[o + 1] << 16 | b[o + 2] << 8 | b[o + 3]);

    static string Bits(long val, string[] names)
    {
        var s = string.Join(", ", names.Select((n, i) => (n, i)).Where(x => x.n != "" && (val & (1L << x.i)) != 0).Select(x => x.n));
        return s == "" ? "none" : s;
    }

    // ============================================================================ LLDP
    static readonly string[] LldpCaps = { "Other", "Repeater", "Bridge", "WLAN AP", "Router", "Telephone", "DOCSIS", "Station", "C-VLAN", "S-VLAN", "TPMR" };
    static readonly Dictionary<int, string> Mau = new() { [10] = "10BASE-T half", [11] = "10BASE-T full", [15] = "100BASE-TX half", [16] = "100BASE-TX full", [29] = "1000BASE-T half", [30] = "1000BASE-T full" };
    static readonly Dictionary<int, string> MedApps = new() { [1] = "Voice", [2] = "Voice signaling", [3] = "Guest voice", [4] = "Guest voice signaling", [5] = "Softphone voice", [6] = "Video conferencing", [7] = "Streaming video", [8] = "Video signaling" };
    static readonly Dictionary<int, string> MedInv = new() { [5] = "HW revision", [6] = "FW revision", [7] = "SW revision", [8] = "Serial number", [9] = "Manufacturer", [10] = "Model", [11] = "Asset ID" };
    static readonly Dictionary<int, string> MedClass = new() { [0] = "not defined", [1] = "Endpoint class I", [2] = "Endpoint class II", [3] = "Endpoint class III", [4] = "Network connectivity" };

    static (string, string) LldpId(int sub, ReadOnlySpan<byte> v, bool chassis)
    {
        int macSub = chassis ? 4 : 3, netSub = chassis ? 5 : 4;
        if (sub == macSub && v.Length == 6) return (Mac(v), "MAC");
        if (sub == netSub && v.Length >= 5) return (Ip(v[1..]), "IP");
        var names = chassis
            ? new Dictionary<int, string> { [1] = "chassis component", [2] = "interface alias", [3] = "port component", [6] = "interface name", [7] = "local" }
            : new Dictionary<int, string> { [1] = "interface alias", [2] = "port component", [5] = "interface name", [6] = "agent circuit ID", [7] = "local" };
        return (Txt(v), names.GetValueOrDefault(sub, $"subtype {sub}"));
    }

    public static Parsed ParseLldp(ReadOnlySpan<byte> p)
    {
        var r = new Parsed();
        int i = 0;
        while (i + 2 <= p.Length)
        {
            int h = U16(p, i), t = h >> 9, ln = h & 0x1FF;
            var v = p.Slice(i + 2, Math.Min(ln, p.Length - i - 2));
            i += 2 + ln;
            if (t == 0) break;
            try { LldpTlv(t, v, r); }
            catch (Exception) { r.Kv.Add(($"TLV {t} (malformed)", Hex(v))); }
        }
        return r;
    }

    static void LldpTlv(int t, ReadOnlySpan<byte> v, Parsed r)
    {
        var kv = r.Kv; var s = r.S;
        switch (t)
        {
            case 1: { var (val, kind) = LldpId(v[0], v[1..], true); kv.Add(("Chassis ID", $"{val} ({kind})")); s["chassis"] = val; break; }
            case 2: { var (val, kind) = LldpId(v[0], v[1..], false); kv.Add(("Port ID", $"{val} ({kind})")); s["port_id"] = val; break; }
            case 3: kv.Add(("TTL", $"{U16(v, 0)}s")); break;
            case 4: s["port_descr"] = Txt(v); kv.Add(("Port descr", Txt(v))); break;
            case 5: s["name"] = Txt(v); kv.Add(("System name", Txt(v))); break;
            case 6: kv.Add(("System descr", Txt(v))); s["descr"] = Txt(v); break;
            case 7: kv.Add(("Capabilities", Bits(U16(v, 0), LldpCaps))); kv.Add(("Enabled caps", Bits(U16(v, 2), LldpCaps))); break;
            case 8:
                {
                    int alen = v[0], sub = v[1];
                    var addr = v.Slice(2, alen - 1);
                    var a = sub is 1 or 2 ? Ip(addr) : Hex(addr);
                    kv.Add(("Mgmt address", a));
                    s.TryAdd("mgmt", a);
                    var rest = v[(1 + alen)..];
                    if (rest.Length >= 5) kv.Add(("Mgmt ifindex", U32(rest, 1).ToString()));
                    break;
                }
            case 127: LldpOrg(v[..3], v[3], v[4..], r); break;
            default: kv.Add(($"TLV type {t}", Hex(v))); break;
        }
    }

    static void LldpOrg(ReadOnlySpan<byte> oui, int sub, ReadOnlySpan<byte> d, Parsed r)
    {
        var kv = r.Kv; var s = r.S;
        var o = Hex(oui);
        if (o == "0080c2")
        {
            switch (sub)
            {
                case 1: { int pvid = U16(d, 0); kv.Add(("Port VLAN (PVID)", pvid.ToString())); s["pvid"] = pvid; break; }
                case 2: kv.Add(("Proto VLAN", $"{U16(d, 1)} ({((d[0] & 2) != 0 ? "enabled" : "disabled")})")); break;
                case 3:
                    {
                        int vid = U16(d, 0), nl = d[2];
                        var name = Txt(d.Slice(3, Math.Min(nl, d.Length - 3)));
                        kv.Add(("VLAN name", $"{vid} = {name}"));
                        if (!s.TryGetValue("vlan_names", out var vn) || vn is not Dictionary<int, string> map) s["vlan_names"] = map = new Dictionary<int, string>();
                        map[vid] = name;
                        break;
                    }
                case 4: kv.Add(("Protocol identity", Hex(d[1..]))); break;
                case 7:
                    {
                        int st = d[0]; uint pid = U32(d, 1);
                        kv.Add(("Link aggregation", $"{((st & 1) != 0 ? "capable" : "not capable")}, {((st & 2) != 0 ? "aggregated" : "not aggregated")}" + (pid != 0 ? $", agg port {pid}" : "")));
                        break;
                    }
                default: kv.Add(($"802.1 subtype {sub}", Hex(d))); break;
            }
        }
        else if (o == "00120f")
        {
            switch (sub)
            {
                case 1:
                    {
                        int an = d[0], adv = U16(d, 1), mau = U16(d, 3);
                        kv.Add(("Autoneg", $"{((an & 1) != 0 ? "supported" : "not supported")}, {((an & 2) != 0 ? "enabled" : "disabled")}"));
                        kv.Add(("Advertised caps", $"0x{adv:x4}"));
                        var mtxt = Mau.GetValueOrDefault(mau, $"MAU type {mau}");
                        kv.Add(("Switch port speed", mtxt));
                        s["mau"] = mtxt;
                        break;
                    }
                case 2:
                    {
                        int sup = d[0], pair = d[1], cls = d[2];
                        var parts = new List<string> { (sup & 1) != 0 ? "PSE (switch supplies power)" : "PD", cls != 0 ? $"class {cls - 1}" : "class ?", "pairs " + (pair == 1 ? "signal" : pair == 2 ? "spare" : pair.ToString()) };
                        if ((sup & 4) == 0) parts.Add("power disabled");
                        if (d.Length >= 8)
                        {
                            int req = U16(d, 4), alloc = U16(d, 6), tsp = d[3];
                            parts.Add((tsp & 0x80) != 0 ? "Type 1" : "Type 2");
                            parts.Add("priority " + ((tsp & 3) switch { 1 => "critical", 2 => "high", 3 => "low", _ => "unknown" }));
                            parts.Add($"requested {req / 10.0:0.0} W"); parts.Add($"allocated {alloc / 10.0:0.0} W");
                            s["poe"] = $"{alloc / 10.0:0.0} W allocated";
                        }
                        else s.TryAdd("poe", (sup & 2) != 0 ? "PoE capable" : "PoE info");
                        kv.Add(("PoE (802.3)", string.Join(", ", parts)));
                        break;
                    }
                case 4: kv.Add(("Max frame size", U16(d, 0).ToString())); break;
                case 3: kv.Add(("Link aggregation", Hex(d))); break;
                default: kv.Add(($"802.3 subtype {sub}", Hex(d))); break;
            }
        }
        else if (o == "0012bb")
        {
            if (sub == 1)
            {
                int caps = U16(d, 0), dev = d[2];
                kv.Add(("MED device", MedClass.GetValueOrDefault(dev, dev.ToString())));
                kv.Add(("MED caps", Bits(caps, new[] { "Capabilities", "Network policy", "Location", "Ext power PSE", "Ext power PD", "Inventory" })));
            }
            else if (sub == 2)
            {
                int app = d[0];
                int val = d[1] << 16 | d[2] << 8 | d[3];
                int unknown = val >> 23 & 1, tagged = val >> 22 & 1, vid = (val >> 9) & 0xFFF, prio = (val >> 6) & 7, dscp = val & 0x3F;
                var name = MedApps.GetValueOrDefault(app, $"app {app}");
                if (unknown != 0) kv.Add(($"Policy {name}", "unknown/not configured"));
                else
                {
                    kv.Add(($"Policy {name}", $"VLAN {vid} {(tagged != 0 ? "tagged" : "untagged")}, CoS {prio}, DSCP {dscp}"));
                    if (app == 1) s["voice_vlan"] = vid;
                }
            }
            else if (sub == 3) kv.Add(("MED location", $"format {d[0]}: {Hex(d[1..])}"));
            else if (sub == 4)
            {
                double w = U16(d, 1) / 10.0;
                kv.Add(("MED power", $"{w:0.0} W"));
                s.TryAdd("poe", $"{w:0.0} W (MED)");
            }
            else if (MedInv.TryGetValue(sub, out var inv)) kv.Add((inv, Txt(d)));
            else kv.Add(($"MED subtype {sub}", Hex(d)));
        }
        else kv.Add(($"Org {string.Join("-", oui.ToArray().Select(b => b.ToString("x2")))} #{sub}", Hex(d)));
    }

    // ============================================================================ CDP
    static readonly string[] CdpCaps = { "Router", "Trans-bridge", "SR-bridge", "Switch", "Host", "IGMP", "Repeater", "VoIP phone", "Remotely managed", "CVTA", "MAC relay" };

    static List<string> CdpAddrs(ReadOnlySpan<byte> v)
    {
        var outp = new List<string>();
        uint n = U32(v, 0);
        int i = 4;
        for (uint k = 0; k < n; k++)
        {
            int plen = v[i + 1];
            i += 2 + plen;
            int alen = U16(v, i);
            var addr = v.Slice(i + 2, alen);
            i += 2 + alen;
            outp.Add(alen is 4 or 16 ? Ip(addr) : Hex(addr));
        }
        return outp;
    }

    public static Parsed ParseCdp(ReadOnlySpan<byte> p)
    {
        var r = new Parsed();
        r.Kv.Add(("CDP version", p[0].ToString())); r.Kv.Add(("TTL", $"{p[1]}s"));
        int i = 4;
        while (i + 4 <= p.Length)
        {
            int t = U16(p, i), ln = U16(p, i + 2);
            if (ln < 4) break;
            var v = p.Slice(i + 4, Math.Min(ln - 4, p.Length - i - 4));
            i += ln;
            try { CdpTlv(t, v, r); }
            catch (Exception) { r.Kv.Add(($"TLV 0x{t:x4} (malformed)", Hex(v))); }
        }
        return r;
    }

    static void CdpTlv(int t, ReadOnlySpan<byte> v, Parsed r)
    {
        var kv = r.Kv; var s = r.S;
        switch (t)
        {
            case 0x01: s["name"] = Txt(v); kv.Add(("Device ID", Txt(v))); break;
            case 0x02: { var a = CdpAddrs(v); kv.Add(("Addresses", string.Join(", ", a))); if (a.Count > 0) s.TryAdd("mgmt", a[0]); break; }
            case 0x03: s["port_id"] = Txt(v); kv.Add(("Port ID", Txt(v))); break;
            case 0x04: kv.Add(("Capabilities", Bits(U32(v, 0), CdpCaps))); break;
            case 0x05:
                {
                    var lines = System.Text.Encoding.UTF8.GetString(v).Split('\n').Select(l => l.Trim()).Where(l => l != "").ToList();
                    kv.Add(("Software", string.Join("\n", lines.Take(4))));
                    s["descr"] = lines.Count > 0 ? lines[0] : "";
                    break;
                }
            case 0x06: s["platform"] = Txt(v); kv.Add(("Platform", Txt(v))); break;
            case 0x07: kv.Add(("IP prefixes", Hex(v))); break;
            case 0x08: { var h = Hex(v); kv.Add(("Protocol hello", h[..Math.Min(32, h.Length)])); break; }
            case 0x09: kv.Add(("VTP domain", Txt(v) is var dn && dn != "" ? dn : "(none)")); break;
            case 0x0A: s["native_vlan"] = U16(v, 0); kv.Add(("Native VLAN", U16(v, 0).ToString())); break;
            case 0x0B: s["duplex"] = v[0] != 0 ? "full" : "half"; kv.Add(("Duplex", (string)s["duplex"]!)); break;
            case 0x0E:
                {
                    var vids = new List<int>();
                    for (int j = 0; j < v.Length - 2; j += 3) vids.Add(U16(v, j + 1));
                    if (vids.Count > 0) s["voice_vlan"] = vids[0];
                    kv.Add(("Voice VLAN", string.Join(", ", vids)));
                    break;
                }
            case 0x0F: kv.Add(("Voice VLAN query", Hex(v))); break;
            case 0x10: { int mw = U16(v, 0); kv.Add(("Power", $"{mw / 1000.0:0.0} W")); s["poe"] = $"{mw / 1000.0:0.0} W"; break; }
            case 0x11: kv.Add(("MTU", U32(v, 0).ToString())); break;
            case 0x12: kv.Add(("Trust bitmap", $"0x{v[0]:x2}")); break;
            case 0x13: kv.Add(("Untrusted CoS", v[0].ToString())); break;
            case 0x14: kv.Add(("System name", Txt(v))); s.TryAdd("name", Txt(v)); break;
            case 0x15: kv.Add(("System OID", Hex(v))); break;
            case 0x16: kv.Add(("Mgmt addresses", string.Join(", ", CdpAddrs(v)))); break;
            case 0x17: kv.Add(("Location", Txt(v[1..]))); break;
            case 0x19: kv.Add(("Power requested", Hex(v))); break;
            case 0x1A:
                if (v.Length >= 12) { uint avail = U32(v, 4); kv.Add(("Power available", $"{avail / 1000.0:0.0} W")); s.TryAdd("poe", $"{avail / 1000.0:0.0} W available"); }
                else kv.Add(("Power available", Hex(v)));
                break;
            default:
                {
                    bool printable = v.ToArray().All(c => c >= 32 && c < 127);
                    var val = printable ? Txt(v) : Hex(v);
                    kv.Add(($"TLV 0x{t:x4}", val[..Math.Min(80, val.Length)]));
                    break;
                }
        }
    }

    // ============================================================================ STP
    static (int Pri, int Ext, string Mac) Bid(ReadOnlySpan<byte> b) { int pri = U16(b, 0); return (pri & 0xF000, pri & 0x0FFF, Mac(b.Slice(2, 6))); }

    public static Parsed? ParseBpdu(ReadOnlySpan<byte> b, bool pvst = false)
    {
        if (b.Length < 4) return null;
        int ver = b[2], typ = b[3];
        if (typ == 0x80) { var tcn = new Parsed(); tcn.Kv.Add(("BPDU", "Topology change notification")); tcn.S["key"] = "TCN:0"; return tcn; }
        if (b.Length < 35) return null;
        int flags = b[4];
        var (rp, rext, rmac) = Bid(b.Slice(5, 8));
        uint cost = U32(b, 13);
        var (bp, bext, bmac) = Bid(b.Slice(17, 8));
        int port = U16(b, 25);
        double age = U16(b, 27) / 256.0, maxage = U16(b, 29) / 256.0, hello = U16(b, 31) / 256.0, fwd = U16(b, 33) / 256.0;
        var proto = ver switch { 0 => "STP (802.1D)", 2 => "RSTP (802.1w)", 3 => "MSTP (802.1s)", _ => $"v{ver}" };
        if (pvst) proto = ver >= 2 ? "Rapid-PVST+" : "PVST+";
        var r = new Parsed();
        r.Kv.AddRange(new[]
        {
            ("Protocol", proto), ("VLAN / instance", rext != 0 ? rext.ToString() : "0 (CST/MST0)"), ("Root bridge", $"{rp + rext} ({rp}+{rext}) {rmac}"),
            ("Root path cost", cost.ToString()), ("Switch bridge ID", $"{bp + bext} {bmac}"),
            ("Switch port ID", $"0x{port:x4} (prio {(port >> 12) * 16}, port {port & 0xFFF})"),
            ("Timers", $"hello {hello:0}s, max age {maxage:0}s, fwd delay {fwd:0}s, msg age {age:0}s"),
        });
        if (ver >= 2)
        {
            r.Kv.Add(("Port role", new[] { "unknown", "alternate/backup", "root", "designated" }[(flags >> 2) & 3]));
            r.Kv.Add(("Flags", Bits(flags, new[] { "TC", "proposal", "", "", "learning", "forwarding", "agreement", "TC-ack" })));
        }
        else if ((flags & 1) != 0) r.Kv.Add(("Flags", "topology change"));
        r.S["key"] = $"{(pvst ? "PVST" : "IEEE")}:{rext}";
        r.S["vlan"] = rext; r.S["root"] = rmac; r.S["root_is_switch"] = rmac == bmac; r.S["cost"] = (int)cost;
        if (rmac == bmac) r.Kv.Add(("Note", "this switch is the root bridge"));
        return r;
    }

    // ============================================================================ others
    public static Parsed ParseDtp(ReadOnlySpan<byte> p)
    {
        var r = new Parsed();
        r.Kv.Add(("DTP version", p[0].ToString()));
        int i = 1;
        while (i + 4 <= p.Length)
        {
            int t = U16(p, i), ln = U16(p, i + 2);
            if (ln < 4) break;
            var v = p.Slice(i + 4, Math.Min(ln - 4, p.Length - i - 4));
            i += ln;
            if (t == 1) r.Kv.Add(("VTP domain", Txt(v) is var d && d != "" ? d : "(none)"));
            else if (t == 2 && v.Length > 0)
            {
                var tos = (v[0] & 0x80) != 0 ? "trunk" : "access";
                var tas = (v[0] & 7) switch { 1 => "on (trunk)", 2 => "off", 3 => "dynamic desirable", 4 => "dynamic auto", _ => $"0x{v[0]:x2}" };
                r.Kv.Add(("Admin mode", tas)); r.Kv.Add(("Oper status", tos));
                r.S["mode"] = tas; r.S["oper"] = tos;
            }
            else if (t == 3 && v.Length > 0) r.Kv.Add(("Trunk encapsulation", $"0x{v[0]:x2}"));
            else if (t == 4 && v.Length >= 6) r.Kv.Add(("Neighbor", Mac(v[..6])));
        }
        return r;
    }

    public static Parsed? ParseVtp(ReadOnlySpan<byte> p)
    {
        if (p.Length < 4) return null;
        int ver = p[0], code = p[1], dlen = p[3];
        var dom = Txt(p.Slice(4, Math.Min(Math.Min(dlen, 32), p.Length - 4)));
        var kind = code switch { 1 => "summary advert", 2 => "subset advert", 3 => "advert request", 4 => "join", _ => code.ToString() };
        var r = new Parsed();
        r.Kv.Add(("VTP version", ver.ToString())); r.Kv.Add(("Domain", dom != "" ? dom : "(none)")); r.Kv.Add(("Message", kind));
        r.S["domain"] = dom;
        return r;
    }

    static readonly string[] LacpState = { "activity", "short timeout", "aggregatable", "in sync", "collecting", "distributing", "defaulted", "expired" };

    public static Parsed? ParseLacp(ReadOnlySpan<byte> p)
    {
        if (p.Length < 22 || p[0] != 1 || p[2] != 1) return null;
        int sp = U16(p, 4); var smac = Mac(p.Slice(6, 6)); int key = U16(p, 12), pp = U16(p, 14), port = U16(p, 16), st = p[18];
        var r = new Parsed();
        r.Kv.AddRange(new[] { ("Actor system", $"{smac} (prio {sp})"), ("Actor key", key.ToString()), ("Actor port", $"{port} (prio {pp})"), ("Actor state", Bits(st, LacpState)) });
        r.S["key"] = key;
        return r;
    }

    public static Parsed? ParseEapol(ReadOnlySpan<byte> p)
    {
        if (p.Length < 4) return null;
        int ver = p[0], typ = p[1];
        var kind = typ switch { 0 => "EAP packet", 1 => "EAPOL-Start", 2 => "EAPOL-Logoff", 3 => "EAPOL-Key", _ => typ.ToString() };
        var r = new Parsed();
        r.Kv.Add(("EAPOL version", ver.ToString())); r.Kv.Add(("Frame", kind));
        if (typ == 0 && p.Length >= 9)
        {
            var code = p[4] switch { 1 => "Request", 2 => "Response", 3 => "Success", 4 => "Failure", _ => p[4].ToString() };
            var etype = p[4] is 1 or 2 ? p[8] switch { 1 => "Identity", 4 => "MD5", 13 => "TLS", 21 => "TTLS", 25 => "PEAP", _ => p[8].ToString() } : "";
            r.Kv.Add(("EAP", $"{code} {etype}".Trim()));
        }
        return r;
    }

    // ============================================================================ sniffer
    public sealed class Sniffer
    {
        public readonly string Iface;
        public readonly double Duration;
        public volatile bool Cancel, Done;
        public volatile int Version;
        public string? Error;
        public readonly DateTime Started = DateTime.UtcNow;
        public readonly Dictionary<string, Parsed> Lldp = new(), Cdp = new(), Stp = new();
        public Parsed? Dtp, Vtp, Lacp, Eapol;
        public readonly Dictionary<int, int> Vlans = new();
        public int Frames, Untagged;
        public readonly HashSet<string> Macs = new();
        public readonly object Gate = new();

        public Sniffer(string iface, double duration = 65) { Iface = iface; Duration = duration; }
        public double Elapsed => (DateTime.UtcNow - Started).TotalSeconds;
        public bool IsAlive => !Done;

        public void Start() => new Thread(Run) { IsBackground = true, Name = "sniffer" }.Start();

        void Set(Dictionary<string, Parsed> store, string key, Parsed val)
        {
            val.Seen = DateTime.Now.ToString("HH:mm:ss");
            lock (Gate)
            {
                store.TryGetValue(key, out var old);
                store[key] = val;
                if (old == null || old.KvSig != val.KvSig) Version++;
            }
        }

        void Run()
        {
            RawPacket sock;
            try { sock = new RawPacket(Iface); }
            catch (UnauthorizedAccessException e) { Error = e.Message; Version++; Done = true; return; }
            catch (Exception e) { Error = e.Message.StartsWith("capture") ? e.Message : $"capture unavailable: {e.Message}"; Version++; Done = true; return; }
            try
            {
                var buf = new byte[4096];
                var end = Started.AddSeconds(Duration);
                while (!Cancel && DateTime.UtcNow < end)
                {
                    int n = sock.Receive(buf, out var vlan, out var outgoing);
                    if (n == 0) continue;
                    if (n < 0) { Error = "receive failed"; break; }
                    if (outgoing) continue;
                    try { Handle(buf.AsSpan(0, n), vlan); } catch (Exception) { }
                }
            }
            finally { sock.Dispose(); Version++; Done = true; }
        }

        public void Handle(ReadOnlySpan<byte> d, int? vlan = null)
        {
            if (d.Length < 14) return;
            var dst = d[..6]; var src = d.Slice(6, 6);
            int et = U16(d, 12), off = 14;
            var tags = new HashSet<int>();
            if (vlan != null) tags.Add(vlan.Value);
            while (et is 0x8100 or 0x88A8 or 0x9100 && d.Length >= off + 4)
            {
                tags.Add(U16(d, off) & 0xFFF);
                et = U16(d, off + 2);
                off += 4;
            }
            var srcMac = Mac(src);
            lock (Gate)
            {
                Frames++;
                if (Macs.Count < 5000) Macs.Add(srcMac);
                if (tags.Count > 0)
                    foreach (var tag in tags) { if (!Vlans.ContainsKey(tag)) Version++; Vlans[tag] = Vlans.GetValueOrDefault(tag) + 1; }
                else Untagged++;
            }
            var p = d[off..];
            if (et == 0x88CC) Set(Lldp, srcMac, ParseLldp(p));
            else if (et == 0x888E)
            {
                var r = ParseEapol(p);
                if (r != null) { r.S["src"] = srcMac; lock (Gate) { Eapol = r; Version++; } }
            }
            else if (et == 0x8809)
            {
                var r = ParseLacp(p);
                if (r != null) lock (Gate) if (Lacp == null) { Lacp = r; Version++; }
            }
            else if (et <= 1500 || et == 0x8870)
            {
                if (dst.SequenceEqual(StpMac) && p.Length >= 3 && p[0] == 0x42 && p[1] == 0x42)
                {
                    var r = ParseBpdu(p[3..]);
                    if (r != null) Set(Stp, (string)r.S["key"]!, r);
                }
                else if (p.Length >= 8 && p[0] == 0xaa && p[1] == 0xaa && p[2] == 0x03 && p[3] == 0 && p[4] == 0 && p[5] == 0x0c)
                {
                    int pid = U16(p, 6);
                    var body = p[8..];
                    if (pid == 0x2000) Set(Cdp, srcMac, ParseCdp(body));
                    else if (pid == 0x2004)
                    {
                        var r = ParseDtp(body);
                        lock (Gate) if (Dtp == null || Dtp.KvSig != r.KvSig) { Dtp = r; Version++; }
                    }
                    else if (pid == 0x2003)
                    {
                        var r = ParseVtp(body);
                        if (r != null) lock (Gate) if (Vtp == null) { Vtp = r; Version++; }
                    }
                    else if (pid == 0x010B && dst.SequenceEqual(PvstMac))
                    {
                        var r = ParseBpdu(body, true);
                        if (r != null) Set(Stp, (string)r.S["key"]!, r);
                    }
                }
            }
        }
    }
}
