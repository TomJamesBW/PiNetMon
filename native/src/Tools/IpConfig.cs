using System.Net;
using System.Net.Sockets;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

public sealed record IpPlan(string Addr, int Prefix, string Cidr, string Mask, string Gw, List<string> Dns);

public sealed class IpState
{
    public string Method = "unknown", Source = "", Cidr = "", Gw = "", Backend = "ip";
    public bool? Persistent;
    public List<string> Dns = new();
}

/// <summary>
/// Static IP / DHCP configuration for an Ethernet interface (ipconfig.py). Backends: NetworkManager
/// (separate "netmon-&lt;iface&gt;" profile), dhcpcd (marked block in dhcpcd.conf) or plain `ip` (runtime only).
/// </summary>
public static class IpConfig
{
    public const string DhcpcdConf = "/etc/dhcpcd.conf";

    /// <summary>'255.255.255.0' | '/24' | '24' -> 24.</summary>
    public static int ParseMask(string? m)
    {
        m = (m ?? "").Trim().TrimStart('/');
        if (m == "") throw new FormatException("subnet mask is required");
        if (m.All(char.IsDigit))
        {
            int p = int.Parse(m);
            if (p is < 1 or > 32) throw new FormatException("prefix must be 1–32");
            return p;
        }
        if (IPAddress.TryParse(m, out var ip) && ip.AddressFamily == AddressFamily.InterNetwork && m.Count(c => c == '.') == 3)
        {
            uint u = Diagnostics.ToU(ip);
            int prefix = 0;
            while (prefix < 32 && (u & (0x80000000u >> prefix)) != 0) prefix++;
            if (prefix == 32 || (u << prefix) == 0) return prefix;
            // Python's ipaddress also accepts host masks (0.0.0.255) as their inverse.
            uint inv = ~u; int hp = 0;
            while (hp < 32 && (inv & (0x80000000u >> hp)) != 0) hp++;
            if (hp == 32 || (inv << hp) == 0) return hp;
        }
        throw new FormatException($"invalid subnet mask '{m}'");
    }

    static IPAddress V4(string s, string err)
    {
        s = s.Trim();
        if (!IPAddress.TryParse(s, out var a) || a.AddressFamily != AddressFamily.InterNetwork || s.Count(c => c == '.') != 3) throw new FormatException(err);
        return a;
    }

    public static IpPlan Validate(string ip, string mask, string gw = "", string dns = "")
    {
        if ((ip ?? "").Contains('/')) throw new FormatException("enter the mask in the Subnet field");
        var addr = V4(ip ?? "", $"invalid IP address '{ip}'");
        int prefix = ParseMask(mask);
        uint m = prefix == 0 ? 0 : uint.MaxValue << (32 - prefix);
        uint a = Diagnostics.ToU(addr), net = a & m, bcast = net | ~m;
        var netStr = $"{Diagnostics.FromU(net)}/{prefix}";
        if ((a >> 28) == 0xE || (a >> 24) == 127 || a == 0) throw new FormatException($"{addr} can't be used as a host address");
        if (prefix < 31 && (a == net || a == bcast)) throw new FormatException($"{addr} is the {(a == net ? "network" : "broadcast")} address of {netStr}");
        string g = "";
        if (!string.IsNullOrWhiteSpace(gw))
        {
            var ga = V4(gw, $"invalid gateway '{gw}'");
            if ((Diagnostics.ToU(ga) & m) != net) throw new FormatException($"gateway {ga} is not inside {netStr}");
            if (ga.Equals(addr)) throw new FormatException("gateway can't be the same as the IP address");
            g = ga.ToString();
        }
        var servers = new List<string>();
        foreach (var d in Regex.Split(dns ?? "", @"[,\s]+"))
        {
            if (d == "") continue;
            if (!IPAddress.TryParse(d, out var da)) throw new FormatException($"invalid DNS server '{d}'");
            servers.Add(da.ToString());
        }
        return new IpPlan(addr.ToString(), prefix, $"{addr}/{prefix}", Diagnostics.FromU(m).ToString(), g, servers);
    }

    public static string Backend()
    {
        if (N.Have("nmcli"))
        {
            var (rc, o) = N.Sh(new[] { "nmcli", "-t", "-f", "RUNNING", "general" }, 5);
            if (rc == 0 && o.Trim() == "running") return "nm";
        }
        if (N.Have("dhcpcd") && N.Sh(new[] { "systemctl", "is-active", "dhcpcd" }, 5).Out.Trim() == "active") return "dhcpcd";
        return "ip";
    }

    public static string ProfileName(string iface) => $"netmon-{iface}";

    public static IpState Current(string iface, string? be = null)
    {
        be ??= Backend();
        var st = new IpState { Cidr = N.Ipv4Cidr(iface), Gw = N.DefaultGateway(iface) ?? "", Dns = N.DnsServers(iface), Backend = be };
        if (be == "nm")
        {
            var con = N.Sh(new[] { "nmcli", "-g", "GENERAL.CONNECTION", "device", "show", iface }, 5).Out.Trim();
            if (con != "" && con != "--")
            {
                st.Source = con;
                var parts = N.Sh(new[] { "nmcli", "-g", "ipv4.method,connection.autoconnect", "connection", "show", con }, 5).Out.Trim().Split('\n');
                var meth = parts.Length > 0 ? parts[0].Trim() : "";
                st.Method = meth switch { "auto" => "dhcp", "manual" => "static", "" => "unknown", _ => meth };
                if (parts.Length > 1) st.Persistent = parts[1].Trim() == "yes";
            }
            else st.Source = "not connected";
        }
        else if (be == "dhcpcd")
        {
            var block = DhcpcdBlock(N.ReadF(DhcpcdConf), iface);
            st.Method = block != "" ? "static" : "dhcp";
            st.Source = block != "" ? DhcpcdConf : "dhcpcd";
            st.Persistent = block != "" ? true : null;
        }
        return st;
    }

    public static List<string[]> NmStaticCmds(string iface, IpPlan c, bool persistent = true)
    {
        var name = ProfileName(iface);
        var add = new List<string> { "nmcli", "connection", "add", "type", "ethernet", "ifname", iface, "con-name", name, "ipv4.method", "manual", "ipv4.addresses", c.Cidr,
            "connection.autoconnect", persistent ? "yes" : "no", "connection.autoconnect-priority", "100" };
        if (c.Gw != "") add.AddRange(new[] { "ipv4.gateway", c.Gw });
        if (c.Dns.Count > 0) add.AddRange(new[] { "ipv4.dns", string.Join(" ", c.Dns), "ipv4.ignore-auto-dns", "yes" });
        return new() { new[] { "nmcli", "connection", "delete", "id", name }, add.ToArray(), new[] { "nmcli", "--wait", "20", "connection", "up", "id", name, "ifname", iface } };
    }

    public static List<string[]> NmDhcpCmds(string iface) =>
        new() { new[] { "nmcli", "connection", "delete", "id", ProfileName(iface) }, new[] { "nmcli", "--wait", "30", "device", "connect", iface } };

    static (string, string) Markers(string iface) => ($"# netmon-begin {iface}", $"# netmon-end {iface}");

    static string DhcpcdBlock(string text, string iface)
    {
        var (b, e) = Markers(iface);
        var m = Regex.Match(text, Regex.Escape(b) + @"\n(.*?)" + Regex.Escape(e), RegexOptions.Singleline);
        return m.Success ? m.Groups[1].Value : "";
    }

    /// <summary>dhcpcd.conf text with this interface's netmon block replaced (c=null removes it).</summary>
    public static string DhcpcdConfSet(string text, string iface, IpPlan? c = null)
    {
        var (b, e) = Markers(iface);
        text = Regex.Replace(text, @"\n?" + Regex.Escape(b) + @"\n.*?" + Regex.Escape(e) + @"\n?", "\n", RegexOptions.Singleline).TrimEnd('\n') + "\n";
        if (c != null)
        {
            var lines = new List<string> { b, $"interface {iface}", $"static ip_address={c.Cidr}" };
            if (c.Gw != "") lines.Add($"static routers={c.Gw}");
            if (c.Dns.Count > 0) lines.Add($"static domain_name_servers={string.Join(" ", c.Dns)}");
            lines.Add(e);
            text += "\n" + string.Join("\n", lines) + "\n";
        }
        return text;
    }

    public static List<string[]> IpStaticCmds(string iface, IpPlan c)
    {
        var cmds = new List<string[]> { new[] { "ip", "addr", "flush", "dev", iface, "scope", "global" }, new[] { "ip", "addr", "add", c.Cidr, "dev", iface }, new[] { "ip", "link", "set", iface, "up" } };
        if (c.Gw != "") cmds.Add(new[] { "ip", "route", "replace", "default", "via", c.Gw, "dev", iface });
        return cmds;
    }

    static void WriteResolv(List<string> servers, N.ThreadJob job)
    {
        const string path = "/etc/resolv.conf";
        if (new FileInfo(path).LinkTarget != null) { job.Emit("DNS not changed: /etc/resolv.conf is managed by a resolver service", T.WARN); return; }
        try
        {
            if (!File.Exists(path + ".netmon-bak") && File.Exists(path)) File.Copy(path, path + ".netmon-bak");
            File.WriteAllText(path, "# written by NetMon\n" + string.Concat(servers.Select(s => $"nameserver {s}\n")));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { job.Emit($"Could not write DNS: {e.Message}", T.BAD); }
    }

    static bool Run(N.ThreadJob job, List<string[]> cmds, bool ignoreFirst = false)
    {
        for (int i = 0; i < cmds.Count; i++)
        {
            if (job.Cancel) return false;
            var (rc, o) = N.Sh(cmds[i], 40);
            if (rc != 0 && !(ignoreFirst && i == 0))
            {
                var msg = o.Trim() != "" ? o.Trim().Split('\n')[^1] : $"exit {rc}";
                job.Emit($"✗ {string.Join(' ', cmds[i].Take(4))}…: {msg}", T.BAD);
                return false;
            }
        }
        return true;
    }

    /// <summary>Run in a ThreadJob. c=null means switch back to DHCP.</summary>
    public static bool Apply(N.ThreadJob job, string iface, IpPlan? c = null, bool persistent = true, string? be = null)
    {
        be ??= Backend();
        var mode = c == null ? "DHCP" : $"static {c.Cidr}";
        var names = new Dictionary<string, string> { ["nm"] = "NetworkManager", ["dhcpcd"] = "dhcpcd", ["ip"] = "ip (runtime only)" };
        job.Emit($"Applying {mode} on {iface} via {names[be]}…", T.ACCENT);
        bool ok;
        if (be == "nm") ok = Run(job, c == null ? NmDhcpCmds(iface) : NmStaticCmds(iface, c, persistent), ignoreFirst: true);
        else if (be == "dhcpcd")
        {
            if (c == null || persistent)
            {
                try { File.WriteAllText(DhcpcdConf, DhcpcdConfSet(N.ReadF(DhcpcdConf), iface, c)); }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException) { job.Emit($"✗ cannot write {DhcpcdConf}: {e.Message}", T.BAD); return false; }
                ok = Run(job, new() { new[] { "ip", "addr", "flush", "dev", iface, "scope", "global" }, new[] { "systemctl", "restart", "dhcpcd" } });
            }
            else
            {
                ok = Run(job, new List<string[]> { new[] { "dhcpcd", "-x", iface } }.Concat(IpStaticCmds(iface, c)).ToList(), ignoreFirst: true);
                if (ok && c.Dns.Count > 0) WriteResolv(c.Dns, job);
            }
        }
        else if (c == null)
        {
            var (rok, msg) = N.RenewDhcp(iface);
            ok = rok;
            job.Emit(msg, T.DIM);
        }
        else
        {
            ok = Run(job, IpStaticCmds(iface, c));
            if (ok && c.Dns.Count > 0) WriteResolv(c.Dns, job);
            if (ok && persistent) job.Emit("Note: no NetworkManager/dhcpcd here, so this lasts until reboot.", T.WARN);
        }
        return ok && Verify(job, iface, c);
    }

    static bool Verify(N.ThreadJob job, string iface, IpPlan? c, int wait = 15)
    {
        var cidr = "";
        for (int i = 0; i < wait * 2; i++)
        {
            if (job.Cancel) return false;
            cidr = N.Ipv4Cidr(iface);
            if (cidr != "" && (c == null || cidr == c.Cidr)) break;
            Thread.Sleep(500);
        }
        if (c != null && cidr != c.Cidr) { job.Emit($"✗ {iface} shows '{(cidr != "" ? cidr : "no IP")}' (is the cable connected?)", T.BAD); return false; }
        if (cidr == "") { job.Emit($"✗ no DHCP lease on {iface} yet", T.WARN); return false; }
        var gw = c?.Gw is { Length: > 0 } cg ? cg : N.DefaultGateway(iface) ?? "";
        job.Emit($"✓ {iface} is {cidr}" + (gw != "" ? $", gateway {gw}" : ""), T.GOOD);
        if (gw != "")
        {
            var (rc, o) = N.Sh(new[] { "ping", "-n", "-c", "2", "-W", "1", "-I", iface, gw }, 6);
            var m = Regex.Match(o, @"= [\d.]+/([\d.]+)/");
            job.Emit(rc == 0 ? $"✓ gateway answers ping ({(m.Success ? m.Groups[1].Value : "?")} ms)" : "! gateway did not answer ping (wrong gateway/VLAN, or ICMP blocked)", rc == 0 ? T.GOOD : T.WARN);
        }
        var dns = N.DnsServers(iface);
        if (dns.Count > 0) job.Emit($"DNS: {string.Join(", ", dns)}", T.DIM);
        return true;
    }
}
