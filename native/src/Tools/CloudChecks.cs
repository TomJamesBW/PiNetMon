using System.Collections.Concurrent;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

/// <summary>Meraki cloud reachability, proxy / captive-portal / TLS-inspection detection and
/// outbound (egress) port filtering (the matching functions in cloud.py).</summary>
public static class CloudChecks
{
    // --- shared --------------------------------------------------------------------------
    public sealed record TcpResult(string State, double? Ms, byte[] Reply, string Error);

    /// <summary>One TCP connection: State is open, refused, timeout or error. With send, those
    /// bytes are written after connecting and up to read bytes of the answer are kept.</summary>
    public static TcpResult TcpProbe(string iface, IPAddress source, string ip, int port, double timeout = 3.0, byte[]? send = null, int read = 0)
    {
        int ms = (int)(timeout * 1000);
        Socket s;
        try { s = Diagnostics.TcpBound(iface, source, ms); }
        catch (Exception e) { return new("error", null, Array.Empty<byte>(), e.Message); }
        using (s)
        {
            var sw = Stopwatch.StartNew();
            try
            {
                var t = s.ConnectAsync(new IPEndPoint(IPAddress.Parse(ip), port));
                if (!t.Wait(ms)) return new("timeout", null, Array.Empty<byte>(), "");
            }
            catch (AggregateException ae) when (ae.InnerException is SocketException se)
            {
                if (se.SocketErrorCode == SocketError.ConnectionRefused) return new("refused", sw.Elapsed.TotalMilliseconds, Array.Empty<byte>(), "");
                if (se.SocketErrorCode == SocketError.TimedOut) return new("timeout", null, Array.Empty<byte>(), "");
                return new("error", null, Array.Empty<byte>(), se.Message);
            }
            catch (Exception e) { return new("error", null, Array.Empty<byte>(), e.Message); }
            double connectMs = sw.Elapsed.TotalMilliseconds;
            var reply = new List<byte>();
            if (send != null)
            {
                try
                {
                    s.Send(send);
                    s.ReceiveTimeout = 2500;
                    var buf = new byte[Math.Max(1, read)];
                    while (reply.Count < read)
                    {
                        int n = s.Receive(buf, 0, read - reply.Count, SocketFlags.None);
                        if (n <= 0) break;
                        reply.AddRange(buf.Take(n));
                    }
                }
                catch { }
            }
            return new("open", connectMs, reply.ToArray(), "");
        }
    }

    /// <summary>(verdict, detail, state) for the NAT on this path, from public STUN servers.</summary>
    public static (string Value, string Detail, string State) StunNatType(DiagJob job, string iface, Diagnostics.V4 address)
    {
        var servers = new List<(string Host, string Ip, int Port)>();
        foreach (var spec in Cloud.StunServers)
        {
            job.Check();
            var (host, port) = Cloud.SplitHostPort(spec, 3478);
            var ip = Cloud.Lookup(job, host, address.Ip);
            if (ip != null && !servers.Any(x => x.Ip == ip)) servers.Add((host, ip, port));
        }
        var seen = new List<(string Ip, int Port)>();
        using (var sock = Cloud.UdpSocket(iface, address.Ip))
            foreach (var (host, ip, port) in servers)
            {
                job.Check();
                job.Emit($"STUN binding to {host} ({ip}:{port})", T.DIM);
                var got = Cloud.StunExchange(sock, ip, port);
                if (got != null && got.Value.Mapped.Ip != "") seen.Add(got.Value.Mapped);
            }
        if (seen.Count == 0) return ("No UDP replies", "Outbound UDP looks blocked: AutoVPN cannot form direct tunnels", "fail");
        if (seen[0].Ip == address.Ip.ToString()) return ("No NAT", "This interface has a public address", "pass");
        if (seen.Count < 2) return ("Inconclusive", "Only one STUN server answered", "unknown");
        if (seen.Select(x => x.Ip).Distinct().Count() > 1) return ("Unfriendly", "The public IP changes per destination (load-balanced WAN or carrier NAT pool)", "fail");
        if (seen.Select(x => x.Port).Distinct().Count() > 1) return ("Unfriendly", "Symmetric NAT: the public port changes per destination. Use 1:1 NAT or a fixed source port upstream.", "fail");
        return ("Friendly", $"Same public address and port for every destination ({seen[0].Ip})", "pass");
    }

    static bool HasVerdict(DiagJob job) => job.Results.Any(r => r.Title.StartsWith("Verdict"));

    static void LeadWithVerdicts(DiagJob job) =>
        job.Reorder(rs => rs.Where(r => r.Title.StartsWith("Verdict")).Concat(rs.Where(r => !r.Title.StartsWith("Verdict"))).ToList());

    // --- Meraki cloud ----------------------------------------------------------------------
    const string MerakiDashboard = "dashboard.meraki.com";
    const string MerakiApi = "api.meraki.com";
    static readonly string[] MerakiNets = { "209.206.48.0/20", "216.157.128.0/20", "158.115.128.0/19", "108.161.147.0/24", "199.231.78.0/24", "64.62.142.0/24" };
    static readonly (int Port, string Name)[] MerakiTcp = { (443, "Cloud (HTTPS)"), (80, "Backup cloud, firmware"), (7734, "Backup cloud connection"), (7752, "Backup firmware downloads") };

    public static bool InMerakiRange(string ip)
    {
        if (!IPAddress.TryParse(ip, out var a) || a.AddressFamily != AddressFamily.InterNetwork) return false;
        return MerakiNets.Select(Diagnostics.ParseCidr).Any(n => n != null && n.Contains(a));
    }

    public static void Meraki(DiagJob job, string iface, string target)
    {
        var address = Diagnostics.Context(job, iface);
        if (address == null) return;
        var problems = new List<string>();
        job.Check();
        var dashIp = Diagnostics.Resolve(job, MerakiDashboard, address.Ip);
        if (dashIp == null)
        {
            job.Result("DNS", "dashboard.meraki.com not resolved", "Meraki devices need DNS that resolves Meraki hostnames", "fail");
            problems.Add("DNS");
        }
        else
        {
            job.Result("DNS", dashIp, $"{MerakiDashboard} · {(InMerakiRange(dashIp) ? "Meraki-owned address" : "Outside the published Meraki ranges")}", "pass");
            foreach (var host in new[] { MerakiDashboard, MerakiApi })
            {
                job.Check();
                var ip = host == MerakiDashboard ? dashIp : Diagnostics.Resolve(job, host, address.Ip);
                if (ip == null) { job.Result(host, "DNS failed", "", "fail"); continue; }
                job.Emit($"TLS to {host} ({ip}:443)", T.DIM);
                var info = Cloud.TlsProbe(iface, address.Ip, ip, host);
                if (info.ConnectMs == null) { job.Result(host, "No connection", info.Error, "fail"); problems.Add("HTTPS"); }
                else if (!info.Ok && info.Issuer != "" && info.Error.Contains("not trusted")) { job.Result(host, "TLS inspected", $"Re-signed by {info.Issuer}", "fail"); problems.Add("inspection"); }
                else if (!info.Ok) { job.Result(host, "TLS failed", info.Error, "fail"); problems.Add("HTTPS"); }
                else job.Result(host, $"{info.ConnectMs:0} ms · TLS OK", info.Issuer != "" ? info.Issuer : "certificate verified", "pass");
            }
        }

        var spec = target.Trim();
        string? portIp;
        if (spec != "")
        {
            portIp = Cloud.Lookup(job, spec, address.Ip);
            if (portIp == null) job.Result("Cloud address", "Not resolved", spec, "fail");
        }
        else portIp = dashIp;
        var blocked = new List<int>();
        if (portIp != null)
        {
            job.Emit($"TCP ports to {(spec != "" ? spec : MerakiDashboard)} ({portIp})", T.HEAD);
            foreach (var (port, name) in MerakiTcp)
            {
                job.Check();
                var r = TcpProbe(iface, address.Ip, portIp, port);
                switch (r.State)
                {
                    case "open": job.Result($"TCP {port}", $"Open · {r.Ms:0} ms", name, "pass"); break;
                    case "refused": job.Result($"TCP {port}", "Refused", $"{name}: the host or a firewall reset it", "unknown"); break;
                    case "timeout": job.Result($"TCP {port}", "No answer", $"{name}: likely blocked outbound", "fail"); blocked.Add(port); break;
                    default: job.Result($"TCP {port}", "Failed", $"{name}: {r.Error}", "fail"); blocked.Add(port); break;
                }
            }
        }
        job.Emit("UDP 7351 (the main device tunnel) cannot be confirmed from a non-Meraki device. A device status of \"using the backup cloud connection\" means it is blocked.", T.DIM);

        job.Check();
        var ntpIp = Diagnostics.Resolve(job, "pool.ntp.org", address.Ip);
        if (ntpIp != null)
        {
            Cloud.NtpReply? reply;
            using (var sock = Cloud.UdpSocket(iface, address.Ip)) reply = Cloud.NtpQuery(sock, ntpIp);
            if (reply != null && reply.Stratum != 0) job.Result("NTP (pool.ntp.org)", "Reply", $"UDP 123 · {ntpIp} · stratum {reply.Stratum}", "pass");
            else { job.Result("NTP (pool.ntp.org)", "No reply", "Meraki devices need UDP 123 to pool.ntp.org", "fail"); problems.Add("NTP"); }
        }
        else { job.Result("NTP (pool.ntp.org)", "DNS failed", "", "fail"); problems.Add("NTP"); }

        job.Check();
        var (value, detail, state) = StunNatType(job, iface, address);
        job.Result("AutoVPN NAT", value, detail, state);

        if (problems.Contains("inspection"))
            job.Result("Verdict: TLS inspection", "Bypass Meraki", "Exclude *.meraki.com and the Meraki cloud ranges from SSL inspection", "fail");
        if (blocked.Count > 0)
            job.Result("Verdict: backup ports", "Blocked: TCP " + string.Join(", ", blocked), "Allow TCP 80, 443, 7734, 7752 and UDP 7351 to the ranges in Help > Firewall info", "fail");
        if (state == "fail") job.Result("Verdict: AutoVPN", "Unfriendly NAT", detail, "fail");
        if (!HasVerdict(job))
        {
            if (problems.Count > 0) job.Result("Verdict", "Problems found", string.Join(", ", problems.Distinct()), "fail");
            else job.Result("Verdict", "Ready for Meraki", "Dashboard, backup ports, NTP and NAT all OK", "pass");
        }
        LeadWithVerdicts(job);
    }

    // --- Proxy / captive portal / TLS inspection ---------------------------------------------
    static readonly (string Url, int Code, string Text)[] CaptiveProbes =
    {
        ("http://connectivitycheck.gstatic.com/generate_204", 204, ""),
        ("http://www.msftconnecttest.com/connecttest.txt", 200, "Microsoft Connect Test"),
    };
    static readonly string[] ProxyHeaders = { "via", "x-cache", "x-cache-lookup", "x-squid-error", "proxy-connection", "x-bluecoat-via", "x-forwarded-for", "x-proxy-id", "x-zscaler-transaction-id", "x-fortigate", "x-iwsaas", "x-websense" };
    static readonly string[] TlsSites = { "www.google.com", "www.microsoft.com", "www.cloudflare.com", "github.com", "www.wikipedia.org" };
    static readonly string[] PublicCas =
    {
        "google trust", "digicert", "let's encrypt", "internet security research", "sectigo", "comodo", "usertrust", "globalsign", "amazon", "microsoft", "cloudflare",
        "entrust", "godaddy", "starfield", "baltimore", "zerossl", "certum", "unizeto", "identrust", "ssl.com", "buypass", "apple", "actalis", "harica", "telia",
        "swisssign", "t-systems", "quovadis", "geotrust", "thawte", "rapidssl", "gts", "isrg", "wosign", "trustasia", "gandi", "network solutions", "e-tugra",
        "secom", "izenpe", "firmaprofesional",
    };

    public static bool IsPublicCa(string issuer) { var i = issuer.ToLowerInvariant(); return PublicCas.Any(i.Contains); }

    /// <summary>(status, headers, body) for a plain fetch without redirects or proxies; status is null on failure.</summary>
    public static (int? Status, Dictionary<string, string> Headers, string Body) HttpGet(DiagJob job, string iface, string url, int timeout = 6)
    {
        var (rc, o) = job.Command(new[] { "curl", "-4", "--interface", iface, "--noproxy", "*", "--silent", "--show-error", "--include",
            "--max-time", timeout.ToString(), "--max-filesize", "65536", "--", url }, timeout + 1);
        var none = (default(int?), new Dictionary<string, string>(), "");
        if (rc != 0) return none;
        var text = o.Replace("\r\n", "\n");
        int split = text.IndexOf("\n\n", StringComparison.Ordinal);
        var head = split >= 0 ? text[..split] : text;
        var body = split >= 0 ? text[(split + 2)..] : "";
        var lines = head.Split('\n');
        var m = Regex.Match(lines[0], @"HTTP/\S+\s+(\d{3})");
        if (!m.Success) return none;
        var headers = new Dictionary<string, string>();
        foreach (var line in lines.Skip(1))
        {
            int c = line.IndexOf(':');
            if (c > 0) headers[line[..c].Trim().ToLowerInvariant()] = line[(c + 1)..].Trim();
        }
        return (int.Parse(m.Groups[1].Value), headers, body);
    }

    static string TraceIp(string body) { var m = Regex.Match(body, @"^ip=(\S+)", RegexOptions.Multiline); return m.Success ? m.Groups[1].Value : ""; }

    static string HostOf(string url) => Regex.Replace(url, "^https?://", "").Split('/')[0];

    public static void Proxy(DiagJob job, string iface, string target)
    {
        var address = Diagnostics.Context(job, iface);
        if (address == null) return;
        var findings = new List<(string Kind, string Detail)>();

        string? portal = null;
        foreach (var (url, code, text) in CaptiveProbes)
        {
            job.Check();
            var host = HostOf(url);
            var (status, headers, body) = HttpGet(job, iface, url);
            if (status == null) { job.Result($"HTTP {host}", "No response", "TCP 80 blocked, or DNS failed", "unknown"); continue; }
            if (status is >= 300 and < 400 && headers.TryGetValue("location", out var loc))
            {
                portal = HostOf(loc);
                job.Result($"HTTP {host}", $"Redirected ({status})", $"To {portal}: a captive portal", "fail");
            }
            else if (status == code && (text == "" || body.Contains(text))) job.Result($"HTTP {host}", "Expected answer", $"HTTP {status}, not intercepted", "pass");
            else
            {
                portal ??= host;
                job.Result($"HTTP {host}", $"Different answer (HTTP {status})", "A portal or filter replied instead of the real server", "fail");
            }
            var hits = ProxyHeaders.Where(headers.ContainsKey).ToList();
            if (hits.Count > 0)
            {
                var d = $"{hits[0]}: {headers[hits[0]]}";
                findings.Add(("proxy", d.Length > 80 ? d[..80] : d));
                job.Result("Proxy headers", string.Join(", ", hits), $"Added on the way to {host}", "unknown");
            }
        }
        if (portal != null) findings.Add(("portal", portal));

        job.Check();
        var ipHttp = TraceIp(HttpGet(job, iface, "http://www.cloudflare.com/cdn-cgi/trace").Body);
        var ipHttps = TraceIp(HttpGet(job, iface, "https://www.cloudflare.com/cdn-cgi/trace").Body);
        if (ipHttp != "" && ipHttps != "")
        {
            if (ipHttp == ipHttps) job.Result("HTTP vs HTTPS egress", ipHttps, "Same public address for both", "pass");
            else
            {
                findings.Add(("proxy", $"HTTP leaves as {ipHttp}"));
                job.Result("HTTP vs HTTPS egress", "Different addresses", $"HTTP {ipHttp}, HTTPS {ipHttps}: web traffic goes through a proxy", "unknown");
            }
        }
        else job.Result("HTTP vs HTTPS egress", "Not compared", "Cloudflare trace unavailable on one of them");

        job.Check();
        var (drc, dout) = job.Command(new[] { "dig", "-4", "-b", address.Ip.ToString(), "+time=2", "+tries=1", "+short", "+search", "wpad", "A" }, 5);
        var wpad = drc == 0 ? dout.Split('\n').Select(l => l.Trim()).FirstOrDefault(l => N.IsIp(l)) ?? "" : "";
        if (wpad != "")
        {
            var pac = HttpGet(job, iface, $"http://{wpad}/wpad.dat", 4).Body;
            var prox = Regex.Matches(pac, @"PROXY\s+([\w.\-]+:\d+)").Select(x => x.Groups[1].Value).Distinct().OrderBy(x => x).ToList();
            job.Result("WPAD", $"Published at {wpad}", prox.Count > 0 ? "Proxy " + string.Join(", ", prox.Take(2)) : "wpad.dat had no PROXY entries", "unknown");
            if (prox.Count > 0) findings.Add(("proxy", "WPAD " + prox[0]));
        }
        else job.Result("WPAD", "Not published", "No automatic proxy in DNS", "pass");

        var sites = TlsSites.ToList();
        var extra = HostOf(target.Trim());
        if (extra != "" && !sites.Contains(extra)) sites.Insert(0, extra);
        var inspected = new List<string>();
        foreach (var host in sites)
        {
            job.Check();
            var ip = Diagnostics.Resolve(job, host, address.Ip);
            if (ip == null) { job.Result($"TLS {host}", "DNS failed", "", "unknown"); continue; }
            var info = Cloud.TlsProbe(iface, address.Ip, ip, host);
            if (info.ConnectMs == null) job.Result($"TLS {host}", "No connection", info.Error, "unknown");
            else if (!info.Ok && info.Issuer != "" && info.Error.Contains("not trusted"))
            {
                inspected.Add(info.Issuer);
                job.Result($"TLS {host}", "Inspected", $"Re-signed by {info.Issuer} (not trusted by this Pi)", "fail");
            }
            else if (!info.Ok) job.Result($"TLS {host}", "TLS failed", info.Error, "fail");
            else if (info.Issuer != "" && !IsPublicCa(info.Issuer))
            {
                inspected.Add(info.Issuer);
                job.Result($"TLS {host}", "Inspected", $"Signed by {info.Issuer}, not a public CA", "fail");
            }
            else job.Result($"TLS {host}", "Genuine", info.Issuer != "" ? info.Issuer : "certificate verified", "pass");
        }
        if (inspected.Count > 0) findings.Add(("tls", inspected[0]));

        string First(string kind) => findings.First(f => f.Kind == kind).Detail;
        if (findings.Any(f => f.Kind == "portal"))
            job.Result("Verdict: captive portal", "Sign-in page in the way", $"{First("portal")}: devices must accept it before they get internet", "fail");
        if (findings.Any(f => f.Kind == "tls"))
            job.Result("Verdict: TLS inspection", $"By {First("tls")}", "HTTPS is decrypted and re-signed. Pinned apps (Teams, Meraki, updates) may break.", "fail");
        if (findings.Any(f => f.Kind == "proxy"))
            job.Result("Verdict: proxy", "Web traffic is proxied", First("proxy"), "unknown");
        if (findings.Count == 0) job.Result("Verdict", "Direct internet", "No portal, proxy or TLS inspection detected", "pass");
        LeadWithVerdicts(job);
    }

    // --- Egress (outbound) port filtering -------------------------------------------------
    public const string PortQuiz = "portquiz.net";
    public static readonly int[] EgressDefault = { 21, 22, 23, 25, 53, 80, 110, 143, 443, 445, 465, 587, 993, 995, 1194, 1433, 1723, 3306, 3389, 5060, 5222, 7734, 8080, 8443, 8883 };
    public const int EgressMax = 128;

    /// <summary>"22,443,8000-8010" to sorted unique ports, or null if it isn't a port list.</summary>
    public static List<int>? ParsePorts(string text)
    {
        var ports = new SortedSet<int>();
        foreach (var part in Regex.Split(text.Trim(), @"[,\s]+"))
        {
            if (part == "") continue;
            var m = Regex.Match(part, @"^(\d{1,5})(?:-(\d{1,5}))?$");
            if (!m.Success) return null;
            int a = int.Parse(m.Groups[1].Value), b = m.Groups[2].Success ? int.Parse(m.Groups[2].Value) : a;
            if (!(a > 0 && a <= b && b < 65536)) return null;
            for (int p = a; p <= b && ports.Count <= EgressMax; p++) ports.Add(p);
            if (ports.Count > EgressMax) break;
        }
        return ports.Count == 0 ? null : ports.Take(EgressMax).ToList();
    }

    /// <summary>"" | "ports" | "host" | "host ports" | "host:port" to (host, ports).</summary>
    public static (string Host, List<int> Ports) ParseEgressTarget(string text)
    {
        text = text.Trim();
        if (text == "") return (PortQuiz, EgressDefault.ToList());
        var ports = ParsePorts(text);
        if (ports != null) return (PortQuiz, ports);
        int sp = text.IndexOf(' ');
        string host = sp < 0 ? text : text[..sp], rest = sp < 0 ? "" : text[(sp + 1)..];
        if (rest == "" && Regex.IsMatch(host, @"^[^:\s]+:\d{1,5}$")) { rest = host[(host.IndexOf(':') + 1)..]; host = host[..host.IndexOf(':')]; }
        return (host, (rest.Trim() != "" ? ParsePorts(rest) : null) ?? EgressDefault.ToList());
    }

    public static void Egress(DiagJob job, string iface, string target)
    {
        var address = Diagnostics.Context(job, iface);
        if (address == null) return;
        var (host, ports) = ParseEgressTarget(target);
        bool quiz = host == PortQuiz;
        var ip = Cloud.Lookup(job, host, address.Ip);
        if (ip == null) { job.Result("Test server", "Not resolved", host, "fail"); return; }
        job.Result("Test server", host, $"{ip} · {ports.Count} TCP ports", "pass");
        var request = quiz ? Encoding.ASCII.GetBytes($"GET / HTTP/1.0\r\nHost: {host}\r\n\r\n") : null;

        var probes = new ConcurrentDictionary<int, TcpResult>();
        Parallel.ForEach(ports, new ParallelOptions { MaxDegreeOfParallelism = 16 }, port =>
        {
            probes[port] = job.Cancel ? new TcpResult("cancelled", null, Array.Empty<byte>(), "") : TcpProbe(iface, address.Ip, ip, port, 3.0, request, quiz ? 600 : 0);
        });
        job.Check();

        var opened = new List<string>(); var blocked = new List<string>(); var odd = new List<string>();
        foreach (var port in ports)
        {
            var r = probes[port];
            var tag = $"{port} {TcpPortScan.Services.GetValueOrDefault(port, "")}".Trim();
            if (r.State == "open")
            {
                var reply = Encoding.ASCII.GetString(r.Reply).ToLowerInvariant();
                if (quiz && reply != "" && !reply.Contains("port test") && !reply.Contains("portquiz"))
                {
                    odd.Add(tag);
                    job.Emit($"{tag}: connected, but another device answered", T.WARN);
                }
                else { opened.Add(tag); job.Emit($"{tag}: open ({r.Ms:0} ms)", T.GOOD); }
            }
            else
            {
                blocked.Add(tag);
                var how = r.State switch { "refused" => "reset (rejected)", "timeout" => "no answer (dropped)", _ => r.Error != "" ? r.Error : r.State };
                job.Emit($"{tag}: blocked, {how}", T.BAD);
            }
        }

        if (quiz && opened.Count == 0 && odd.Count == 0)
            job.Result("Verdict", "Test server unreachable", $"No port reached {host}. Internet may be down, or the server is; try \"host ports\" for your own.", "fail");
        else
        {
            var summary = $"{opened.Count} open · {blocked.Count} blocked" + (odd.Count > 0 ? $" · {odd.Count} intercepted" : "");
            job.Result("Verdict", summary, $"Outbound TCP from {address.Ip} to {host}", blocked.Count == 0 && odd.Count == 0 ? "pass" : "unknown");
        }
        if (blocked.Count > 0) job.Result("Blocked", string.Join(", ", blocked.Take(12)) + (blocked.Count > 12 ? " …" : ""), "Reset = firewall rejects; no answer = firewall drops", "fail");
        if (odd.Count > 0) job.Result("Intercepted", string.Join(", ", odd.Take(12)), "A firewall, proxy or ISP answered instead of the test server", "unknown");
        if (opened.Count > 0) job.Result("Open", string.Join(", ", opened.Take(16)) + (opened.Count > 16 ? " …" : ""), "", "pass");
    }
}
