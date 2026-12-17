using System.Diagnostics;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Cryptography.X509Certificates;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Tools;

public sealed class Cancelled : Exception { }

/// <summary>Background job that also collects result cards (diagnostics.result()).</summary>
public class DiagJob : N.ThreadJob
{
    readonly List<Card> results = new();
    public List<Card> Results { get { lock (results) return results.ToList(); } }
    public DiagJob(Action<DiagJob> fn) : base(_ => { }, false) { Start(j => fn(this)); }

    public void Result(string title, string value, string detail = "", string state = "unknown")
    {
        var colour = state switch { "pass" => T.GOOD, "fail" => T.BAD, _ => T.WARN };
        lock (results) results.Add(new Card(title, value, detail, colour));
        Emit($"{title}: {value}. {detail}", colour);
    }

    public void AddCard(Card c) { lock (results) results.Add(c); }

    public void Reorder(Func<List<Card>, List<Card>> f) { lock (results) { var n = f(results.ToList()); results.Clear(); results.AddRange(n); } }

    public void Check() { if (Cancel) throw new Cancelled(); }

    /// <summary>Run a command, echoing it and its output; Stop terminates it promptly.</summary>
    public (int Rc, string Out) Command(IList<string> args, double timeout = 8)
    {
        Check();
        Emit("$ " + string.Join(' ', args.Select(a => a.Contains(' ') ? $"'{a}'" : a)), T.DIM);
        if (N.Which(args[0]) == null) { Emit($"{args[0]} missing; rerun install.sh", T.BAD); return (127, ""); }
        var job = new N.Job(args, new Dictionary<string, string> { ["LC_ALL"] = "C" });
        var sw = Stopwatch.StartNew();
        while (job.Running)
        {
            if (Cancel || sw.Elapsed.TotalSeconds >= timeout)
            {
                job.Stop(N.SIGKILL);
                var partial = string.Join("\n", job.Lines.All().Select(l => l.Text));
                if (partial.Trim() != "") Emit(partial.TrimEnd());
                if (Cancel) throw new Cancelled();
                Emit("Command timed out", T.WARN);
                return (124, partial);
            }
            Thread.Sleep(50);
        }
        var output = string.Join("\n", job.Lines.All().Select(l => l.Text));
        if (output.Trim() != "") Emit(output.TrimEnd());
        return (job.Rc ?? 1, output);
    }
}

/// <summary>Bounded IPv4 field diagnostics and cloud checks (diagnostics.py + cloud.py). Nothing is reconfigured.</summary>
public static class Diagnostics
{
    public sealed record V4(IPAddress Ip, int Prefix)
    {
        public uint Mask => Prefix == 0 ? 0 : uint.MaxValue << (32 - Prefix);
        public uint U => ToU(Ip);
        public uint Network => U & Mask;
        public uint Broadcast => Network | ~Mask;
        public bool Contains(IPAddress a) => (ToU(a) & Mask) == Network;
        public string Net => $"{FromU(Network)}/{Prefix}";
        public override string ToString() => $"{Ip}/{Prefix}";
    }

    public static uint ToU(IPAddress a) { var b = a.GetAddressBytes(); return (uint)(b[0] << 24 | b[1] << 16 | b[2] << 8 | b[3]); }
    public static IPAddress FromU(uint u) => new(new[] { (byte)(u >> 24), (byte)(u >> 16), (byte)(u >> 8), (byte)u });

    public static V4? ParseCidr(string cidr)
    {
        var p = cidr.Split('/');
        if (p.Length != 2 || !IPAddress.TryParse(p[0], out var ip) || ip.AddressFamily != AddressFamily.InterNetwork || !int.TryParse(p[1], out var pre)) return null;
        return new V4(ip, pre);
    }

    public static V4? Context(DiagJob job, string iface)
    {
        var info = N.Link(iface);
        if (!info.Exists || !info.Carrier) { job.Result("Interface", "No active link", iface, "fail"); return null; }
        var a = ParseCidr(N.Ipv4Cidr(iface));
        if (a == null) { job.Result("Interface", "IPv4 required", iface); return null; }
        job.Emit($"Interface {iface}, source {a}", T.HEAD);
        return a;
    }

    public static string? Resolve(DiagJob job, string target, IPAddress source, string? server = null)
    {
        target = target.Trim();
        if (IPAddress.TryParse(target, out var ip) && ip.AddressFamily == AddressFamily.InterNetwork && target.Count(c => c == '.') == 3) return ip.ToString();
        if (!Regex.IsMatch(target, @"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$"))
        {
            job.Result("Target", "Enter an IPv4 address or hostname");
            return null;
        }
        var args = new List<string> { "dig", "-4", "-b", source.ToString(), "+time=2", "+tries=1", "+short" };
        if (server != null) args.Add("@" + server);
        args.Add(target); args.Add("A");
        var (rc, o) = job.Command(args, 5);
        if (rc == 0)
            foreach (var line in o.Split('\n'))
                if (IPAddress.TryParse(line.Trim(), out var a) && a.AddressFamily == AddressFamily.InterNetwork && line.Trim().Count(c => c == '.') == 3) return a.ToString();
        return null;
    }

    public static void Run(DiagJob job, string kind, string iface, string target)
    {
        try
        {
            switch (kind)
            {
                case "mtu": Mtu(job, iface, target); break;
                case "duplicate": Duplicate(job, iface, target); break;
                case "connectivity": Connectivity(job, iface, target); break;
                case "ntp": Cloud.Ntp(job, iface, target); break;
                case "nat": Cloud.Nat(job, iface, target); break;
                case "m365": Cloud.M365(job, iface, target); break;
                case "meraki": CloudChecks.Meraki(job, iface, target); break;
                case "proxy": CloudChecks.Proxy(job, iface, target); break;
                case "egress": CloudChecks.Egress(job, iface, target); break;
            }
        }
        catch (Cancelled) { job.Result("Test", "Stopped", "Partial results retained"); }
    }

    static void Mtu(DiagJob job, string iface, string target)
    {
        var address = Context(job, iface);
        if (address == null) return;
        if (target.ToLowerInvariant() is "gateway" or "gw") target = N.DefaultGateway(iface) ?? "";
        var ip = Resolve(job, target, address.Ip);
        if (ip == null) { job.Result("Destination", "Could not resolve target"); return; }
        if (!int.TryParse(N.Link(iface).Mtu, out var ceiling) || ceiling < 68 || ceiling > 65535) { job.Result("MTU", "Local MTU unavailable"); return; }
        job.Result("Local interface MTU", $"{ceiling} bytes", iface, "pass");
        string Probe(int size)
        {
            var (rc, o) = job.Command(new[] { "ping", "-4", "-n", "-I", iface, "-M", "do", "-c", "2", "-W", "1", "-w", "3", "-s", (size - 28).ToString(), ip }, 4);
            if (rc == 0) return "pass";
            var low = o.ToLowerInvariant();
            if (low.Contains("message too long") || low.Contains("frag needed") || low.Contains("fragmentation needed")) return "large";
            return "unknown";
        }
        int lo = 68;
        if (Probe(lo) != "pass") { job.Result("Path MTU", "Inconclusive", "Small probe failed; ICMP may be blocked"); return; }
        int high = ceiling, best = lo;
        while (lo <= high)
        {
            int mid = (lo + high) / 2;
            var status = Probe(mid);
            if (status == "unknown")
            {
                job.Result("Path MTU", "Inconclusive", $"No definitive reply at {mid} bytes");
                job.Result("Largest verified packet", $"{best} bytes", "IPv4 + ICMP headers included", "pass");
                return;
            }
            if (status == "pass") { best = mid; lo = mid + 1; } else high = mid - 1;
        }
        if (best == ceiling) job.Result("Verified path MTU", $"At least {best} bytes", "Search capped at local interface MTU", "pass");
        else job.Result("Measured path MTU", $"{best} bytes", "IPv4 + ICMP headers included; this destination", "pass");
    }

    static void Duplicate(DiagJob job, string iface, string target)
    {
        var address = Context(job, iface);
        if (address == null) return;
        IPAddress ip;
        if (target.Trim() == "") ip = address.Ip;
        else if (!IPAddress.TryParse(target.Trim(), out ip!) || ip.AddressFamily != AddressFamily.InterNetwork) { job.Result("Target", "Enter a local IPv4 address"); return; }
        uint u = ToU(ip);
        if (!address.Contains(ip) || (u >> 28) == 14 || u == 0 || u == address.Network || u == address.Broadcast)
        {
            job.Result("Target", "Use a host address on this subnet", address.Net);
            return;
        }
        var own = N.Link(iface).Mac.ToLowerInvariant();
        var (rc, output) = job.Command(new[] { "arping", "-b", "-I", iface, "-s", "0.0.0.0", "-c", "3", "-w", "4", ip.ToString() }, 6);
        if (rc is not (0 or 1) || !Regex.IsMatch(output, @"Received\s+\d+\s+response"))
        {
            job.Result("ARP probe", "Inconclusive", "See RAW for command error or missing summary");
            return;
        }
        var macs = Regex.Matches(output, @"\[([0-9A-Fa-f:]{17})\]").Select(m => m.Groups[1].Value.ToLowerInvariant()).Distinct().Where(m => m != own).OrderBy(m => m).ToList();
        job.Emit("ARP responders: " + (macs.Count > 0 ? string.Join(", ", macs) : "none"), T.HEAD);
        foreach (var mac in macs) job.Result("Responder", mac, ip.ToString(), "pass");
        if (macs.Count > 1 || ip.Equals(address.Ip) && macs.Count > 0) job.Result("Address conflict", "Possible duplicate IP", "Proxy ARP can also produce replies", "fail");
        else if (macs.Count > 0) job.Result("Address in use", "One responder observed", "No duplicate observed; not a guarantee", "pass");
        else job.Result("ARP observation", "No other responder", "Sleeping/filtered hosts may not reply");
    }

    public static Socket TcpBound(string iface, IPAddress source, int timeoutMs = 3000)
    {
        var s = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp) { SendTimeout = timeoutMs, ReceiveTimeout = timeoutMs };
        try { s.SetRawSocketOption(1, 25, System.Text.Encoding.ASCII.GetBytes(iface + "\0")); } catch { }
        s.Bind(new IPEndPoint(source, 0));
        return s;
    }

    public static void ConnectWithTimeout(Socket s, IPAddress ip, int port, int timeoutMs)
    {
        var t = s.ConnectAsync(new IPEndPoint(ip, port));
        if (!t.Wait(timeoutMs)) { s.Dispose(); throw new SocketException((int)SocketError.TimedOut); }
        if (t.IsFaulted) throw t.Exception!.InnerException!;
    }

    static void Connectivity(DiagJob job, string iface, string target)
    {
        target = target.Trim();
        if (N.IsIp(target)) { job.Result("Target", "Enter a hostname for DNS and HTTPS checks"); return; }
        var address = Context(job, iface);
        if (address == null) return;
        var gateway = N.DefaultGateway(iface);
        if (gateway != null)
        {
            var (rc, _) = job.Command(new[] { "ping", "-4", "-n", "-I", iface, "-c", "2", "-W", "1", "-w", "3", gateway }, 4);
            job.Result("Gateway ICMP", rc == 0 ? "Replies received" : "No reply", gateway, rc == 0 ? "pass" : "unknown");
        }
        else job.Result("Gateway", "No default gateway on interface", iface);
        var server = N.DnsServers(iface).FirstOrDefault(x => N.IsIp(x) && !x.Contains(':'));
        if (server == null) { job.Result("DNS", "No IPv4 resolver available"); return; }
        var ip = Resolve(job, target, address.Ip, server);
        if (ip == null) { job.Result("DNS", "No IPv4 answer", server, "fail"); return; }
        job.Result("DNS / IPv4 target", ip, $"Resolver {server}", "pass");
        job.Check();
        try
        {
            using var sock = TcpBound(iface, address.Ip);
            job.Emit($"TCP connect to {ip}:443 via {iface}", T.DIM);
            ConnectWithTimeout(sock, IPAddress.Parse(ip), 443, 3000);
            job.Result("TCP 443", "Connected", ip, "pass");
        }
        catch (Exception e) { job.Result("TCP 443", "Connection failed", e.Message, "fail"); }
        // Pin the DNS result, ignore proxies, verify the certificate, never follow redirects.
        var (crc, o) = job.Command(new[] { "curl", "-4", "--interface", iface, "--noproxy", "*", "--proto", "=https", "--connect-timeout", "3", "--max-time", "6",
            "--silent", "--show-error", "--output", "/dev/null", "--write-out", "%{http_code}", "--resolve", $"{target}:443:{ip}", "--", $"https://{target}/" }, 7);
        var code = o.Trim();
        if (crc == 0 && Regex.IsMatch(code, "^[1-5][0-9]{2}$")) job.Result("HTTPS / TLS", $"HTTP {code}", "Certificate verified; response received", "pass");
        else job.Result("HTTPS / TLS", "Request failed", "See RAW; TLS, routing or server may be responsible", "fail");
        PublicIpCard(job, iface);
    }

    public static PublicIp.Info? PublicIpInfo(DiagJob job, string iface)
    {
        job.Check();
        var (rc, o) = job.Command(new[] { "curl", "-4", "--interface", iface, "--noproxy", "*", "--proto", "=https", "--connect-timeout", "3", "--max-time", "6",
            "--silent", "--show-error", "-H", "Referer: https://speed.cloudflare.com/", "--", "https://speed.cloudflare.com/meta" }, 7);
        return rc == 0 ? PublicIp.ParseMeta(o.Trim()) : null;
    }

    static void PublicIpCard(DiagJob job, string iface)
    {
        var info = PublicIpInfo(job, iface);
        if (info != null)
        {
            var place = PublicIp.PlaceText(info);
            if (place != "") job.Emit($"Seen from {place}", T.DIM);
            var isp = PublicIp.IspText(info);
            job.Result("Public IP / ISP", info.Ip, isp != "" ? isp : "Provider not reported", "pass");
        }
        else job.Result("Public IP / ISP", "Lookup unavailable", "Informational only; does not affect the checks above");
    }
}

/// <summary>NTP time sources, NAT behaviour (STUN) and Microsoft 365 / Teams readiness.</summary>
public static class Cloud
{
    static void CheckCancel(DiagJob job) => job.Check();

    public static Socket UdpSocket(string iface, IPAddress source)
    {
        var s = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
        try { s.SetRawSocketOption(1, 25, System.Text.Encoding.ASCII.GetBytes(iface + "\0")); } catch { }
        s.Bind(new IPEndPoint(source, 0));
        return s;
    }

    public static (string Host, int Port) SplitHostPort(string spec, int dflt)
    {
        spec = spec.Trim();
        var m = Regex.Match(spec, @"^\[?([^\]]+?)\]?(?::(\d{1,5}))?$");
        if (!m.Success) return (spec, dflt);
        int port = m.Groups[2].Success ? int.Parse(m.Groups[2].Value) : dflt;
        return (m.Groups[1].Value, port is > 0 and < 65536 ? port : dflt);
    }

    internal static string? Lookup(DiagJob job, string host, IPAddress source) =>
        N.IsIp(host) ? (host.Contains(':') ? null : host) : Diagnostics.Resolve(job, host, source);

    // --- NTP -----------------------------------------------------------------------------
    const long NtpDelta = 2208988800;
    static readonly string[] PublicNtp = { "time.cloudflare.com", "pool.ntp.org", "time.windows.com", "time.google.com" };
    static readonly Dictionary<string, string> KissCodes = new() { ["RATE"] = "Rate limited (kiss-o'-death)", ["DENY"] = "Access denied (kiss-o'-death)", ["RSTR"] = "Access restricted (kiss-o'-death)" };

    static double Now() => DateTime.UtcNow.Subtract(DateTime.UnixEpoch).TotalSeconds;

    static byte[] ToNtp(double t)
    {
        ulong whole = (ulong)((long)Math.Floor(t) + NtpDelta) & 0xFFFFFFFF;
        ulong frac = (ulong)((t - Math.Floor(t)) * 4294967296.0) & 0xFFFFFFFF;
        return new[] { (byte)(whole >> 24), (byte)(whole >> 16), (byte)(whole >> 8), (byte)whole, (byte)(frac >> 24), (byte)(frac >> 16), (byte)(frac >> 8), (byte)frac };
    }

    static double FromNtp(byte[] b, int o)
    {
        uint sec = (uint)(b[o] << 24 | b[o + 1] << 16 | b[o + 2] << 8 | b[o + 3]);
        uint frac = (uint)(b[o + 4] << 24 | b[o + 5] << 16 | b[o + 6] << 8 | b[o + 7]);
        return sec - NtpDelta + frac / 4294967296.0;
    }

    public sealed record NtpReply(int Li, int Version, int Mode, int Stratum, string RefId, double Offset, double Delay);

    public static NtpReply ParseNtp(byte[] data, double t1, double t4)
    {
        if (data.Length < 48) throw new ArgumentException("short NTP reply");
        int li = data[0] >> 6, vn = (data[0] >> 3) & 7, mode = data[0] & 7, stratum = data[1];
        var raw = data[12..16];
        string refid = stratum <= 1 ? System.Text.Encoding.ASCII.GetString(raw).TrimEnd('\0') : new IPAddress(raw).ToString();
        double t2 = FromNtp(data, 32), t3 = FromNtp(data, 40);
        return new NtpReply(li, vn, mode, stratum, refid, ((t2 - t1) + (t3 - t4)) / 2, (t4 - t1) - (t3 - t2));
    }

    internal static NtpReply? NtpQuery(Socket sock, string ip, double timeout = 2.0, int port = 123)
    {
        var packet = new byte[48];
        packet[0] = (0 << 6) | (4 << 3) | 3;
        double t1 = Now();
        var stamp = ToNtp(t1);
        Array.Copy(stamp, 0, packet, 40, 8);
        var dest = new IPEndPoint(IPAddress.Parse(ip), port);
        sock.SendTo(packet, dest);
        var deadline = Stopwatch.StartNew();
        var buf = new byte[512];
        while (true)
        {
            double remaining = timeout - deadline.Elapsed.TotalSeconds;
            if (remaining <= 0) return null;
            if (!sock.Poll((int)(remaining * 1e6), SelectMode.SelectRead)) return null;
            EndPoint from = new IPEndPoint(IPAddress.Any, 0);
            int n;
            try { n = sock.ReceiveFrom(buf, ref from); } catch { return null; }
            double t4 = Now();
            if (((IPEndPoint)from).Address.ToString() == ip && n >= 48 && buf.AsSpan(24, 8).SequenceEqual(stamp))
                return ParseNtp(buf[..n], t1, t4);
        }
    }

    static List<string> ConfiguredNtpServers(DiagJob job)
    {
        var names = new List<string>();
        if (N.Have("chronyc"))
        {
            var (rc, o) = job.Command(new[] { "chronyc", "-n", "-c", "sources" }, 4);
            if (rc == 0)
                foreach (var line in o.Split('\n'))
                {
                    var p = line.Split(',');
                    if (p.Length > 2 && p[0] == "^") names.Add(p[2]);
                }
        }
        if (names.Count == 0 && N.Have("timedatectl"))
        {
            var (rc, o) = job.Command(new[] { "timedatectl", "show-timesync", "-p", "ServerName", "-p", "LinkNTPServers", "-p", "SystemNTPServers" }, 4);
            if (rc == 0)
                foreach (var line in o.Split('\n'))
                {
                    int i = line.IndexOf('=');
                    if (i >= 0) names.AddRange(line[(i + 1)..].Split(' ', StringSplitOptions.RemoveEmptyEntries));
                }
        }
        return names.Where(n => n != "").Distinct().Take(3).ToList();
    }

    static bool? LocalSync(DiagJob job)
    {
        if (!N.Have("timedatectl")) return null;
        var (rc, o) = job.Command(new[] { "timedatectl", "show", "-p", "NTPSynchronized", "--value" }, 4);
        return rc != 0 ? null : o.Trim().ToLowerInvariant() == "yes";
    }

    public static string FmtOffset(double s)
    {
        double a = Math.Abs(s);
        if (a >= 120) return $"{s / 60:+0.0;-0.0} min";
        if (a >= 1) return $"{s:+0.00;-0.00} s";
        return $"{s * 1000:+0.0;-0.0} ms";
    }

    static double Median(IEnumerable<double> v) { var a = v.OrderBy(x => x).ToList(); return a.Count % 2 == 1 ? a[a.Count / 2] : (a[a.Count / 2 - 1] + a[a.Count / 2]) / 2; }

    public static void Ntp(DiagJob job, string iface, string target)
    {
        var address = Diagnostics.Context(job, iface);
        if (address == null) return;
        var sources = new List<(string Label, string Host)>();
        if (target.Trim() != "") sources.Add(("Your server", SplitHostPort(target, 123).Host));
        var gateway = N.DefaultGateway(iface);
        if (gateway != null) sources.Add(("Gateway", gateway));
        foreach (var n in ConfiguredNtpServers(job)) sources.Add(("This Pi's server", n));
        foreach (var n in PublicNtp) sources.Add(("Public", n));
        var seen = new HashSet<string>();
        var unique = sources.Where(s => seen.Add(s.Host.ToLowerInvariant())).ToList();
        var replies = new List<(string Label, string Host, string Ip, NtpReply? Reply)>();
        using (var sock = UdpSocket(iface, address.Ip))
            foreach (var (label, host) in unique)
            {
                CheckCancel(job);
                var ip = Lookup(job, host, address.Ip);
                if (ip == null) { job.Result($"{label}: {host}", "Name not resolved", "Check DNS", "unknown"); continue; }
                job.Emit($"NTP query to {host} ({ip}) UDP 123", T.DIM);
                var reply = NtpQuery(sock, ip);
                if (reply == null && label is "Public" or "Your server") reply = NtpQuery(sock, ip);
                replies.Add((label, host, ip, reply));
            }
        var good = replies.Where(r => r.Reply is { } x && x.Li != 3 && x.Stratum is >= 1 and <= 15).ToList();
        var publicGood = good.Where(r => r.Label == "Public").ToList();
        double? consensus = null;
        var basis = publicGood.Count >= 2 ? publicGood : good;
        if (basis.Count >= 2) consensus = Median(basis.Select(r => r.Reply!.Offset));
        var synced = LocalSync(job);
        if (consensus is double cs)
        {
            double a = Math.Abs(cs);
            var state = a < 0.5 ? "pass" : a < 300 ? "unknown" : "fail";
            var note = state switch { "pass" => "Agrees with the time servers", "unknown" => "Off by more than half a second", _ => "More than 5 minutes out: Kerberos / AD sign-in would fail" };
            job.Result("This Pi's clock", FmtOffset(-cs) + " vs servers", note, state);
        }
        if (synced is bool sy) job.Result("Pi time sync", sy ? "Synchronised" : "Not synchronised", "systemd/chrony status", sy ? "pass" : "unknown");
        foreach (var (label, host, ip, reply) in replies)
        {
            var title = host != ip ? $"{label}: {host}" : $"{label}: {ip}";
            if (reply == null)
            {
                var state = label is "Public" or "Your server" ? "fail" : "unknown";
                var detail = label == "Gateway" ? "No NTP service here (normal for many routers)" : "No reply on UDP 123: blocked, or not an NTP server";
                job.Result(title, "No reply", detail, state);
                continue;
            }
            if (reply.Stratum == 0 && KissCodes.TryGetValue(reply.RefId, out var kiss)) { job.Result(title, kiss, ip, "fail"); continue; }
            if (reply.Li == 3 || reply.Stratum == 0 || reply.Stratum >= 16) { job.Result(title, "Not synchronised", $"Stratum {reply.Stratum}; server has no good time source", "fail"); continue; }
            var det = $"Stratum {reply.Stratum} · ref {(reply.RefId == "" ? "?" : reply.RefId)} · delay {reply.Delay * 1000:0} ms";
            if (consensus == null) { job.Result(title, FmtOffset(reply.Offset) + " vs Pi", det, "pass"); continue; }
            double drift = reply.Offset - consensus.Value, ad = Math.Abs(drift);
            var st = ad < 0.1 ? "pass" : ad < 1 ? "unknown" : "fail";
            job.Result(title, st == "pass" ? "Agrees" : FmtOffset(drift) + " vs others", det, st);
        }
        if (replies.Count > 0 && !replies.Any(r => r.Label == "Public" && r.Reply != null))
            job.Result("Public NTP", "No public server answered", "Outbound UDP 123 looks blocked; devices need an internal time source", "fail");
    }

    // --- STUN / NAT ----------------------------------------------------------------------
    const uint StunMagic = 0x2112A442;
    internal static readonly string[] StunServers = { "stun.l.google.com:19302", "stun1.l.google.com:19302", "stun.cloudflare.com:3478" };

    static byte[] StunRequest(byte[] tid, ushort method = 0x0001, byte[]? attrs = null)
    {
        attrs ??= Array.Empty<byte>();
        var p = new byte[20 + attrs.Length];
        p[0] = (byte)(method >> 8); p[1] = (byte)method; p[2] = (byte)(attrs.Length >> 8); p[3] = (byte)attrs.Length;
        p[4] = 0x21; p[5] = 0x12; p[6] = 0xA4; p[7] = 0x42;
        Array.Copy(tid, 0, p, 8, 12);
        Array.Copy(attrs, 0, p, 20, attrs.Length);
        return p;
    }

    public static (string Ip, int Port)? ParseStun(byte[] data, byte[] tid)
    {
        if (data.Length < 20) return null;
        int mtype = data[0] << 8 | data[1], length = data[2] << 8 | data[3];
        uint magic = (uint)(data[4] << 24 | data[5] << 16 | data[6] << 8 | data[7]);
        if (magic != StunMagic || !data.AsSpan(8, 12).SequenceEqual(tid) || (mtype & 0xC000) != 0) return null;
        if ((mtype & 0x0110) is not (0x0100 or 0x0110)) return null;
        int pos = 20, end = Math.Min(data.Length, 20 + length);
        (string, int)? found = null;
        while (pos + 4 <= end)
        {
            int atype = data[pos] << 8 | data[pos + 1], alen = data[pos + 2] << 8 | data[pos + 3];
            var value = data.AsSpan(pos + 4, Math.Min(alen, data.Length - pos - 4));
            if (atype is 0x0020 or 0x8020 && value.Length >= 8 && value[1] == 1)
            {
                int port = (value[2] << 8 | value[3]) ^ (int)(StunMagic >> 16);
                uint ip = (uint)(value[4] << 24 | value[5] << 16 | value[6] << 8 | value[7]) ^ StunMagic;
                return (Diagnostics.FromU(ip).ToString(), port);
            }
            if (atype == 0x0001 && value.Length >= 8 && value[1] == 1 && found == null)
                found = (new IPAddress(value.Slice(4, 4).ToArray()).ToString(), value[2] << 8 | value[3]);
            pos += 4 + alen + ((4 - alen % 4) % 4);
        }
        return found ?? ("", 0);
    }

    public static ((string Ip, int Port) Mapped, double Rtt)? StunExchange(Socket sock, string ip, int port, double timeout = 1.5, int tries = 2, bool allocate = false)
    {
        var dest = new IPEndPoint(IPAddress.Parse(ip), port);
        var buf = new byte[2048];
        for (int t = 0; t < tries; t++)
        {
            var packets = new List<(byte[] Tid, byte[] Pkt)>();
            var tid = new byte[12]; Random.Shared.NextBytes(tid);
            packets.Add((tid, StunRequest(tid)));
            if (allocate)
            {
                var atid = new byte[12]; Random.Shared.NextBytes(atid);
                // REQUESTED-TRANSPORT UDP (17): an unauthenticated Allocate gets a 401, which still proves the path.
                packets.Add((atid, StunRequest(atid, 0x0003, new byte[] { 0x00, 0x19, 0x00, 0x04, 17, 0, 0, 0 })));
            }
            var sw = Stopwatch.StartNew();
            foreach (var (_, pkt) in packets) sock.SendTo(pkt, dest);
            while (true)
            {
                double remaining = timeout - sw.Elapsed.TotalSeconds;
                if (remaining <= 0) break;
                if (!sock.Poll((int)(remaining * 1e6), SelectMode.SelectRead)) break;
                EndPoint from = new IPEndPoint(IPAddress.Any, 0);
                int n;
                try { n = sock.ReceiveFrom(buf, ref from); } catch { break; }
                if (((IPEndPoint)from).Address.ToString() != ip) continue;
                foreach (var (ptid, _) in packets)
                    if (ParseStun(buf[..n], ptid) is { } mapped) return (mapped, sw.Elapsed.TotalMilliseconds);
            }
        }
        return null;
    }

    public static void Nat(DiagJob job, string iface, string target)
    {
        var address = Diagnostics.Context(job, iface);
        if (address == null) return;
        var specs = new List<string>();
        if (target.Trim() != "") specs.Add(target.Trim());
        specs.AddRange(StunServers.Where(s => s != target.Trim()));
        var servers = new List<(string Host, string Ip, int Port)>();
        var seen = new HashSet<string>();
        foreach (var spec in specs)
        {
            CheckCancel(job);
            var (host, port) = SplitHostPort(spec, 3478);
            var ip = Lookup(job, host, address.Ip);
            if (ip == null) { job.Result($"STUN {host}", "Name not resolved", "Check DNS", "unknown"); continue; }
            if (seen.Add(ip)) servers.Add((host, ip, port));
        }
        if (servers.Count == 0) { job.Result("STUN", "No servers to test", "DNS is needed to find public STUN servers", "fail"); return; }
        var mappings = new List<(string Host, string Ip, int Port)>();
        int localPort;
        using (var sock = UdpSocket(iface, address.Ip))
        {
            localPort = ((IPEndPoint)sock.LocalEndPoint!).Port;
            job.Result("Local UDP socket", $"{address.Ip}:{localPort}", iface, "pass");
            foreach (var (host, ip, port) in servers)
            {
                CheckCancel(job);
                job.Emit($"STUN binding to {host} ({ip}:{port}) from port {localPort}", T.DIM);
                var got = StunExchange(sock, ip, port);
                if (got == null || got.Value.Mapped.Ip == "") { job.Result($"STUN {host}", "No reply", $"{ip} UDP {port}", "unknown"); continue; }
                var ((mip, mport), rtt) = got.Value;
                mappings.Add((host, mip, mport));
                job.Result($"Seen by {host}", $"{mip}:{mport}", $"{rtt:0} ms round trip", "pass");
            }
        }
        if (mappings.Count == 0)
        {
            job.Result("UDP to the internet", "No STUN replies", "Outbound UDP looks blocked or filtered. Teams media falls back to TCP 443 and Meraki AutoVPN cannot form direct tunnels.", "fail");
            return;
        }
        if ((Diagnostics.ToU(address.Ip) & 0xFFC00000) == 0x64400000)
            job.Result("Carrier-grade NAT", "This link uses 100.64/10", "Another NAT layer at the ISP: inbound and peer-to-peer UDP are limited", "unknown");
        var ips = mappings.Select(m => m.Ip).ToHashSet();
        var ports = mappings.Select(m => m.Port).ToHashSet();
        if (mappings[0].Ip == address.Ip.ToString()) job.Result("NAT", "None", "This interface has a public address", "pass");
        else if (mappings.Count < 2) job.Result("NAT behaviour", "Inconclusive", "Only one STUN server answered; two are needed to compare");
        else if (ips.Count > 1)
            job.Result("NAT behaviour", "Public address changes", "Different destinations saw different public IPs (load-balanced WAN or a carrier NAT pool). Peer-to-peer UDP and VPN hole-punching are unreliable.", "fail");
        else if (ports.Count > 1)
            job.Result("NAT behaviour", "Symmetric (unfriendly)", "The public port changes per destination. Meraki AutoVPN reports this as \"Unfriendly\" NAT; Teams and other peer-to-peer media must use relays. Fix with a static/1:1 NAT or a fixed source-port rule upstream.", "fail");
        else
        {
            job.Result("NAT behaviour", "Endpoint-independent (friendly)", "Same public address and port for every destination: UDP hole-punching works (Meraki AutoVPN, Teams direct media).", "pass");
            if (mappings[0].Port == localPort) job.Emit("The NAT kept the original source port (port preservation)", T.DIM);
        }
        var info = Diagnostics.PublicIpInfo(job, iface);
        if (info != null && info.Ip != "")
        {
            bool same = ips.Contains(info.Ip);
            job.Result("HTTPS (TCP) public IP", info.Ip, same ? "Same as UDP" : "Differs from UDP: TCP and UDP leave by different routes/WANs", same ? "pass" : "unknown");
        }
    }

    // --- Microsoft 365 / Teams -------------------------------------------------------------
    static readonly (string Label, string Host)[] M365Hosts =
    {
        ("Sign-in (Entra ID)", "login.microsoftonline.com"), ("Exchange Online", "outlook.office365.com"), ("Teams", "teams.microsoft.com"),
        ("Microsoft 365 portal", "www.office.com"), ("Microsoft Graph", "graph.microsoft.com"),
    };
    const string TeamsRelay = "worldaz.tr.teams.microsoft.com";
    static readonly (int Port, string Name)[] TeamsPorts = { (3478, "STUN / control"), (3479, "Audio"), (3480, "Video"), (3481, "Screen sharing") };
    static readonly string[] MicrosoftIssuers = { "microsoft", "digicert" };

    public static string TenantName(string target)
    {
        var t = target.Trim().ToLowerInvariant();
        t = Regex.Replace(t, "^https?://", "").Split('/')[0];
        t = Regex.Replace(t, @"(-my)?\.sharepoint\.com$", "");
        t = Regex.Replace(t, @"\.(mail\.)?onmicrosoft\.com$", "");
        return Regex.IsMatch(t, "^[a-z0-9][a-z0-9-]{0,62}$") ? t : "";
    }

    static string IssuerOrg(X509Certificate? c)
    {
        if (c == null) return "";
        var m = Regex.Match(c.Issuer, @"(?:^|,\s*)O=(""[^""]+""|[^,]+)");
        return m.Success ? m.Groups[1].Value.Trim('"').Trim() : c.Issuer;
    }

    public sealed record TlsInfo(double? ConnectMs, bool Ok, string Issuer, string Error);

    /// <summary>TCP + TLS to ip:443 with SNI host: connect time, whether the chain verified, and who issued it.</summary>
    public static TlsInfo TlsProbe(string iface, IPAddress source, string ip, string host, int timeoutMs = 4000)
    {
        Socket sock;
        double ms;
        try
        {
            sock = Diagnostics.TcpBound(iface, source, timeoutMs);
            var sw = Stopwatch.StartNew();
            Diagnostics.ConnectWithTimeout(sock, IPAddress.Parse(ip), 443, timeoutMs);
            ms = sw.Elapsed.TotalMilliseconds;
        }
        catch (Exception e) { return new TlsInfo(null, false, "", e.Message == "" ? "connection failed" : e.Message); }
        string issuer = ""; SslPolicyErrors errors = SslPolicyErrors.None;
        try
        {
            using var ns = new NetworkStream(sock, true);
            using var ssl = new SslStream(ns, false, (_, cert, _, err) => { issuer = IssuerOrg(cert); errors = err; return true; });
            var t = ssl.AuthenticateAsClientAsync(host);
            if (!t.Wait(timeoutMs)) return new TlsInfo(ms, false, issuer, "TLS handshake timed out");
            if (t.IsFaulted) throw t.Exception!.InnerException!;
        }
        catch (Exception e) { return new TlsInfo(ms, false, issuer, e.Message == "" ? "TLS handshake failed" : e.Message); }
        if (errors != SslPolicyErrors.None)
            return new TlsInfo(ms, false, issuer, errors.HasFlag(SslPolicyErrors.RemoteCertificateNameMismatch) ? "certificate name mismatch" : "certificate not trusted");
        return new TlsInfo(ms, true, issuer, "");
    }

    public static void M365(DiagJob job, string iface, string target)
    {
        var address = Diagnostics.Context(job, iface);
        if (address == null) return;
        var hosts = M365Hosts.ToList();
        var tenant = TenantName(target);
        if (target.Trim() != "" && tenant == "") job.Result("Tenant", "Not recognised", "Enter the tenant name, e.g. contoso", "unknown");
        if (tenant != "") { hosts.Add(("SharePoint", $"{tenant}.sharepoint.com")); hosts.Add(("OneDrive", $"{tenant}-my.sharepoint.com")); }
        var inspected = new List<string>(); var slow = new List<string>();
        foreach (var (label, host) in hosts)
        {
            CheckCancel(job);
            var ip = Diagnostics.Resolve(job, host, address.Ip);
            if (ip == null) { job.Result(label, "DNS failed", host, "fail"); continue; }
            job.Emit($"TLS to {host} ({ip}:443)", T.DIM);
            var info = TlsProbe(iface, address.Ip, ip, host);
            if (info.ConnectMs == null) { job.Result(label, "No connection", $"{host}: {info.Error}", "fail"); continue; }
            double ms = info.ConnectMs.Value;
            if (!info.Ok)
            {
                if (info.Issuer != "" && info.Error.Contains("not trusted")) { inspected.Add(info.Issuer); job.Result(label, "TLS inspected", $"Re-signed by {info.Issuer} · {host}", "fail"); }
                else job.Result(label, "TLS failed", $"{host}: {info.Error}", "fail");
                continue;
            }
            if (info.Issuer != "" && !MicrosoftIssuers.Any(k => info.Issuer.ToLowerInvariant().Contains(k)))
            {
                inspected.Add(info.Issuer);
                job.Result(label, "TLS inspected", $"Signed by {info.Issuer} (trusted by this Pi) · {host}", "fail");
                continue;
            }
            var state = ms < 100 ? "pass" : "unknown";
            if (ms >= 100) slow.Add(label);
            job.Result(label, $"{ms:0} ms · TLS OK", $"{host} · {(info.Issuer != "" ? info.Issuer : "certificate verified")}", state);
        }
        CheckCancel(job);
        var relayIp = Diagnostics.Resolve(job, TeamsRelay, address.Ip);
        var udpOk = new List<int>();
        if (relayIp == null) job.Result("Teams media relay", "DNS failed", TeamsRelay, "fail");
        else
        {
            using (var sock = UdpSocket(iface, address.Ip))
                foreach (var (port, name) in TeamsPorts)
                {
                    CheckCancel(job);
                    job.Emit($"UDP {port} ({name}) to {TeamsRelay} ({relayIp})", T.DIM);
                    var got = StunExchange(sock, relayIp, port, 1.5, 2, true);
                    if (got != null) { udpOk.Add(port); job.Result($"Teams UDP {port}", $"Reply in {got.Value.Rtt:0} ms", name, "pass"); }
                    else job.Result($"Teams UDP {port}", "No reply", $"{name}: blocked, or the relay ignored the probe", "unknown");
                }
            var info = TlsProbe(iface, address.Ip, relayIp, TeamsRelay);
            if (info.ConnectMs != null) job.Result("Teams relay TCP 443", $"{info.ConnectMs:0} ms", "Fallback path when UDP is blocked", "pass");
            else job.Result("Teams relay TCP 443", "No connection", info.Error, "fail");
        }
        if (inspected.Count > 0)
            job.Result("Verdict: TLS inspection", "Bypass for Microsoft 365", $"Inspected by {inspected[0]}. Microsoft recommends excluding Optimize/Allow endpoints from SSL inspection.", "fail");
        if (relayIp != null && udpOk.Count == 0)
            job.Result("Verdict: Teams media", "Will fall back to TCP", "No UDP replies on 3478-3481. Allow outbound UDP 3478-3481 to Microsoft (13.107.64.0/18, 52.112.0.0/14, 52.122.0.0/15) for good call quality.", "unknown");
        if (slow.Count > 0)
            job.Result("Verdict: latency", "Over 100 ms to " + string.Join(", ", slow.Take(2)), "Check for a distant internet breakout, proxy or VPN hairpin", "unknown");
        var all = job.Results;
        var failed = all.Where(r => T.Same(r.Col, T.BAD) && !r.Title.StartsWith("Verdict")).ToList();
        if (!all.Any(r => r.Title.StartsWith("Verdict")) && failed.Count == 0)
            job.Result("Verdict", "Ready for Microsoft 365", "Services reachable, TLS not inspected, Teams media has UDP", "pass");
        job.Reorder(rs => rs.Where(r => r.Title.StartsWith("Verdict")).Concat(rs.Where(r => !r.Title.StartsWith("Verdict"))).ToList());
    }
}
