using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Tools;

/// <summary>HTTP clients whose sockets are bound to one interface (SO_BINDTODEVICE) and prefer IPv4.</summary>
public static class BoundHttp
{
    public static SocketsHttpHandler Handler(string? iface, int timeoutS = 10, int maxConns = 1) => new()
    {
        MaxConnectionsPerServer = maxConns,
        PooledConnectionLifetime = TimeSpan.FromMinutes(5),
        ConnectTimeout = TimeSpan.FromSeconds(timeoutS),
        AutomaticDecompression = DecompressionMethods.None,
        ConnectCallback = async (ctx, ct) =>
        {
            var addrs = await Dns.GetHostAddressesAsync(ctx.DnsEndPoint.Host, ct);
            Exception? err = null;
            foreach (var a in addrs.OrderBy(a => a.AddressFamily != AddressFamily.InterNetwork))
            {
                var s = new Socket(a.AddressFamily, SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
                try
                {
                    if (!string.IsNullOrEmpty(iface))
                        try { s.SetRawSocketOption(1, 25, System.Text.Encoding.ASCII.GetBytes(iface + "\0")); } catch { }
                    await s.ConnectAsync(new IPEndPoint(a, ctx.DnsEndPoint.Port), ct);
                    return new NetworkStream(s, true);
                }
                catch (Exception e) { err = e; s.Dispose(); }
            }
            throw err ?? new IOException("connect failed");
        },
    };

    public static HttpClient Client(string? iface, int timeoutS = 10, int maxConns = 1)
    {
        var c = new HttpClient(Handler(iface, timeoutS, maxConns)) { Timeout = TimeSpan.FromSeconds(timeoutS * 3) };
        c.DefaultRequestHeaders.UserAgent.ParseAdd($"netmon/{App.Version}");
        c.DefaultRequestHeaders.Referrer = new Uri("https://speed.cloudflare.com/");
        return c;
    }
}

/// <summary>Public (external) IP and ISP via Cloudflare's speed-test metadata (best effort).</summary>
public static class PublicIp
{
    public sealed record Info(string Ip, int? Asn, string Isp, string City, string Country, string Colo);

    public static Info? ParseMeta(string text)
    {
        JsonNode? d;
        try { d = JsonNode.Parse(text); } catch { return null; }
        if (d is not JsonObject o || N.S(o, "clientIp") == "") return null;
        var colo = o["colo"] is JsonObject co ? N.S(co, "iata") : N.S(o, "colo");
        int? asn = int.TryParse(N.S(o, "asn"), out var a) ? a : null;
        return new Info(N.S(o, "clientIp"), asn, N.S(o, "asOrganization"), N.S(o, "city"), N.S(o, "country"), colo);
    }

    public static string IspText(Info? i)
    {
        if (i == null) return "";
        if (i.Isp != "" && i.Asn != null) return $"{i.Isp} (AS{i.Asn})";
        return i.Isp != "" ? i.Isp : i.Asn != null ? $"AS{i.Asn}" : "";
    }

    public static string PlaceText(Info? i) => i == null ? "" : string.Join(", ", new[] { i.City, i.Country }.Where(x => x != ""));

    public static (Info?, string Raw) Lookup(HttpClient c, CancellationToken ct = default, string host = "https://speed.cloudflare.com")
    {
        string raw = "";
        try
        {
            var resp = c.GetAsync(host + "/meta", ct).GetAwaiter().GetResult();
            raw = resp.Content.ReadAsStringAsync(ct).GetAwaiter().GetResult();
            var info = resp.IsSuccessStatusCode ? ParseMeta(raw) : null;
            if (info != null) return (info, raw);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; }
        catch (Exception e) { raw = $"meta lookup failed: {e.Message}"; }
        try
        {
            var text = c.GetStringAsync(host + "/cdn-cgi/trace", ct).GetAwaiter().GetResult();
            var kv = text.Split('\n').Where(l => l.Contains('=')).Select(l => l.Split('=', 2)).ToDictionary(p => p[0], p => p[1]);
            if (kv.TryGetValue("ip", out var ip) && ip != "")
                return (new Info(ip, null, "", "", kv.GetValueOrDefault("loc", ""), kv.GetValueOrDefault("colo", "")), raw + "\n" + text);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; }
        catch (Exception e) { raw += $"\ntrace lookup failed: {e.Message}"; }
        return (null, raw);
    }
}

public abstract class SpeedTask
{
    public string? Iface;
    public volatile bool Cancel, Done;
    public volatile int Version;
    public volatile string Phase = "init";     // ping | down | up | done | error | cancelled
    public double? Ping, Jitter, Down, Up, Live;
    public double Progress;
    public readonly Lines Lines = new();
    public readonly List<string> RawLines = new();
    public string? Error;
    public string Server = "", PublicIpAddr = "", Isp = "", Place = "";

    // Stop cancels this token, which aborts any network call in progress (a flag alone only
    // took effect between calls, so a test could not be stopped mid-transfer).
    readonly CancellationTokenSource cts = new();
    protected CancellationToken Ct => cts.Token;

    protected SpeedTask(string? iface) { Iface = iface; }
    public void Emit(string t, Rgb? c = null) { Lines.Add(t, c); Bump(); }
    public void Bump() => Version++;
    public virtual void Stop()
    {
        Cancel = true;
        try { cts.Cancel(); } catch (ObjectDisposedException) { }
    }
    protected void Raw(string s) { lock (RawLines) RawLines.Add(s); }

    public void Start() => new Thread(Run) { IsBackground = true, Name = "speed" }.Start();

    void Run()
    {
        try { Execute(); }
        catch (Exception) when (Cancel) { }   // stopped by the user: not an error
        catch (Exception e) { Error = e.InnerException?.Message ?? e.Message; Emit($"Error: {Error}", T.BAD); }
        finally
        {
            if (Cancel && Error == null) Emit("Stopped", T.WARN);
            Done = true; Live = null;
            Phase = Error != null ? "error" : Cancel ? "cancelled" : "done";
            Bump();
        }
    }

    protected abstract void Execute();
}

/// <summary>Built-in test against speed.cloudflare.com: latency, then 4-stream download and upload.</summary>
public sealed class CloudflareTask : SpeedTask
{
    // PINETMON_SPEED_HOST points the test at another server (used by --selftest).
    readonly string Host = Environment.GetEnvironmentVariable("PINETMON_SPEED_HOST") ?? "https://speed.cloudflare.com";
    readonly int duration, streams;

    public CloudflareTask(string? iface, int duration = 10, int streams = 4) : base(iface) { this.duration = duration; this.streams = streams; }

    protected override void Execute()
    {
        Phase = "ping"; Bump();
        using var c = BoundHttp.Client(Iface);
        var trace = c.GetStringAsync(Host + "/cdn-cgi/trace", Ct).GetAwaiter().GetResult();
        var info = trace.Split('\n').Where(l => l.Contains('=')).Select(l => l.Split('=', 2)).ToDictionary(p => p[0], p => p[1].Trim());
        Raw(JsonSerializer.Serialize(new { trace = info }));
        Server = $"Cloudflare {info.GetValueOrDefault("colo", "?")}";
        Emit($"Server: {Server}  ({info.GetValueOrDefault("loc", "?")})", T.HEAD);
        PublicIpAddr = info.GetValueOrDefault("ip", "");
        var (meta, metaRaw) = PublicIp.Lookup(c, Ct, Host);
        Raw(JsonSerializer.Serialize(new { meta = metaRaw }));
        if (meta != null)
        {
            PublicIpAddr = meta.Ip != "" ? meta.Ip : PublicIpAddr;
            Isp = PublicIp.IspText(meta);
            Place = PublicIp.PlaceText(meta);
        }
        Emit($"Public IP: {(PublicIpAddr == "" ? "?" : PublicIpAddr)}", T.DIM);
        if (Isp != "") Emit($"ISP: {Isp}" + (Place != "" ? $"  ·  {Place}" : ""), T.DIM);
        var rtts = new List<double>();
        const int n = 12;
        for (int i = 0; i < n; i++)
        {
            if (Cancel) return;
            var sw = Stopwatch.StartNew();
            var r = c.GetAsync(Host + "/__down?bytes=0", Ct).GetAwaiter().GetResult();
            r.Content.ReadAsByteArrayAsync(Ct).GetAwaiter().GetResult();
            double dt = sw.Elapsed.TotalMilliseconds;
            if (r.Headers.TryGetValues("Server-Timing", out var st))
            {
                var m = Regex.Match(string.Join(",", st), @"dur=([\d.]+)");
                if (m.Success) dt -= N.ParseD(m.Groups[1].Value) ?? 0;
            }
            dt = Math.Max(0.1, dt);
            Raw(JsonSerializer.Serialize(new { latency_ms = dt }));
            rtts.Add(dt);
            Live = dt; Progress = (i + 1.0) / n; Bump();
        }
        rtts.RemoveAt(0);
        var sorted = rtts.OrderBy(x => x).ToList();
        Ping = sorted.Count % 2 == 1 ? sorted[sorted.Count / 2] : (sorted[sorted.Count / 2 - 1] + sorted[sorted.Count / 2]) / 2;
        Jitter = rtts.Zip(rtts.Skip(1), (a, b) => Math.Abs(a - b)).Average();
        Emit($"Ping {Ping:0.0} ms  jitter {Jitter:0.0} ms");
        foreach (var phase in new[] { "down", "up" })
        {
            if (Cancel) return;
            Phase = phase; Progress = 0;
            double val = Transfer(phase == "up");
            if (Cancel) return;
            if (phase == "down") Down = val; else Up = val;
            Emit($"{(phase == "down" ? "Download" : "Upload")} {val:0.0} Mbps", T.GOOD);
        }
    }

    sealed class UploadContent : HttpContent
    {
        readonly long size; readonly Func<bool> stop; readonly Action<int> counted; readonly byte[] payload;
        public UploadContent(long size, byte[] payload, Func<bool> stop, Action<int> counted)
        { this.size = size; this.payload = payload; this.stop = stop; this.counted = counted; Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream"); }
        protected override async Task SerializeToStreamAsync(Stream stream, TransportContext? context)
        {
            long sent = 0;
            while (sent < size)
            {
                if (stop()) throw new OperationCanceledException();
                int k = (int)Math.Min(payload.Length, size - sent);
                await stream.WriteAsync(payload.AsMemory(0, k));
                sent += k; counted(k);
            }
        }
        protected override bool TryComputeLength(out long length) { length = size; return true; }
    }

    double Transfer(bool upload)
    {
        var total = new long[streams];
        var start = Stopwatch.StartNew();
        double stopAt = duration;
        var payload = new byte[65536];
        Random.Shared.NextBytes(payload);
        long size = upload ? 10_000_000 : 25_000_000;
        var errors = new List<Exception>();
        bool Over() => Cancel || start.Elapsed.TotalSeconds >= stopAt;
        var threads = Enumerable.Range(0, streams).Select(i => new Thread(() =>
        {
            while (!Over())
            {
                try
                {
                    using var c = BoundHttp.Client(Iface, 10);
                    while (!Over())
                    {
                        if (upload)
                        {
                            var content = new UploadContent(size, payload, Over, k => Interlocked.Add(ref total[i], k));
                            c.PostAsync(Host + "/__up", content, Ct).GetAwaiter().GetResult().Content.ReadAsByteArrayAsync(Ct).GetAwaiter().GetResult();
                        }
                        else
                        {
                            using var resp = c.GetAsync(Host + $"/__down?bytes={size}", HttpCompletionOption.ResponseHeadersRead, Ct).GetAwaiter().GetResult();
                            using var s = resp.Content.ReadAsStream(Ct);
                            var buf = new byte[65536];
                            while (true)
                            {
                                if (Over()) return;
                                int n = s.ReadAsync(buf, Ct).AsTask().GetAwaiter().GetResult();
                                if (n <= 0) break;
                                Interlocked.Add(ref total[i], n);
                            }
                        }
                    }
                }
                catch (Exception e)
                {
                    if (Over()) return;
                    lock (errors) { errors.Add(e); if (errors.Count > 8) return; }
                    Thread.Sleep(300);
                }
            }
        }) { IsBackground = true }).ToList();
        threads.ForEach(t => t.Start());
        const double warm = 1.5;
        (long B, double T)? baseline = null;
        long lastB = 0; double lastT = 0; double? ema = null;
        while (threads.Any(t => t.IsAlive))
        {
            Thread.Sleep(250);
            double now = start.Elapsed.TotalSeconds;
            long b = total.Sum();
            double inst = (b - lastB) * 8 / Math.Max(1e-3, now - lastT) / 1e6;
            lastB = b; lastT = now;
            ema = ema == null ? inst : ema * 0.6 + inst * 0.4;
            Raw(JsonSerializer.Serialize(new { phase = upload ? "upload" : "download", elapsed_s = now, bytes = b, mbps = ema }));
            Live = ema;
            Progress = Math.Min(1.0, now / duration);
            if (baseline == null && now >= warm) baseline = (b, now);
            Bump();
        }
        double end = start.Elapsed.TotalSeconds;
        long tot = total.Sum();
        if (tot == 0 && errors.Count > 0) throw errors[^1];
        if (baseline is { } bs && end - bs.T > 0.5) return (tot - bs.B) * 8 / (end - bs.T) / 1e6;
        return tot * 8 / Math.Max(1e-3, end) / 1e6;
    }
}

public sealed class OoklaTask : SpeedTask
{
    static bool? available;
    N.Job? proc;
    public OoklaTask(string? iface) : base(iface) { }

    public static bool OoklaAvailable()
    {
        if (available == null)
        {
            available = false;
            if (N.Have("speedtest")) { var (_, o) = N.Sh(new[] { "speedtest", "--version" }, 5); available = o.Contains("Ookla"); }
        }
        return available.Value;
    }

    public override void Stop() { base.Stop(); proc?.Stop(N.SIGTERM); }

    protected override void Execute()
    {
        var cmd = new List<string> { "speedtest", "--accept-license", "--accept-gdpr", "-f", "jsonl", "-p", "yes" };
        if (Iface != null) { cmd.Add("-I"); cmd.Add(Iface); }
        proc = new N.Job(cmd);
        Phase = "ping";
        double Mb(double bw) => bw * 8 / 1e6;
        int idx = 0;
        while (true)
        {
            var fresh = proc.Lines.From(idx);
            idx += fresh.Count;
            foreach (var (line, _) in fresh)
            {
                Raw(line);
                JsonNode? j = null;
                try { j = JsonNode.Parse(line); } catch { }
                if (j == null) { if (line.Trim() != "") Emit(line.Trim(), T.DIM); continue; }
                var t = N.S(j, "type");
                if (t == "testStart")
                {
                    var s = j["server"];
                    Server = $"{N.S(s, "name", "?")} ({N.S(s, "location")})";
                    Emit($"Server: {Server}", T.HEAD);
                    Isp = N.S(j, "isp");
                    PublicIpAddr = N.S(j["interface"], "externalIp");
                    if (PublicIpAddr != "") Emit($"Public IP: {PublicIpAddr}", T.DIM);
                    Emit($"ISP: {(Isp == "" ? "?" : Isp)}", T.DIM);
                }
                else if (t == "ping") { Phase = "ping"; Live = j["ping"]?["latency"]?.GetValue<double>(); Progress = j["ping"]?["progress"]?.GetValue<double>() ?? 0; }
                else if (t is "download" or "upload")
                {
                    Phase = t == "download" ? "down" : "up";
                    Live = Mb(j[t]?["bandwidth"]?.GetValue<double>() ?? 0);
                    Progress = j[t]?["progress"]?.GetValue<double>() ?? 0;
                }
                else if (t == "result")
                {
                    Ping = j["ping"]?["latency"]?.GetValue<double>(); Jitter = j["ping"]?["jitter"]?.GetValue<double>();
                    Down = Mb(j["download"]?["bandwidth"]?.GetValue<double>() ?? 0); Up = Mb(j["upload"]?["bandwidth"]?.GetValue<double>() ?? 0);
                    Emit($"Ping {Ping:0.0} ms  jitter {Jitter:0.0} ms");
                    Emit($"Download {Down:0.0} Mbps", T.GOOD);
                    Emit($"Upload {Up:0.0} Mbps", T.GOOD);
                    if (j["packetLoss"] is JsonValue pl) Emit($"Packet loss {pl.GetValue<double>():0.0}%");
                    var ext = N.S(j["interface"], "externalIp");
                    if (ext != "" && ext != PublicIpAddr) { PublicIpAddr = ext; Emit($"Public IP: {ext}", T.DIM); }
                    if (Isp == "") Isp = N.S(j, "isp");
                    var url = N.S(j["result"], "url");
                    if (url != "") Emit(url, T.DIM);
                }
                else if (t is "log" or "error") Emit(N.S(j, "message") is var m && m != "" ? m : N.S(j, "error") is var e2 && e2 != "" ? e2 : j.ToJsonString(), T.WARN);
                Bump();
            }
            if (!proc.Running && idx >= proc.Lines.Count) break;
            Thread.Sleep(50);
        }
        if (proc.Rc is int rc && rc != 0 && Down == null && !Cancel) Error = $"speedtest exited {rc}";
    }
}

public sealed class IperfTask : SpeedTask
{
    static readonly Regex Re = new(@"\[\s*(\w+)\]\s+([\d.]+)-([\d.]+)\s+sec\s+[\d.]+\s+[KMGT]?Bytes\s+([\d.]+)\s+([KMGT]?)bits/sec(.*)$");
    static readonly Dictionary<string, double> Scale = new() { [""] = 1e-6, ["K"] = 1e-3, ["M"] = 1, ["G"] = 1e3, ["T"] = 1e6 };
    readonly string host; readonly int port, duration;
    N.Job? proc;

    public IperfTask(string host, int port = 5201, int duration = 10, string? iface = null) : base(iface)
    {
        this.host = host; this.port = port; this.duration = duration;
        Server = $"{host}:{port}";
    }

    public sealed record Line(string Id, double T0, double T1, double Mbps, string Kind);

    public static Line? ParseLine(string line)
    {
        var m = Re.Match(line);
        if (!m.Success) return null;
        double mbps = double.Parse(m.Groups[4].Value, System.Globalization.CultureInfo.InvariantCulture) * Scale[m.Groups[5].Value];
        var tail = m.Groups[6].Value;
        var kind = tail.Contains("sender") ? "sender" : tail.Contains("receiver") ? "receiver" : "interval";
        return new Line(m.Groups[1].Value, N.ParseD(m.Groups[2].Value) ?? 0, N.ParseD(m.Groups[3].Value) ?? 0, mbps, kind);
    }

    public override void Stop() { base.Stop(); proc?.Stop(N.SIGTERM); }

    (double?, string?) RunIperf(string phase)
    {
        Progress = 0; Live = null;
        var cmd = new List<string> { "iperf3", "-c", host, "-p", port.ToString(), "-t", duration.ToString(), "-f", "m", "--forceflush" };
        if (phase == "down") cmd.Add("-R");
        proc = new N.Job(cmd);
        double? result = null, sender = null; string? err = null;
        int idx = 0;
        while (true)
        {
            var fresh = proc.Lines.From(idx);
            idx += fresh.Count;
            foreach (var (line, _) in fresh)
            {
                Raw(line);
                var r = ParseLine(line);
                if (r == null) { if (line.ToLowerInvariant().Contains("error")) err = line.Trim(); continue; }
                if (r.Kind == "interval") { Live = r.Mbps; Progress = Math.Min(1.0, r.T1 / duration); }
                else if (r.Kind == "receiver") result = r.Mbps;
                else sender = r.Mbps;
                Bump();
            }
            if (!proc.Running && idx >= proc.Lines.Count) break;
            Thread.Sleep(50);
        }
        var val = result ?? sender;
        return (val, val != null ? null : err);
    }

    protected override void Execute()
    {
        if (!N.Have("iperf3")) throw new InvalidOperationException("iperf3 not installed");
        Phase = "ping";
        Emit($"iperf3 server {host}:{port}", T.HEAD);
        var (_, o) = N.Sh(new[] { "ping", "-n", "-c", "5", "-i", "0.2", "-W", "1", host }, 10);
        var m = Regex.Match(o, @"= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms");
        if (m.Success) { Ping = N.ParseD(m.Groups[2].Value); Jitter = N.ParseD(m.Groups[4].Value); Emit($"Ping {Ping:0.00} ms (mdev {Jitter:0.00})"); }
        else Emit("Ping: no reply (ICMP blocked?)", T.WARN);
        foreach (var phase in new[] { "down", "up" })
        {
            if (Cancel) return;
            Phase = phase;
            double? val = null; string? err = null;
            for (int attempt = 0; attempt < 3; attempt++)
            {
                if (Cancel) return;
                if (phase == "up" || attempt > 0) Thread.Sleep(1500);   // iperf3 server needs a moment between tests
                (val, err) = RunIperf(phase);
                if (val != null || err == null || !err.Contains("busy") && !err.Contains("control") && !err.Contains("connect")) break;
                Emit($"Server not ready, retrying ({attempt + 1})…", T.WARN);
            }
            if (val == null)
            {
                if (!Cancel) { Error = err ?? "iperf3 failed"; Emit(Error, T.BAD); }
                return;
            }
            if (phase == "down") Down = val; else Up = val;
            Emit($"{(phase == "down" ? "Download (server→Pi)" : "Upload (Pi→server)")} {val:0.0} Mbps", T.GOOD);
        }
    }
}
