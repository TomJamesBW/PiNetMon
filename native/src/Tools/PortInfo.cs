using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

public sealed class LldpdNeighbor
{
    public string Via = "?";
    public List<(string, string)> Kv = new();
    public Dictionary<string, object?> S = new();
    public string Sig => Via + string.Join("\u0001", Kv.Select(k => k.Item1 + "=" + k.Item2));
}

/// <summary>Gathers everything knowable about the port the Pi is plugged into (portinfo.py).</summary>
public sealed class PortScan
{
    public readonly string Iface;
    public readonly int Duration;
    public readonly Dictionary<string, List<(string, string)>> Sections = new();
    public List<LldpdNeighbor>? Lldpd;
    volatile int v;
    public readonly bool Wireless;
    public WifiLink Wifi = new();
    public readonly Discovery.Sniffer Sniffer;
    public volatile bool Cancel;

    public PortScan(string iface, int duration = 65)
    {
        Iface = iface; Duration = duration;
        Wireless = N.IsWireless(iface);
        // Switches don't send LLDP/CDP/STP over Wi-Fi; a short capture still shows VLANs/broadcasts.
        Sniffer = new Discovery.Sniffer(iface, Wireless ? Math.Min(duration, 15) : duration);
    }

    public int Version => v + Sniffer.Version;
    public bool Running => Sniffer.IsAlive;

    public void Start()
    {
        Sniffer.Start();
        new Thread(Local) { IsBackground = true }.Start();
        new Thread(() => Put("Internet", PublicInfo())) { IsBackground = true }.Start();
        new Thread(LldpdLoop) { IsBackground = true }.Start();
    }

    public void Stop() { Cancel = true; Sniffer.Cancel = true; }

    void Put(string name, List<(string, string)> kv) { lock (Sections) Sections[name] = kv; v++; }

    public static List<(string, string)> EthtoolInfo(string iface)
    {
        var (rc, o) = N.Sh(new[] { "ethtool", iface }, 5);
        if (rc == 127) return new() { ("ethtool", "not installed") };
        var kv = new List<(string, string)>();
        int cur = -1;
        foreach (var line in o.Split('\n').Skip(1))
        {
            if (line.Trim() == "") continue;
            var body = line.TrimStart('\t');
            if (body.StartsWith(" ") && cur >= 0) { kv[cur] = (kv[cur].Item1, kv[cur].Item2 + " " + body.Trim()); continue; }
            if (body.Contains(':'))
            {
                var p = body.Split(':', 2);
                kv.Add((p[0].Trim(), p[1].Trim()));
                cur = kv.Count - 1;
            }
        }
        var keep = new HashSet<string> { "Speed", "Duplex", "Auto-negotiation", "Port", "Link detected", "MDI-X", "Supported link modes", "Advertised link modes",
            "Link partner advertised link modes", "Link partner advertised auto-negotiation", "Supports Wake-on", "Wake-on", "Supported pause frame use", "Link partner advertised pause frame use" };
        return kv.Where(k => keep.Contains(k.Item1)).ToList();
    }

    public static List<(string, string)> DriverInfo(string iface)
    {
        var (_, o) = N.Sh(new[] { "ethtool", "-i", iface }, 5);
        var kv = new List<(string, string)>();
        foreach (var line in o.Split('\n'))
            if (line.Contains(':'))
            {
                var p = line.Split(':', 2);
                var k = p[0].Trim();
                if (k is "driver" or "version" or "firmware-version" or "bus-info" && p[1].Trim() != "")
                    kv.Add((char.ToUpperInvariant(k[0]) + k[1..], p[1].Trim()));
            }
        return kv;
    }

    public static string Hb(string val)
    {
        if (!double.TryParse(val, out var n)) return val;
        foreach (var u in new[] { "B", "KB", "MB", "GB", "TB" })
        {
            if (n < 1024) return u == "B" ? $"{n:0} {u}" : $"{n:0.0} {u}";
            n /= 1024;
        }
        return $"{n:0.0} PB";
    }

    public static List<(string, string)> Counters(string iface)
    {
        var b = $"/sys/class/net/{iface}";
        string G(string n) => N.ReadF($"{b}/statistics/{n}", "?");
        return new()
        {
            ("RX / TX bytes", $"{Hb(G("rx_bytes"))} / {Hb(G("tx_bytes"))}"), ("RX / TX errors", $"{G("rx_errors")} / {G("tx_errors")}"),
            ("CRC / frame err", $"{G("rx_crc_errors")} / {G("rx_frame_errors")}"), ("Drops / collisions", $"{G("rx_dropped")} / {G("collisions")}"),
            ("Link flaps", N.ReadF($"{b}/carrier_changes", "?")),
        };
    }

    /// <summary>(label, value) list from NetworkManager, dhcpcd or dhclient.</summary>
    public static List<(string, string)> DhcpInfo(string iface)
    {
        var labels = new Dictionary<string, string>
        {
            ["dhcp_server_identifier"] = "DHCP server", ["dhcp_lease_time"] = "Lease time", ["expiry"] = "Lease expiry", ["domain_name"] = "Domain",
            ["domain_search"] = "Search", ["domain_name_servers"] = "DNS (DHCP)", ["ntp_servers"] = "NTP servers", ["routers"] = "Router",
            ["subnet_mask"] = "Subnet mask", ["ip_address"] = "Address", ["broadcast_address"] = "Broadcast", ["interface_mtu"] = "MTU (DHCP)",
            ["host_name"] = "Hostname", ["tftp_server_name"] = "TFTP (66)", ["bootfile_name"] = "Bootfile (67)", ["vendor_encapsulated_options"] = "Vendor opts (43)",
            ["wpad"] = "WPAD (252)", ["dhcp_renewal_time"] = "Renew (T1)", ["dhcp_rebinding_time"] = "Rebind (T2)",
        };
        var opts = new Dictionary<string, string>();
        if (N.Have("nmcli"))
        {
            var (_, o) = N.Sh(new[] { "nmcli", "-t", "-f", "DHCP4", "device", "show", iface }, 5);
            foreach (var line in o.Split('\n'))
                if (line.Contains(':') && line.Contains('='))
                {
                    var kv = line.Split(':', 2)[1].Split('=', 2);
                    if (kv.Length == 2) opts[kv[0].Trim()] = kv[1].Trim();
                }
        }
        if (opts.Count == 0 && N.Have("dhcpcd"))
        {
            var (_, o) = N.Sh(new[] { "dhcpcd", "-U", iface }, 5);
            foreach (var line in o.Split('\n'))
                if (line.Contains('=')) { var kv = line.Split('=', 2); opts[kv[0].Trim()] = kv[1].Trim().Trim('\''); }
        }
        if (opts.Count == 0)
        {
            var files = new List<string>();
            try { files.AddRange(Directory.GetFiles("/var/lib/dhcp", $"dhclient*{iface}*.lease*")); } catch { }
            if (File.Exists("/var/lib/dhcp/dhclient.leases")) files.Add("/var/lib/dhcp/dhclient.leases");
            files.Sort(StringComparer.Ordinal);
            foreach (var f in files.TakeLast(1))
            {
                var txt = N.ReadF(f);
                var block = txt.Split("lease {").Last();
                foreach (Match m in Regex.Matches(block, @"option ([\w-]+) (.+?);")) opts[m.Groups[1].Value.Replace('-', '_')] = m.Groups[2].Value.Trim('"');
                var em = Regex.Match(block, @"expire \d+ (.+?);");
                if (em.Success) opts["expiry"] = em.Groups[1].Value;
            }
        }
        if (opts.Count == 0) return new();
        if (opts.TryGetValue("dhcp_lease_time", out var lt) && int.TryParse(lt, out var s)) opts["dhcp_lease_time"] = $"{s}s ({s / 3600.0:0.0} h)";
        if (opts.TryGetValue("expiry", out var ex) && long.TryParse(ex, out var exs)) opts["expiry"] = DateTimeOffset.FromUnixTimeSeconds(exs).ToLocalTime().ToString("yyyy-MM-dd HH:mm");
        var first = new[] { "dhcp_server_identifier", "ip_address", "subnet_mask", "routers", "domain_name_servers", "domain_name", "domain_search", "dhcp_lease_time", "expiry", "ntp_servers" };
        var skip = labels.Keys.Select(k => "requested_" + k).ToHashSet();
        skip.Add("next_server"); skip.Add("network_number");
        var order = first.Where(opts.ContainsKey).Concat(opts.Keys.Where(k => !first.Contains(k)).OrderBy(k => k, StringComparer.Ordinal));
        return order.Where(k => !k.StartsWith("requested_") && !skip.Contains(k)).Select(k => (labels.GetValueOrDefault(k, k), opts[k])).ToList();
    }

    public static List<LldpdNeighbor>? LldpdNeighbors(string iface)
    {
        if (!N.Have("lldpcli")) return null;
        var (rc, o) = N.Sh(new[] { "lldpcli", "-f", "keyvalue", "show", "neighbors", "details", "ports", iface }, 5);
        if (rc != 0) return null;
        var pre = $"lldp.{iface}.";
        var nbrs = new List<LldpdNeighbor>();
        foreach (var line in o.Split('\n'))
        {
            if (!line.StartsWith(pre) || !line.Contains('=')) continue;
            var p = line[pre.Length..].Split('=', 2);
            var (k, val) = (p[0], p[1]);
            if (k == "via" || nbrs.Count == 0) nbrs.Add(new LldpdNeighbor { Via = k == "via" ? val : "?" });
            var n = nbrs[^1];
            if (k == "via") continue;
            n.Kv.Add((k, val));
            var s = n.S;
            if (k == "chassis.name") s["name"] = val;
            else if (k is "port.ifname" or "port.local" or "port.mac" && !s.ContainsKey("port_id")) s["port_id"] = val;
            else if (k == "port.descr") s["port_descr"] = val;
            else if (k == "chassis.mgmt-ip" && !s.ContainsKey("mgmt")) s["mgmt"] = val;
            else if (k is "vlan.vlan-id" or "vlan.vid" && int.TryParse(val, out var vid)) s.TryAdd("pvid", vid);
            else if (k.StartsWith("port.auto-negotiation.current")) s["mau"] = val;
        }
        return nbrs;
    }

    public static List<(string, string)> PublicInfo()
    {
        try
        {
            using var c = new HttpClient { Timeout = TimeSpan.FromSeconds(6) };
            c.DefaultRequestHeaders.UserAgent.ParseAdd($"netmon/{UI.App.Version}");
            var text = c.GetStringAsync("https://speed.cloudflare.com/cdn-cgi/trace").GetAwaiter().GetResult();
            var d = text.Split('\n').Where(l => l.Contains('=')).Select(l => l.Split('=', 2)).ToDictionary(p => p[0], p => p[1].Trim());
            return new() { ("Internet", "reachable"), ("Public IP", d.GetValueOrDefault("ip", "?")), ("Edge / country", $"Cloudflare {d.GetValueOrDefault("colo", "?")} / {d.GetValueOrDefault("loc", "?")}") };
        }
        catch (Exception e) { return new() { ("Internet", $"unreachable ({(e.InnerException ?? e).GetType().Name})") }; }
    }

    void Local()
    {
        var i = Iface;
        var li = N.Link(i);
        if (!li.Exists) { Put("Link", new() { ("Interface", $"{i} not found") }); return; }
        var vend = N.OuiVendor(li.Mac);
        var link = new List<(string, string)>
        {
            ("Interface", i), ("State", $"{li.Oper} (carrier {(li.Carrier ? "yes" : "no")})"), ("MAC", li.Mac + (vend != "" ? $" ({vend})" : "")), ("MTU", li.Mtu),
        };
        var det = N.IfaceDetails(i);
        link.Insert(1, ("Type", det.Label + (det.Product != "" ? $" — {det.Product}" : "")));
        if (li.Wireless)
        {
            var lk = WifiTool.Link(i);
            Wifi = lk;
            if (lk.Connected)
            {
                var bv = N.OuiVendor(lk.Bssid);
                link.Add(("SSID", lk.Ssid));
                link.Add(("BSSID", lk.Bssid + (bv != "" ? $" ({bv})" : "")));
                link.Add(("Frequency", $"{lk.Freq:0} MHz, ch {lk.Channel} ({lk.Band})"));
                link.Add(("Signal", $"{lk.Signal} dBm"));
                link.AddRange(WifiTool.StationInfo(i));
            }
            else link.Add(("Wi-Fi", "not associated"));
        }
        else link.AddRange(EthtoolInfo(i));
        link.AddRange(DriverInfo(i));
        Put("Link", link);
        Put("Counters", Counters(i));
        var ipkv = new List<(string, string)>();
        foreach (var a in N.IpAddrs(i))
        {
            var fam = N.S(a, "family") == "inet" ? "IPv4" : "IPv6";
            var extra = new List<string>();
            if (a["dynamic"]?.GetValue<bool>() == true) extra.Add("dynamic");
            var scope = N.S(a, "scope");
            if (scope != "" && scope != "global") extra.Add(scope);
            ipkv.Add((fam, $"{N.S(a, "local")}/{N.S(a, "prefixlen")}" + (extra.Count > 0 ? $" ({string.Join(", ", extra)})" : "")));
        }
        if (ipkv.Count == 0) ipkv.Add(("IPv4", "none (no DHCP lease?)"));
        var gw = N.GatewayFor(i);
        if (gw != null)
        {
            ipkv.Add(("Gateway", gw));
            N.Sh(new[] { "ping", "-n", "-c", "1", "-W", "1", gw }, 3);
            var (_, o) = N.Sh(new[] { "ip", "-j", "neigh", "show", gw, "dev", i }, 3);
            string? lladdr = null;
            if (N.Json(o) is JsonArray arr && arr.Count > 0) lladdr = N.S(arr[0], "lladdr");
            if (!string.IsNullOrEmpty(lladdr)) { var gv = N.OuiVendor(lladdr); ipkv.Add(("Gateway MAC", lladdr + (gv != "" ? $" ({gv})" : ""))); }
        }
        else ipkv.Add(("Gateway", "none"));
        var dns = string.Join(", ", N.DnsServers(i));
        ipkv.Add(("DNS servers", dns != "" ? dns : "none"));
        var sd = N.SearchDomains();
        if (sd.Count > 0) ipkv.Add(("Search domain", string.Join(' ', sd)));
        Put("IP", ipkv);
        var dh = DhcpInfo(i);
        Put("DHCP", dh.Count > 0 ? dh : new() { ("DHCP", "no lease info (static IP or unknown client)") });
    }

    void LldpdLoop()
    {
        string? lastSig = null;
        while (!Cancel)
        {
            var n = LldpdNeighbors(Iface);
            var sig = n == null ? null : string.Join("\n", n.Select(x => x.Sig));
            if (n != null && sig != lastSig) { Lldpd = n; lastSig = sig; v++; }
            bool haveLink; lock (Sections) haveLink = Sections.ContainsKey("Link");
            if (!Running && haveLink) break;
            for (int k = 0; k < 10; k++) { if (Cancel) return; Thread.Sleep(500); }
        }
    }

    // ------------------------------------------------------------------ views
    public sealed record Summary(string? Name, string? Port, string? PortDescr, string? Mgmt, string? Mau, string? Poe, int? Vlan, string? VlanSrc, string? VlanName, int? VoiceVlan, List<int> Tagged);

    public Summary Summarize()
    {
        var sn = Sniffer;
        List<Dictionary<string, object?>> lldp, cdp;
        List<Parsed> stp;
        List<int> tagged;
        lock (sn.Gate)
        {
            lldp = sn.Lldp.Values.Select(v => v.S).ToList();
            cdp = sn.Cdp.Values.Select(v => v.S).ToList();
            stp = sn.Stp.Values.ToList();
            tagged = sn.Vlans.Keys.Where(k => k != 0).OrderBy(k => k).ToList();
        }
        var lldpd = (Lldpd ?? new()).Select(n => n.S).ToList();
        var all = lldp.Concat(cdp).Concat(lldpd).ToList();
        object? First(string key) { foreach (var s in all) if (s.TryGetValue(key, out var x) && x != null && x.ToString() != "") return x; return null; }
        int? vlan = null; string? vsrc = null;
        foreach (var (s, src) in lldp.Select(x => (x, "LLDP")).Concat(cdp.Select(x => (x, "CDP"))).Concat(lldpd.Select(x => (x, "lldpd"))))
        {
            var vv = s.GetValueOrDefault("pvid") as int? ?? s.GetValueOrDefault("native_vlan") as int?;
            if (vv is int x && x != 0) { vlan = x; vsrc = src; break; }
        }
        var names = new Dictionary<int, string>();
        foreach (var s in lldp) if (s.GetValueOrDefault("vlan_names") is Dictionary<int, string> m) foreach (var kv in m) names[kv.Key] = kv.Value;
        if (vlan == null)
            foreach (var st in stp)
                if (st.S.GetValueOrDefault("vlan") is int x && x != 0) { vlan = x; vsrc = "STP"; break; }
        return new Summary((First("name") ?? First("chassis"))?.ToString(), First("port_id")?.ToString(), First("port_descr")?.ToString(), First("mgmt")?.ToString(),
            First("mau")?.ToString(), First("poe")?.ToString(), vlan, vsrc, vlan is int vl ? names.GetValueOrDefault(vl) : null, First("voice_vlan") as int?, tagged);
    }

    public List<(string, Rgb?)> Lines()
    {
        var L = new List<(string, Rgb?)>();
        void Head(string t) { L.Add(("", null)); L.Add(($"── {t} ──", T.HEAD)); }
        void Kvs(IEnumerable<(string, string)> kv, Rgb? color = null)
        {
            foreach (var (k, val) in kv)
            {
                var parts = (val ?? "").Split('\n');
                for (int j = 0; j < parts.Length; j++) L.Add(($"{(j == 0 ? k : ""),-16} {parts[j]}", color));
            }
        }
        var sn = Sniffer;
        lock (sn.Gate)
        {
            if (sn.Error != null) L.Add(($"Capture: {sn.Error}", T.WARN));
            if (sn.Eapol != null)
            {
                Head("802.1X");
                L.Add(("Port is asking for 802.1X authentication", T.WARN));
                Kvs(new[] { ("From", sn.Eapol.Str("src") ?? "?") }.Concat(sn.Eapol.Kv));
            }
            foreach (var x in sn.Lldp.Values) { Head($"Switch via LLDP ({x.Seen})"); Kvs(x.Kv); }
            foreach (var x in sn.Cdp.Values) { Head($"Switch via CDP ({x.Seen})"); Kvs(x.Kv); }
            if (Lldpd != null)
            {
                var have = new HashSet<string>();
                if (sn.Lldp.Count > 0) have.Add("LLDP");
                if (sn.Cdp.Count > 0) { have.Add("CDPv2"); have.Add("CDPv1"); }
                foreach (var n in Lldpd) { if (have.Contains(n.Via)) continue; Head($"lldpd neighbour via {n.Via}"); Kvs(n.Kv); }
            }
            if (sn.Vlans.Count > 0 || sn.Frames > 0)
            {
                Head("VLANs observed on wire");
                var tagged = sn.Vlans.OrderBy(k => k.Key).ToList();
                if (tagged.Count > 0)
                {
                    Kvs(new[] { ("Tagged VLANs", string.Join(", ", tagged.Select(t => t.Key))) });
                    L.Add(("Tagged frames mean this port is a trunk (or has a tagged voice VLAN).", T.DIM));
                }
                else Kvs(new[] { ("Tagged VLANs", "none seen (access port)") });
                Kvs(new[] { ("Frames seen", $"{sn.Frames} ({sn.Untagged} untagged)"), ("Unique MACs", sn.Macs.Count.ToString()) });
            }
            foreach (var x in sn.Stp.OrderBy(k => k.Key, StringComparer.Ordinal)) { Head($"Spanning tree ({x.Value.Seen})"); Kvs(x.Value.Kv); }
            if (sn.Dtp != null) { Head("DTP (Cisco trunk negotiation)"); Kvs(sn.Dtp.Kv); L.Add(("Port negotiates trunking - consider 'switchport nonegotiate'.", T.WARN)); }
            if (sn.Vtp != null) { Head("VTP"); Kvs(sn.Vtp.Kv); }
            if (sn.Lacp != null) { Head("LACP"); L.Add(("Switch port is configured for link aggregation.", T.WARN)); Kvs(sn.Lacp.Kv); }
        }
        lock (Sections)
            foreach (var name in new[] { "Link", "Counters", "IP", "DHCP", "Internet" })
                if (Sections.TryGetValue(name, out var kv)) { Head(name); Kvs(kv); }
        while (L.Count > 0 && L[0].Item1 == "") L.RemoveAt(0);
        return L;
    }
}

/// <summary>Pulsed unicast traffic to make the connected switch's activity LED identifiable.</summary>
public static class Blink
{
    public static void Run(N.ThreadJob job, string iface, int seconds = 10)
    {
        var li = N.Link(iface);
        if (!li.Exists || N.IsWireless(iface)) { job.Emit("Blink needs a wired Ethernet interface.", T.WARN); return; }
        if (!li.Carrier) { job.Emit($"{iface}: no link; the switch activity LED cannot be pulsed.", T.WARN); return; }
        // Never use a gateway on a different interface or broadcast across the LAN.
        var target = N.DefaultGateway(iface);
        if (N.Ipv4Cidr(iface) == "" || target == null) { job.Emit($"{iface} needs an IPv4 address and its own gateway for traffic blinking.", T.WARN); return; }
        job.Emit($"Pulsing traffic on {iface} to {target} for {seconds}s.", T.HEAD);
        job.Emit("Look for a half-second activity pulse each second. Other traffic and switch LED settings can hide the pattern.", T.DIM);
        job.Emit("This pulses traffic; it does not command the switch's locate LED or blink the Pi adapter's identify LED.", T.DIM);
        using var s = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
        // Fail closed if binding isn't supported: the traffic must use the requested port.
        s.SetRawSocketOption(1, 25, System.Text.Encoding.ASCII.GetBytes(iface + "\0"));
        var payload = new byte[1024];
        System.Text.Encoding.ASCII.GetBytes("NetMon port blink\0").CopyTo(payload, 0);
        var dest = new IPEndPoint(IPAddress.Parse(target), 9);
        var clock = Stopwatch.StartNew();
        int packets = 0;
        while (!job.Cancel && clock.Elapsed.TotalSeconds < seconds)
        {
            double cycle = clock.Elapsed.TotalSeconds;
            while (!job.Cancel && clock.Elapsed.TotalSeconds < Math.Min(cycle + 0.5, seconds))
            {
                try { s.SendTo(payload, dest); } catch { }
                packets++;
                Thread.Sleep(10);
            }
            while (!job.Cancel && clock.Elapsed.TotalSeconds < Math.Min(cycle + 1, seconds)) Thread.Sleep(20);
        }
        job.Emit($"{(job.Cancel ? "Stopped" : "Finished")}: {packets} packets sent. LED behaviour is switch-dependent.", T.DIM);
    }
}
