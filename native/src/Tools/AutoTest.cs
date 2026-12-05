using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Tools;

/// <summary>AutoTest run: a DiagJob that also builds the persisted report.</summary>
public sealed class AutoTestJob : DiagJob
{
    public JsonObject Report = new();
    public volatile string Phase = "Starting";
    public string? SavedPath;
    public string SaveMessage = "";
    public AutoTestJob(Action<AutoTestJob> fn) : base(j => fn((AutoTestJob)j)) { }
}

/// <summary>Repeatable, bounded, adapter-specific AutoTest without changing IP configuration (autotest.py).</summary>
public static class AutoTest
{
    public static readonly string[] Checks = { "wifi_connect", "link", "address", "switch", "dhcp", "gateway", "dns", "tcp", "https", "stability", "counters", "wifi" };
    public static readonly Dictionary<string, string> Labels = new()
    {
        ["link"] = "Link", ["address"] = "IPv4 addressing", ["switch"] = "Switch / VLAN", ["dhcp"] = "DHCP offers",
        ["wifi_connect"] = "Wi-Fi connection", ["gateway"] = "Gateway reachability", ["dns"] = "DNS lookup", ["tcp"] = "TCP service",
        ["https"] = "HTTPS / TLS", ["stability"] = "Ping stability", ["counters"] = "Interface health", ["wifi"] = "Wi-Fi link",
    };
    public static readonly Dictionary<string, string> VlanSources = new()
    {
        ["advertised"] = "Switch advertisement (LLDP / CDP)",
        ["tagged"] = "Tagged traffic (e.g. UniFi)",
    };
    static readonly Regex HostRe = new(@"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$");

    public static JsonObject Base() => new()
    {
        ["speed"] = 0, ["subnet"] = "", ["gateway"] = "", ["dns_server"] = "", ["vlan"] = "", ["vlan_source"] = "advertised",
        ["hostname"] = "example.com", ["internal_hostname"] = "", ["discovery_seconds"] = 15, ["ping_count"] = 5, ["tcp_port"] = 443,
        ["wifi_ssid"] = "", ["wifi_security"] = "wpa-psk", ["wifi_hidden"] = false,
    };

    static JsonObject Builtin(string id, string name, string[] checks, int? discovery = null)
    {
        var p = Base();
        p["id"] = id; p["name"] = name;
        if (discovery != null) p["discovery_seconds"] = discovery;
        p["checks"] = new JsonArray(checks.Select(c => (JsonNode?)c).ToArray());
        return p;
    }

    public static List<JsonObject> BuiltinProfiles() => new()
    {
        Builtin("quick", "Quick connection", new[] { "link", "address", "gateway", "dns", "tcp", "https" }),
        Builtin("office", "Office network", new[] { "link", "address", "switch", "dhcp", "gateway", "dns", "tcp", "https", "stability", "counters" }, 30),
        Builtin("wifi", "Wi-Fi connection", new[] { "wifi_connect", "link", "address", "wifi", "gateway", "dns", "tcp", "https", "stability", "counters" }),
    };

    public static Rgb Colour(string status) => status switch
    {
        "pass" => T.GOOD, "fail" => T.BAD, "warning" => T.WARN, "unknown" => T.WARN, "skipped" => T.DIM, "cancelled" => T.WARN, _ => T.WARN,
    };

    public static List<string> CheckList(JsonNode? p) => (p?["checks"] as JsonArray)?.Select(c => c?.ToString() ?? "").ToList() ?? new();

    public static List<JsonObject> Profiles(Config cfg)
    {
        var o = BuiltinProfiles();
        if (cfg.Get("autotest_profiles") is JsonArray custom)
            foreach (var p in custom)
            {
                if (p is not JsonObject po || po["id"] is not System.Text.Json.Nodes.JsonValue) continue;
                try { o.Add(ValidateProfile(po)); } catch (FormatException) { } catch (InvalidOperationException) { }
            }
        return o;
    }

    static int ToInt(JsonNode? n, string field)
    {
        if (n is JsonValue v)
        {
            if (v.TryGetValue<int>(out var i)) return i;
            if (v.TryGetValue<double>(out var d) && d == Math.Floor(d)) return (int)d;
            if (v.TryGetValue<string>(out var s) && int.TryParse(s.Trim(), out var si)) return si;
            if (v.TryGetValue<bool>(out var b)) return b ? 1 : 0;
        }
        throw new FormatException("Invalid " + field);
    }

    public static JsonObject ValidateProfile(JsonObject profile)
    {
        var allowed = Base().Select(k => k.Key).Concat(new[] { "id", "name", "checks" }).ToHashSet();
        var p = Base();
        foreach (var (k, v) in profile) if (allowed.Contains(k)) p[k] = v?.DeepClone();
        if (p["name"] is not JsonValue nv || !nv.TryGetValue<string>(out var name) || name.Trim() == "") throw new FormatException("Enter a profile name");
        var checks = p["checks"] as JsonArray;
        if (checks == null || checks.Count == 0 || checks.Any(c => c is not JsonValue cv || !cv.TryGetValue<string>(out var cs) || !Checks.Contains(cs)))
            throw new FormatException("Choose at least one supported test");
        var list = checks.Select(c => c!.ToString()).Distinct().ToList();
        if (list.Contains("wifi_connect"))
        {
            list = new[] { "wifi_connect" }.Concat(list.Where(c => c != "wifi_connect")).ToList();
            var ssid = p["wifi_ssid"] is JsonValue sv && sv.TryGetValue<string>(out var ss) ? ss : null;
            if (ssid == null || Encoding.UTF8.GetByteCount(ssid) is < 1 or > 32) throw new FormatException("Choose a Wi-Fi SSID in Profile (1–32 bytes)");
            if (N.S(p, "wifi_security") is not ("open" or "wpa-psk" or "sae")) throw new FormatException("Wi-Fi connection tests support Open, WPA2/WPA3 Personal or WPA3 Personal");
            if (p["wifi_hidden"] is not JsonValue hv || !hv.TryGetValue<bool>(out _)) throw new FormatException("Choose visible or hidden SSID");
        }
        p["checks"] = new JsonArray(list.Select(c => (JsonNode?)c).ToArray());
        foreach (var (field, low, high) in new[] { ("speed", 0, 10000), ("discovery_seconds", 3, 65), ("ping_count", 2, 30), ("tcp_port", 1, 65535) })
        {
            int v = ToInt(p[field], field);
            if (v < low || v > high) throw new FormatException($"{field}: enter {low}–{high}");
            p[field] = v;
        }
        foreach (var field in new[] { "hostname", "internal_hostname" })
        {
            if (p[field] is not JsonValue hv2 || !hv2.TryGetValue<string>(out var h) || (h != "" && !HostRe.IsMatch(h))) throw new FormatException("Enter a hostname for " + field);
        }
        if (list.Any(c => c is "dns" or "tcp" or "https") && N.S(p, "hostname") == "") throw new FormatException("A hostname is required for DNS / HTTPS");
        foreach (var field in new[] { "gateway", "dns_server" })
        {
            var s = N.S(p, field);
            if (s == "") continue;
            if (!IPAddress.TryParse(s, out var ip) || ip.AddressFamily != AddressFamily.InterNetwork || s.Count(ch => ch == '.') != 3) throw new FormatException($"'{s}' does not appear to be an IPv4 address");
            p[field] = ip.ToString();
        }
        var subnet = N.S(p, "subnet");
        if (subnet != "")
        {
            var net = Diagnostics.ParseCidr(subnet.Contains('/') ? subnet : subnet + "/32") ?? throw new FormatException($"'{subnet}' does not appear to be an IPv4 network");
            var mask = net.Prefix == 0 ? 0u : uint.MaxValue << (32 - net.Prefix);
            p["subnet"] = $"{Diagnostics.FromU(Diagnostics.ToU(net.Ip) & mask)}/{net.Prefix}";
        }
        if (!VlanSources.ContainsKey(N.S(p, "vlan_source"))) throw new FormatException("Choose how the VLAN is checked");
        if (N.S(p, "vlan") != "")
        {
            int vl = ToInt(p["vlan"], "vlan");
            if (vl is < 1 or > 4094) throw new FormatException("VLAN must be 1–4094");
            p["vlan"] = vl;
        }
        return p;
    }

    public static void ValidateWifiPassword(JsonObject profile, string? password)
    {
        if (N.S(profile, "wifi_security") == "open") return;
        if (string.IsNullOrEmpty(password)) throw new FormatException("Enter the Wi-Fi password for this session");
        if (N.S(profile, "wifi_security") == "wpa-psk")
        {
            int n = Encoding.UTF8.GetByteCount(password);
            if (!(n is >= 8 and <= 63 || Regex.IsMatch(password, "^[A-Fa-f0-9]{64}$"))) throw new FormatException("Personal Wi-Fi requires 8–63 bytes or a 64-digit hex key");
        }
    }

    // ---------------------------------------------------------------- profile files (USB import)
    public const string ProfileSchema = "pinetmon.autotest_profile";
    public static readonly string ProfileDir = Path.Combine("PiNetMon", "profiles");
    const int MaxProfileBytes = 64 * 1024, MaxProfileFiles = 200;
    static readonly Regex ProfileIdRe = new("^custom-[a-z0-9][a-z0-9-]{3,39}$");
    static readonly string[] SecretKeys = { "password", "wifi_password", "psk", "passphrase", "secret" };

    public static JsonObject ParseProfileFile(byte[] data)
    {
        JsonNode? doc;
        try { doc = JsonNode.Parse(data); } catch (JsonException e) { throw new FormatException(e.Message); }
        if (doc is not JsonObject d || N.S(d, "schema") != ProfileSchema || d["schema_version"]?.ToString() != "1") throw new FormatException("Not a PiNetMon AutoTest profile");
        if (d["profile"] is not JsonObject profile) throw new FormatException("Profile is missing");
        if (profile.Any(kv => SecretKeys.Contains(kv.Key.ToLowerInvariant()))) throw new FormatException("Profile files must not contain Wi-Fi passwords");
        var p = ValidateProfile(profile);
        if (!ProfileIdRe.IsMatch(N.S(p, "id"))) p["id"] = "custom-" + Convert.ToHexString(RandomNumberGenerator.GetBytes(5)).ToLowerInvariant();
        var nm = N.S(p, "name").Trim();
        p["name"] = nm[..Math.Min(60, nm.Length)];
        return p;
    }

    public static (List<(string Name, JsonObject Profile)>, List<string>) UsbProfiles(string root)
    {
        var dir = Reports.Inside(root, ProfileDir);
        var found = new List<(string, JsonObject)>();
        var warnings = new List<string>();
        if (!Directory.Exists(dir)) return (found, warnings);
        foreach (var path in Directory.GetFiles(dir, "*.json").OrderBy(p => p, StringComparer.Ordinal).Take(MaxProfileFiles))
        {
            var name = Path.GetFileName(path);
            if (name.StartsWith('.')) continue;   // macOS ._ AppleDouble files
            try
            {
                var fi = new FileInfo(path);
                if (fi.LinkTarget != null || fi.Length > MaxProfileBytes) throw new FormatException("symlink or file exceeds 64 KB");
                found.Add((name, ParseProfileFile(File.ReadAllBytes(path))));
            }
            catch (Exception e) when (e is IOException or FormatException or UnauthorizedAccessException or InvalidOperationException) { warnings.Add(name + ": " + e.Message); }
        }
        return (found, warnings);
    }

    /// <summary>Add or replace (same id) a profile in the on-device library and select it.</summary>
    public static bool ImportProfile(Config cfg, JsonObject profile)
    {
        profile = ValidateProfile(profile);
        if (!ProfileIdRe.IsMatch(N.S(profile, "id"))) throw new FormatException("Imported profiles need a custom ID");
        var existing = cfg.Get("autotest_profiles") as JsonArray ?? new JsonArray();
        var custom = existing.Where(p => p is JsonObject po && N.S(po, "id") != N.S(profile, "id")).Select(p => p!.DeepClone()).ToList();
        bool replaced = custom.Count != existing.Count;
        custom.Add(profile);
        cfg.Set("autotest_profiles", new JsonArray(custom.ToArray()), save: false);
        cfg.Set("autotest_profile", N.S(profile, "id"));
        return replaced;
    }

    public static void SaveCustom(Config cfg, JsonObject profile)
    {
        var existing = cfg.Get("autotest_profiles") as JsonArray ?? new JsonArray();
        var custom = existing.Where(p => p is JsonObject po && N.S(po, "id") != N.S(profile, "id")).Select(p => p!.DeepClone()).ToList();
        custom.Add(profile.DeepClone());
        cfg.Set("autotest_profiles", new JsonArray(custom.ToArray()), save: false);
        cfg.Set("autotest_profile", N.S(profile, "id"));
    }

    // ---------------------------------------------------------------- verdicts
    public static string Overall(IEnumerable<string> statuses)
    {
        var s = statuses.ToHashSet();
        foreach (var k in new[] { "fail", "warning" }) if (s.Contains(k)) return k;
        return s.Contains("pass") ? "pass" : "unknown";
    }

    public static string StatusLabel(JsonObject report)
    {
        var checks = (report["checks"] as JsonArray ?? new()).Select(c => N.S(c, "status")).ToList();
        var status = N.S(report, "status", "unknown");
        if (status == "unknown" && Overall(checks) == "pass") status = "pass";
        if (status == "pass" && checks.Contains("unknown")) return "Pass (with Unknown)";
        return status.Length > 0 ? char.ToUpper(status[0]) + status[1..] : status;
    }

    public static void Record(AutoTestJob job, string name, string status, object? value, string detail = "", object? expected = null, string evidence = "")
    {
        var check = new JsonObject { ["name"] = name, ["status"] = status, ["value"] = JsonValue(value), ["detail"] = detail };
        if (expected != null) check["expected"] = JsonValue(expected);
        if (evidence != "") check["evidence"] = evidence.Length > 32768 ? evidence[..32768] : evidence;
        lock (job.Report) ((JsonArray)job.Report["checks"]!).Add(check);
        var colour = Colour(status);
        job.AddCard(new Card(name, value?.ToString() ?? "None", detail, colour, Expected: expected?.ToString(), Evidence: evidence == "" ? null : check["evidence"]!.ToString()));
        job.Emit(name + ": " + (value?.ToString() ?? "None") + (detail != "" ? ". " + detail : ""), colour);
        if (evidence != "") job.Emit(check["evidence"]!.ToString(), T.DIM);
    }

    static JsonNode? JsonValue(object? v) => v switch
    {
        null => null,
        JsonNode n => n.DeepClone(),
        int i => i,
        long l => l,
        double d => d,
        bool b => b,
        _ => v.ToString(),
    };

    static JsonObject LastCheck(AutoTestJob job) { lock (job.Report) return (JsonObject)((JsonArray)job.Report["checks"]!)[^1]!; }

    // ---------------------------------------------------------------- probes
    static void WaitChild(AutoTestJob job, Func<bool> alive, Action stop, double timeout)
    {
        var sw = Stopwatch.StartNew();
        try
        {
            while (alive())
            {
                job.Check();
                if (sw.Elapsed.TotalSeconds >= timeout) throw new TimeoutException("Probe exceeded its time limit");
                Thread.Sleep(100);
            }
        }
        finally
        {
            stop();
            var end = Stopwatch.StartNew();
            while (alive() && end.ElapsedMilliseconds < 2000) Thread.Sleep(50);
        }
    }

    static int SkipName(byte[] data, int pos)
    {
        int count = 0;
        while (pos < data.Length)
        {
            int size = data[pos++];
            if (size == 0) return pos;
            if ((size & 0xc0) == 0xc0)
            {
                if (pos >= data.Length) throw new FormatException("Truncated DNS pointer");
                return pos + 1;
            }
            if (size > 63 || pos + size > data.Length) throw new FormatException("Malformed DNS name");
            pos += size;
            if (++count > 128) break;
        }
        throw new FormatException("Truncated DNS name");
    }

    static int U16(byte[] d, int o) => d[o] << 8 | d[o + 1];

    public static List<string> ParseDns(byte[] data, int transaction)
    {
        if (data.Length < 12) throw new FormatException("Truncated DNS reply");
        int xid = U16(data, 0), flags = U16(data, 2), questions = U16(data, 4), answers = U16(data, 6);
        if (xid != transaction || (flags & 0x8000) == 0) throw new FormatException("Unexpected DNS reply");
        if ((flags & 0x0200) != 0) throw new FormatException("DNS response truncated; use DNS Lookup for TCP fallback");
        int rcode = flags & 15;
        if (rcode != 0) throw new FormatException("DNS response code " + rcode);
        int pos = 12;
        var ips = new List<string>();
        for (int i = 0; i < questions; i++) pos = SkipName(data, pos) + 4;
        for (int i = 0; i < answers; i++)
        {
            pos = SkipName(data, pos);
            if (pos + 10 > data.Length) throw new FormatException("Truncated DNS answer");
            int typ = U16(data, pos), cls = U16(data, pos + 2), length = U16(data, pos + 8);
            pos += 10;
            if (pos + length > data.Length) throw new FormatException("Truncated DNS answer");
            if (typ == 1 && cls == 1 && length == 4) ips.Add($"{data[pos]}.{data[pos + 1]}.{data[pos + 2]}.{data[pos + 3]}");
            pos += length;
        }
        return ips;
    }

    static (List<string>, double) DnsQuery(AutoTestJob job, string iface, IPAddress source, string server, string hostname)
    {
        job.Check();
        var idn = new System.Globalization.IdnMapping();
        var labels = hostname.TrimEnd('.').Split('.').Select(l => Encoding.ASCII.GetBytes(idn.GetAscii(l))).ToList();
        if (labels.Any(l => l.Length == 0 || l.Length > 63)) throw new FormatException("Invalid DNS hostname");
        int transaction = RandomNumberGenerator.GetInt32(65536);
        var q = new List<byte> { (byte)(transaction >> 8), (byte)transaction, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0 };
        foreach (var l in labels) { q.Add((byte)l.Length); q.AddRange(l); }
        q.AddRange(new byte[] { 0, 0, 1, 0, 1 });
        using var sock = Cloud.UdpSocket(iface, source);
        sock.ReceiveTimeout = 2000;
        sock.Connect(IPAddress.Parse(server), 53);
        var sw = Stopwatch.StartNew();
        sock.Send(q.ToArray());
        var buf = new byte[65535];
        int n = sock.Receive(buf);
        var ips = ParseDns(buf[..n], transaction);
        if (ips.Count == 0) throw new FormatException("No IPv4 A answer");
        return (ips, sw.Elapsed.TotalMilliseconds);
    }

    static string? Resolver(string iface, JsonObject profile)
    {
        var fixedServer = N.S(profile, "dns_server");
        if (fixedServer != "") return fixedServer;
        // Prefer the selected link's configuration over the machine-wide resolver.
        var servers = new List<string>();
        if (N.Have("nmcli"))
        {
            var (rc, output) = N.Sh(new[] { "nmcli", "-g", "IP4.DNS", "device", "show", iface }, 3);
            // nmcli -g joins multiple values on one line ("192.0.2.53 | 198.51.100.53").
            if (rc == 0) servers = Regex.Split(output, @"[\s|,]+").Where(s => s != "").ToList();
        }
        if (servers.Count == 0) servers = N.DnsServers(iface);
        foreach (var s in servers)
            if (IPAddress.TryParse(s, out var a) && a.AddressFamily == AddressFamily.InterNetwork && !IPAddress.IsLoopback(a)) return a.ToString();
        return null;
    }

    static Dictionary<string, long> Counters(string iface)
    {
        var values = new Dictionary<string, long>();
        foreach (var name in new[] { "rx_errors", "tx_errors", "rx_crc_errors", "rx_dropped", "tx_dropped" })
            if (long.TryParse(N.ReadF($"/sys/class/net/{iface}/statistics/{name}"), out var v)) values[name] = v;
        if (long.TryParse(N.ReadF($"/sys/class/net/{iface}/carrier_changes"), out var cc)) values["carrier_changes"] = cc;
        return values;
    }

    static bool? ClockSynced()
    {
        var (rc, output) = N.Sh(new[] { "timedatectl", "show", "--property=NTPSynchronized", "--value" }, 3);
        var o = output.Trim();
        return rc == 0 && o is "yes" or "no" ? o == "yes" : null;
    }

    static readonly JsonSerializerOptions Js = new() { WriteIndented = false };

    static void SwitchCheck(AutoTestJob job, string iface, JsonObject profile)
    {
        int secs = profile["discovery_seconds"]!.GetValue<int>();
        var sniffer = new Discovery.Sniffer(iface, secs);
        sniffer.Start();
        WaitChild(job, () => sniffer.IsAlive, () => sniffer.Cancel = true, secs + 3);
        List<Dictionary<string, object?>> entries;
        lock (sniffer.Gate) entries = sniffer.Lldp.Values.Concat(sniffer.Cdp.Values).Select(v => v.S).ToList();
        entries.AddRange((PortScan.LldpdNeighbors(iface) ?? new()).Select(n => n.S));
        string? Get(Dictionary<string, object?> v, string k) => v.TryGetValue(k, out var x) && x != null && x.ToString() != "" ? x.ToString() : null;
        var name = entries.Select(v => Get(v, "name") ?? Get(v, "chassis")).FirstOrDefault(x => x != null);
        var port = entries.Select(v => Get(v, "port_id")).FirstOrDefault(x => x != null);
        var vlan = entries.Select(v => Get(v, "pvid") ?? Get(v, "native_vlan")).FirstOrDefault(x => x != null);
        List<int> tagged;
        lock (sniffer.Gate) tagged = sniffer.Vlans.Keys.Where(v => v != 0).OrderBy(v => v).ToList();
        int untagged = sniffer.Untagged, frames = sniffer.Frames;
        var evidence = JsonSerializer.Serialize(new { neighbours = entries.Select(e => e.ToDictionary(k => k.Key, k => k.Value?.ToString())), tagged_vlans = tagged, error = sniffer.Error }, Js);
        Record(job, "Switch / port", name != null || port != null ? "pass" : "unknown", $"{name ?? "Not advertised"} / {port ?? "Port unknown"}",
            "Observed LLDP/CDP information; absence is inconclusive.", evidence: evidence);
        var expected = N.S(profile, "vlan");
        int? expectedVlan = int.TryParse(expected, out var ev) ? ev : null;
        if (N.S(profile, "vlan_source") == "tagged")
        {
            // Advertisements are informational only; the expectation is judged from the wire.
            Record(job, "Advertised VLAN", vlan != null ? "pass" : "skipped", vlan ?? "Not advertised (not required)",
                "This profile checks the VLAN from tagged traffic, so a missing LLDP/CDP VLAN is expected.");
            var (status, value, detail) = TaggedVlanVerdict(expectedVlan, tagged, untagged, frames);
            Record(job, "Expected VLAN (tagged traffic)", status, value, detail, expected: expectedVlan);
        }
        else
        {
            var status = vlan == null ? "unknown" : expectedVlan != null && vlan != expectedVlan.ToString() ? "fail" : "pass";
            Record(job, "Advertised VLAN", status, vlan ?? "Not advertised", "Advertised native/PVID information, not an active VLAN or trunk qualification.", expected: expectedVlan);
        }
        bool taggedOk = N.S(profile, "vlan_source") == "tagged" && (tagged.Count > 0 || (untagged > 0 && (expectedVlan ?? 1) == 1));
        Record(job, "Tagged VLANs observed", tagged.Count > 0 || taggedOk ? "pass" : "unknown",
            tagged.Count > 0 ? string.Join(", ", tagged) : untagged > 0 ? "None (untagged traffic only)" : "Not observed",
            "Passive 802.1Q tags, including NIC-stripped tags recovered from Linux capture metadata. No tagged traffic during this window does not prove tagging is absent.",
            evidence: JsonSerializer.Serialize(new { tagged_vlans = tagged, captured_frames = frames, capture_error = sniffer.Error }, Js));
        LastCheck(job)["tagged_vlans"] = new JsonArray(tagged.Select(t => (JsonNode?)t).ToArray());
    }

    /// <summary>Judge an expected VLAN from observed 802.1Q tags. VLAN 1 is normally the untagged native VLAN.</summary>
    public static (string, string, string) TaggedVlanVerdict(int? expected, List<int> tagged, int untagged, int frames)
    {
        var seen = tagged.Count > 0 ? string.Join(", ", tagged) : "none";
        if (frames == 0) return ("unknown", "No traffic observed", "Nothing was received during the discovery window.");
        if (expected == null) return ("pass", $"Tagged: {seen}", "No expected VLAN set; observed tags are listed for reference.");
        if (tagged.Contains(expected.Value)) return ("pass", $"VLAN {expected} tagged", $"802.1Q frames for VLAN {expected} observed (all tags: {seen}).");
        if (expected == 1 && untagged > 0) return ("pass", "VLAN 1 (untagged native)", $"Untagged traffic observed on the native VLAN; tagged: {seen}.");
        return ("warning", $"VLAN {expected} not seen", $"Tagged VLANs observed: {seen}. An access port carries its VLAN untagged, and a quiet VLAN may send nothing during the window, so check the switch port profile.");
    }

    static void DhcpCheck(AutoTestJob job, string iface)
    {
        var test = new DhcpTest(iface, dora: false, wait: 5);
        test.Start();
        WaitChild(job, () => !test.Finished, test.Stop, 9);
        List<(double Ms, DhcpPacket P, string Src)> offers;
        lock (test.Replies) offers = test.Replies.Where(r => r.P.Type == "OFFER").ToList();
        var servers = offers.Select(o => o.P.Opts.TryGetValue(54, out var b) && b.Length == 4 ? new IPAddress(b).ToString() : o.Src).Distinct().OrderBy(s => s).ToList();
        var evidence = string.Join("\n", test.Lines.All().Select(l => l.Text));
        foreach (var o in offers) evidence += "\n" + string.Join(", ", DhcpTest.DescribeOptions(o.P.Opts).Select(kv => $"{kv.Item1}: {kv.Item2}"));
        Record(job, "DHCP offers", servers.Count > 1 ? "warning" : servers.Count > 0 ? "pass" : "unknown", servers.Count > 0 ? string.Join(", ", servers) : "No OFFER observed",
            "DISCOVER only, random test MAC; existing lease unchanged. Multiple servers may be intentional.", evidence: evidence);
    }

    static void PingCheck(AutoTestJob job, string iface, string target, int count, string name)
    {
        var (rc, output) = job.Command(new[] { "ping", "-4", "-n", "-I", iface, "-c", count.ToString(), "-W", "1", "-w", (count + 2).ToString(), target }, count + 3);
        var counts = Regex.Match(output, @"(\d+) packets transmitted,\s*(\d+) (?:packets )?received");
        var latency = Regex.Match(output, @"(?:rtt|round-trip).*?=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)");
        if (counts.Success)
        {
            int sent = int.Parse(counts.Groups[1].Value), received = int.Parse(counts.Groups[2].Value);
            double? loss = sent > 0 ? 100.0 * (sent - received) / sent : null;
            var metrics = new JsonObject { ["sent"] = sent, ["received"] = received, ["loss_percent"] = loss };
            if (latency.Success)
            {
                var names = new[] { "minimum_ms", "average_ms", "maximum_ms", "deviation_ms" };
                for (int i = 0; i < 4; i++) metrics[names[i]] = double.Parse(latency.Groups[i + 1].Value, System.Globalization.CultureInfo.InvariantCulture);
            }
            var state = loss == 0 ? "pass" : received > 0 ? "warning" : "unknown";
            Record(job, name, state, loss != null ? $"{received}/{sent} replies · {loss:0.0}% loss" : "No packets", "ICMP silence does not prove an outage.", evidence: output);
            LastCheck(job)["metrics"] = metrics;
        }
        else Record(job, name, "unknown", "Ping unavailable or inconclusive", $"Command exit {rc}", evidence: output);
    }

    static bool InSubnet(IPAddress ip, string cidr)
    {
        var net = Diagnostics.ParseCidr(cidr);
        if (net == null) return false;
        var mask = net.Prefix == 0 ? 0u : uint.MaxValue << (32 - net.Prefix);
        return (Diagnostics.ToU(ip) & mask) == (Diagnostics.ToU(net.Ip) & mask);
    }

    /// <summary>Populate job.Report even on cancellation or an unexpected probe failure.</summary>
    public static void Run(AutoTestJob job, string iface, N.IfaceInfo adapter, JsonObject profile, Dictionary<string, string> metadata, string? wifiPassword = null)
    {
        profile = ValidateProfile(profile);
        var checks = CheckList(profile);
        var ad = new JsonObject { ["name"] = iface, ["kind"] = adapter.Kind, ["bus"] = adapter.Bus, ["driver"] = adapter.Driver, ["product"] = adapter.Product, ["label"] = adapter.Label };
        job.Report = Reports.NewReport(metadata.GetValueOrDefault("site", ""), metadata.GetValueOrDefault("outlet", ""), metadata.GetValueOrDefault("device_name", ""), ad,
            N.S(profile, "name"), metadata.GetValueOrDefault("notes", ""), metadata.GetValueOrDefault("technician", ""));
        job.Report["profile_settings"] = profile.DeepClone();
        var sw = Stopwatch.StartNew();
        var before = new Dictionary<string, long>();
        AutoWifiSession? wifiSession = null;
        bool wifiReady = true;
        job.Phase = "Starting";
        var completed = new HashSet<string>();
        try
        {
            job.Report["clock_synchronised"] = ClockSynced();
            if (checks.Contains("wifi_connect"))
            {
                job.Check();
                job.Phase = "Wi-Fi connection";
                if (!N.Link(iface).Wireless)
                {
                    Record(job, "Wi-Fi connection", "fail", "Select a Wi-Fi adapter for this profile");
                    wifiReady = false;
                }
                else
                {
                    try
                    {
                        ValidateWifiPassword(profile, wifiPassword);
                        wifiSession = new AutoWifiSession(job, iface, profile, wifiPassword);
                        wifiReady = wifiSession.Connect();
                    }
                    catch (FormatException)
                    {
                        Record(job, "Wi-Fi connection", "unknown", "Wi-Fi credentials were not supplied or are invalid", "Enter credentials again; passwords are never saved with profiles or reports.");
                        wifiReady = false;
                    }
                }
                wifiPassword = null;
                completed.Add("wifi_connect");
            }
            before = Counters(iface);
            var info = wifiReady ? N.Link(iface) : new N.LinkInfo(true, Wireless: true);
            var adapterNode = (JsonObject)job.Report["adapter"]!;
            adapterNode["exists"] = info.Exists; adapterNode["operstate"] = info.Oper; adapterNode["carrier"] = info.Carrier; adapterNode["speed"] = info.Speed;
            adapterNode["duplex"] = info.Duplex == "" ? null : info.Duplex; adapterNode["mac"] = info.Mac; adapterNode["mtu"] = info.Mtu; adapterNode["wireless"] = info.Wireless;
            Diagnostics.V4? address = null;
            string? gateway = null, server = null;
            if (wifiReady)
            {
                address = Diagnostics.ParseCidr(N.Ipv4Cidr(iface));
                gateway = N.DefaultGateway(iface);   // Never fall back to another adapter's gateway.
                server = Resolver(iface, profile);
            }
            if (checks.Contains("wifi_connect")) { adapterNode["requested_ssid"] = N.S(profile, "wifi_ssid"); adapterNode["wifi_target_ready"] = wifiReady; }
            adapterNode["ipv4"] = address != null ? $"{address.Ip}/{address.Prefix}" : null;
            adapterNode["gateway"] = gateway; adapterNode["dns_server"] = server;
            var resolved = new Dictionary<string, List<string>>();
            foreach (var check in checks)
            {
                job.Check();
                if (check == "wifi_connect") continue;
                job.Phase = Labels[check];
                job.Emit("── " + job.Phase + " ──", T.HEAD);
                if (wifiSession != null && wifiReady)
                {
                    var target = wifiSession.OnTarget();
                    if (target != true)
                    {
                        Record(job, "Wi-Fi connection", target == false ? "fail" : "unknown", target == false ? "Requested Wi-Fi connection was lost" : "Could not confirm requested Wi-Fi connection",
                            "Remaining probes are skipped to avoid testing another SSID.");
                        wifiReady = false;
                    }
                }
                if (checks.Contains("wifi_connect") && !wifiReady) { Record(job, Labels[check], "skipped", "Requested Wi-Fi did not become ready"); completed.Add(check); continue; }
                if (check is not ("link" or "counters") && !info.Carrier) { Record(job, Labels[check], "skipped", "No link on selected adapter"); completed.Add(check); continue; }
                try
                {
                    RunCheck(job, check, iface, profile, info, address, gateway, server, resolved, before);
                }
                catch (Cancelled) { throw; }
                catch (Exception e) { Record(job, Labels[check], "unknown", "Could not establish result", e.Message); }
                completed.Add(check);
            }
        }
        catch (Cancelled)
        {
            job.Report["status"] = "cancelled";
            foreach (var check in checks) if (!completed.Contains(check)) Record(job, Labels[check], "skipped", "Stopped by technician");
        }
        catch (Exception e) { Record(job, "AutoTest", "unknown", "Test interrupted", e.Message); }
        finally
        {
            wifiPassword = null;
            if (wifiSession != null) { job.Phase = "Restoring previous Wi-Fi connection"; wifiSession.Cleanup(); }
            job.Report["finished_at"] = Reports.UtcNow();
            job.Report["duration_seconds"] = Math.Round(sw.Elapsed.TotalSeconds, 3);
            if (N.S(job.Report, "status") != "cancelled")
                job.Report["status"] = Overall(((JsonArray)job.Report["checks"]!).Select(c => N.S(c, "status")));
            job.Phase = job.Cancel ? "Cancelled" : "Complete";
        }
    }

    static void RunCheck(AutoTestJob job, string check, string iface, JsonObject profile, N.LinkInfo info, Diagnostics.V4? address, string? gateway, string? server,
        Dictionary<string, List<string>> resolved, Dictionary<string, long> before)
    {
        switch (check)
        {
            case "link":
                {
                    int expected = profile["speed"]!.GetValue<int>();
                    var speed = info.Speed;
                    var state = !info.Exists || !info.Carrier ? "fail" : expected > 0 && speed == null ? "unknown" : expected > 0 && speed < expected ? "fail" : info.Duplex == "half" ? "warning" : "pass";
                    Record(job, "Link", state, info.Carrier ? $"{(speed?.ToString() ?? "Unknown")} Mb/s · {(info.Duplex != "" ? info.Duplex : "duplex unknown")}" : "No link", iface,
                        expected: expected > 0 ? $"At least {expected} Mb/s" : "Active link");
                    break;
                }
            case "address":
                {
                    var subnet = N.S(profile, "subnet");
                    var state = address == null ? "fail" : address.Ip.ToString().StartsWith("169.254.") ? "warning" : "pass";
                    if (address != null && subnet != "" && !InSubnet(address.Ip, subnet)) state = "fail";
                    Record(job, "IPv4 address", state, address != null ? $"{address.Ip}/{address.Prefix}" : "No IPv4 address", "Current configuration; AutoTest does not renew or replace the lease.",
                        expected: subnet == "" ? null : subnet);
                    var pg = N.S(profile, "gateway");
                    Record(job, "Default gateway", pg != "" && gateway != pg ? "fail" : gateway != null ? "pass" : "unknown", gateway ?? "Not configured", iface, expected: pg == "" ? null : pg);
                    Record(job, "DNS resolver", server != null ? "pass" : "unknown", server ?? "Not configured",
                        N.S(profile, "dns_server") != "" ? "Profile override" : "Selected link configuration, then system resolver fallback");
                    break;
                }
            case "switch":
                if (info.Wireless) Record(job, Labels[check], "skipped", "Ethernet discovery is not applicable to Wi-Fi");
                else SwitchCheck(job, iface, profile);
                break;
            case "dhcp":
                DhcpCheck(job, iface);
                break;
            case "gateway":
            case "stability":
                if (address == null || gateway == null) Record(job, Labels[check], "unknown", "IPv4 address and selected-link gateway required");
                else PingCheck(job, iface, gateway, check == "gateway" ? 2 : profile["ping_count"]!.GetValue<int>(), Labels[check]);
                break;
            case "dns":
            case "tcp":
            case "https":
                {
                    if (address == null || server == null) { Record(job, Labels[check], "unknown", "IPv4 address and DNS resolver required"); break; }
                    var hosts = new List<string> { N.S(profile, "hostname") };
                    if (check == "dns" && N.S(profile, "internal_hostname") != "") hosts.Add(N.S(profile, "internal_hostname"));
                    foreach (var host in hosts)
                    {
                        job.Check();
                        if (!resolved.ContainsKey(host))
                        {
                            var (ips, ms) = DnsQuery(job, iface, address.Ip, server, host);
                            resolved[host] = ips;
                            Record(job, "DNS · " + host, "pass", string.Join(", ", ips), $"{ms:0.0} ms · resolver {server} · bound to {iface}");
                        }
                        int port = profile["tcp_port"]!.GetValue<int>();
                        if (check == "tcp")
                        {
                            try
                            {
                                using var sock = Diagnostics.TcpBound(iface, address.Ip, 2000);
                                Diagnostics.ConnectWithTimeout(sock, IPAddress.Parse(resolved[host][0]), port, 2000);
                                Record(job, "TCP service", "pass", $"{host}:{port} connected", $"{resolved[host][0]} · bound to {iface}");
                            }
                            catch (Exception e) when (e is SocketException or IOException or ObjectDisposedException)
                            {
                                Record(job, "TCP service", "fail", $"{host}:{port} unavailable", e.Message);
                            }
                        }
                        else if (check == "https")
                        {
                            var (rc, output) = job.Command(new[] { "curl", "-4", "--interface", iface, "--noproxy", "*", "--proto", "=https", "--connect-timeout", "3", "--max-time", "6",
                                "--silent", "--show-error", "--output", "/dev/null", "--write-out", "%{http_code}", "--resolve", $"{host}:443:{resolved[host][0]}", "--", $"https://{host}/" }, 7);
                            var code = output.Trim();
                            bool good = rc == 0 && Regex.IsMatch(code, "^[1-5]\\d{2}$");
                            bool synced = job.Report["clock_synchronised"] is JsonValue cv && cv.TryGetValue<bool>(out var cb) && cb;
                            var state = good ? "pass" : rc is 51 or 60 && !synced ? "unknown" : "fail";
                            Record(job, "HTTPS / TLS", state, good ? "HTTP " + code : "Request failed",
                                good ? "Certificate verified; HTTP errors still establish HTTPS connectivity." : "See evidence. Check time synchronisation before diagnosing certificate failures.", evidence: output);
                        }
                    }
                    break;
                }
            case "wifi":
                {
                    if (!info.Wireless) { Record(job, Labels[check], "skipped", "Selected adapter is not Wi-Fi"); break; }
                    var (rc, output) = job.Command(new[] { "iw", "dev", iface, "link" }, 4);
                    bool ok = output.Contains("Connected to");
                    Record(job, Labels[check], rc == 0 && ok ? "pass" : "unknown", ok ? "Associated" : "Not associated / unavailable", evidence: output);
                    break;
                }
            case "counters":
                {
                    var after = Counters(iface);
                    var delta = before.Keys.Intersect(after.Keys).Where(k => after[k] >= before[k]).ToDictionary(k => k, k => after[k] - before[k]);
                    bool grew = delta.Values.Any(v => v != 0);
                    Record(job, "Interface health", grew ? "warning" : delta.Count > 0 ? "pass" : "unknown", grew ? "Counters increased" : delta.Count > 0 ? "No increase" : "Counters unavailable",
                        "Selected NIC only; driver counters do not certify cabling.", evidence: JsonSerializer.Serialize(new { before, after, delta }, Js));
                    break;
                }
        }
    }
}
