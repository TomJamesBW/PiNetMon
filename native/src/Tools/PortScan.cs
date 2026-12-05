using System.Diagnostics;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;
using System.Text.RegularExpressions;

namespace PiNetMon.Tools;

public sealed class OpenPort
{
    public string Service = "", Banner = "";
    public List<string> Tls = new();
}

/// <summary>TCP connect port scanner (no nmap needed) with banner grabbing and TLS certificate info (portscan.py).</summary>
public sealed class TcpPortScan
{
    public static readonly Dictionary<int, string> Services = new()
    {
        [20] = "ftp-data", [21] = "ftp", [22] = "ssh", [23] = "telnet", [25] = "smtp", [53] = "dns", [67] = "dhcp", [69] = "tftp", [80] = "http", [88] = "kerberos",
        [102] = "s7comm", [110] = "pop3", [111] = "rpcbind", [119] = "nntp", [123] = "ntp", [135] = "msrpc", [137] = "netbios-ns", [139] = "netbios-ssn", [143] = "imap",
        [161] = "snmp", [179] = "bgp", [389] = "ldap", [443] = "https", [445] = "smb", [464] = "kpasswd", [465] = "smtps", [500] = "isakmp", [502] = "modbus",
        [513] = "rlogin", [514] = "syslog", [515] = "lpd", [548] = "afp", [554] = "rtsp", [587] = "submission", [593] = "rpc-http", [623] = "ipmi", [631] = "ipp",
        [636] = "ldaps", [873] = "rsync", [902] = "vmware", [990] = "ftps", [993] = "imaps", [995] = "pop3s", [1080] = "socks", [1194] = "openvpn", [1433] = "mssql",
        [1521] = "oracle", [1723] = "pptp", [1883] = "mqtt", [1900] = "upnp", [2049] = "nfs", [2082] = "cpanel", [2222] = "ssh-alt", [2375] = "docker",
        [2376] = "docker-tls", [3000] = "http-dev", [3128] = "squid", [3268] = "ldap-gc", [3269] = "ldaps-gc", [3306] = "mysql", [3389] = "rdp", [3478] = "stun",
        [4433] = "https-alt", [4443] = "https-alt", [4500] = "ipsec-nat", [4786] = "cisco-smi", [5000] = "upnp/http", [5001] = "synology", [5060] = "sip",
        [5061] = "sips", [5222] = "xmpp", [5353] = "mdns", [5432] = "postgres", [5555] = "adb", [5601] = "kibana", [5900] = "vnc", [5985] = "winrm",
        [5986] = "winrm-tls", [6379] = "redis", [6443] = "kube-api", [6667] = "irc", [7000] = "afs", [7070] = "rtsp-alt", [7443] = "https-alt", [8000] = "http-alt",
        [8008] = "http-alt", [8080] = "http-proxy", [8081] = "http-alt", [8088] = "http-alt", [8291] = "mikrotik", [8443] = "https-alt", [8880] = "http-alt",
        [8888] = "http-alt", [9000] = "http-alt", [9090] = "http-alt", [9100] = "jetdirect", [9200] = "elasticsearch", [9443] = "https-alt", [10000] = "webmin",
        [11211] = "memcached", [27017] = "mongodb", [37777] = "dahua-dvr", [47808] = "bacnet", [49152] = "upnp", [50000] = "sap", [62078] = "iphone-sync",
    };
    public static readonly List<int> Common = Services.Keys.OrderBy(x => x).ToList();
    static readonly HashSet<int> TlsPorts = new() { 443, 465, 636, 990, 993, 995, 2376, 3269, 4433, 4443, 5001, 5061, 5986, 6443, 7443, 8443, 9443, 10000 };
    static readonly HashSet<int> HttpPorts = new() { 80, 3000, 5000, 7070, 8000, 8008, 8080, 8081, 8088, 8880, 8888, 9000, 9090, 9200, 5601 };
    public static readonly (string Name, (int, int)? Range, bool Custom)[] PortSets = { ("Common", null, false), ("1–1024", (1, 1024), false), ("All", (1, 65535), false), ("Custom", null, true) };

    static Dictionary<int, string>? etcServices;

    public static string Service(int port)
    {
        if (Services.TryGetValue(port, out var s)) return s;
        if (etcServices == null)
        {
            etcServices = new();
            try
            {
                foreach (var line in File.ReadLines("/etc/services"))
                {
                    var m = Regex.Match(line, @"^(\S+)\s+(\d+)/tcp");
                    if (m.Success) etcServices.TryAdd(int.Parse(m.Groups[2].Value), m.Groups[1].Value);
                }
            }
            catch { }
        }
        return etcServices.GetValueOrDefault(port, "");
    }

    static int Port(string s) => int.TryParse(s, out var v) ? v : throw new FormatException($"invalid port '{s}'");

    public static List<int> ParsePorts(string spec, int limit = 65535)
    {
        var outp = new HashSet<int>();
        foreach (var part in Regex.Split(spec.Trim(), @"[,\s]+"))
        {
            if (part == "") continue;
            if (part.Contains('-'))
            {
                var ab = part.Split('-', 2);
                int a = Port(ab[0]), b = Port(ab[1]);
                if (a > b) (a, b) = (b, a);
                // Clamp before expanding: "1-2000000000" must not build a two-billion-entry set.
                for (int p = Math.Max(a, 1); p <= Math.Min(b, limit); p++) outp.Add(p);
            }
            else outp.Add(Port(part));
        }
        var ports = outp.Where(p => p >= 1 && p <= limit).OrderBy(p => p).ToList();
        if (ports.Count == 0) throw new FormatException("no valid ports");
        return ports;
    }

    public static string CleanBanner(byte[] b)
    {
        var t = System.Text.Encoding.UTF8.GetString(b);
        t = new string(t.Select(c => char.IsControl(c) ? ' ' : c).ToArray());
        t = Regex.Replace(t, @"\s+", " ").Trim();
        return t[..Math.Min(90, t.Length)];
    }

    /// <summary>'k v' lines describing the TLS certificate (no verification).</summary>
    public static List<string> CertInfo(string host, int port, int timeoutMs = 3000)
    {
        X509Certificate2? cert = null;
        string ver;
        try
        {
            using var tcp = new TcpClient();
            if (!tcp.ConnectAsync(host, port).Wait(timeoutMs)) return new() { "TLS: TimeoutError" };
            using var ssl = new SslStream(tcp.GetStream(), false, (_, c, _, _) => { if (c != null) cert = new X509Certificate2(c); return true; });
            var opts = new SslClientAuthenticationOptions { TargetHost = IPAddress.TryParse(host, out _) ? "" : host, EnabledSslProtocols = SslProtocols.None };
            if (!ssl.AuthenticateAsClientAsync(opts).Wait(timeoutMs)) return new() { "TLS: TimeoutError" };
            ver = ssl.SslProtocol switch { SslProtocols.Tls13 => "TLSv1.3", SslProtocols.Tls12 => "TLSv1.2", var p => p.ToString() };
        }
        catch (Exception e) { return new() { $"TLS: {(e.InnerException ?? e).GetType().Name.Replace("Exception", "Error")}" }; }
        var info = new List<string> { $"TLS {ver}" };
        if (cert == null) return info;
        var cn = cert.GetNameInfo(X509NameType.SimpleName, false);
        info.Add("CN " + (cn != "" ? cn : cert.Subject));
        var issuerO = Regex.Match(cert.Issuer, @"(?:^|,\s*)O=(""[^""]+""|[^,]+)");
        info.Add("issuer " + (issuerO.Success ? issuerO.Groups[1].Value.Trim('"') : cert.GetNameInfo(X509NameType.SimpleName, true)));
        var exp = cert.NotAfter.ToUniversalTime();
        int days = (int)Math.Floor((exp - DateTime.UtcNow).TotalDays);
        info.Add($"expires {exp.ToLocalTime():yyyy-MM-dd}" + (days < 0 ? $" (EXPIRED {-days}d ago)" : $" ({days}d)"));
        var san = cert.Extensions["2.5.29.17"];
        if (san != null)
        {
            var text = san.Format(false);
            var names = Regex.Matches(text, @"DNS(?: Name)?[:=]\s*([^,\s]+)").Select(m => m.Groups[1].Value).ToList();
            if (names.Count > 0) info.Add("SAN " + string.Join(", ", names.Take(3)) + (names.Count > 3 ? " …" : ""));
        }
        return info;
    }

    public readonly string Host;
    public readonly List<int> Ports;
    readonly int timeoutMs, concurrency;
    readonly bool banners;
    public string? Ip, Error;
    public readonly SortedDictionary<int, OpenPort> Open = new();
    public int Closed, Filtered, DoneCount;
    public volatile bool Cancel, Finished;
    public volatile string Phase = "resolving";
    public readonly Stopwatch Clock = Stopwatch.StartNew();
    public double Elapsed;
    public volatile int Version;

    public TcpPortScan(string host, List<int> ports, double timeout = 0.8, int concurrency = 256, bool banners = true)
    {
        Host = host; Ports = ports; timeoutMs = (int)(timeout * 1000); this.concurrency = concurrency; this.banners = banners;
    }

    public void Stop() => Cancel = true;
    public void Start() => new Thread(Run) { IsBackground = true, Name = "portscan" }.Start();

    public Dictionary<int, OpenPort> OpenCopy() { lock (Open) return new(Open); }

    void Run()
    {
        try
        {
            var addrs = Dns.GetHostAddresses(Host);
            Ip = addrs.OrderBy(a => a.AddressFamily != AddressFamily.InterNetwork).First().ToString();
        }
        catch (Exception e) { Error = $"cannot resolve {Host}: {e.Message}"; Finished = true; Version++; return; }
        Phase = "scanning"; Version++;
        try
        {
            Scan().GetAwaiter().GetResult();
            bool any; lock (Open) any = Open.Count > 0;
            if (banners && any && !Cancel) { Phase = "banners"; Version++; GrabAll().GetAwaiter().GetResult(); }
        }
        catch (Exception e) { Error = e.Message; }
        Elapsed = Clock.Elapsed.TotalSeconds;
        Phase = Cancel ? "cancelled" : "done";
        Finished = true;
        Version++;
    }

    async Task Probe(SemaphoreSlim sem, IPAddress ip, int port)
    {
        await sem.WaitAsync();
        try
        {
            if (Cancel) return;
            using var s = new Socket(ip.AddressFamily, SocketType.Stream, ProtocolType.Tcp);
            using var cts = new CancellationTokenSource(timeoutMs);
            try
            {
                await s.ConnectAsync(ip, port, cts.Token);
                lock (Open) Open[port] = new OpenPort { Service = Service(port) };
                Version++;
            }
            catch (SocketException e) when (e.SocketErrorCode == SocketError.ConnectionRefused) { Interlocked.Increment(ref Closed); }
            catch (Exception) { Interlocked.Increment(ref Filtered); }
        }
        finally { Interlocked.Increment(ref DoneCount); sem.Release(); }
    }

    async Task Scan()
    {
        var sem = new SemaphoreSlim(concurrency);
        var ip = IPAddress.Parse(Ip!);
        // Schedule in chunks so a 65535-port scan doesn't create every task up front.
        for (int i = 0; i < Ports.Count; i += 2048)
        {
            if (Cancel) break;
            await Task.WhenAll(Ports.Skip(i).Take(2048).Select(p => Probe(sem, ip, p)));
        }
    }

    async Task Grab(int port)
    {
        OpenPort info; lock (Open) info = Open[port];
        try
        {
            using var tcp = new TcpClient();
            using var cts = new CancellationTokenSource(2000);
            await tcp.ConnectAsync(IPAddress.Parse(Ip!), port, cts.Token);
            var st = tcp.GetStream();
            if (HttpPorts.Contains(port))
                await st.WriteAsync(System.Text.Encoding.ASCII.GetBytes($"HEAD / HTTP/1.0\r\nHost: {Host}\r\nUser-Agent: netmon\r\n\r\n"));
            var buf = new byte[512];
            using var rcts = new CancellationTokenSource(2500);
            int n = await st.ReadAsync(buf, rcts.Token);
            var data = buf[..n];
            if (n >= 5 && System.Text.Encoding.ASCII.GetString(data, 0, 5) == "HTTP/")
            {
                var lines = System.Text.Encoding.Latin1.GetString(data).Split("\r\n");
                var srv = lines.FirstOrDefault(l => l.ToLowerInvariant().StartsWith("server:"))?.Split(':', 2)[1].Trim() ?? "";
                info.Banner = (lines[0].Length > 9 ? lines[0][9..].Trim() : lines[0]) + (srv != "" ? $" · {srv}" : "");
            }
            else if (n > 0) info.Banner = CleanBanner(data);
        }
        catch { }
        if (TlsPorts.Contains(port))
        {
            var h = IPAddress.TryParse(Host, out _) ? Ip! : Host;
            info.Tls = await Task.Run(() => CertInfo(h, port));
        }
        Version++;
    }

    async Task GrabAll()
    {
        List<int> ports; lock (Open) ports = Open.Keys.Take(64).ToList();
        await Task.WhenAll(ports.Select(Grab));
    }
}
