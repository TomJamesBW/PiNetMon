using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class DnsResult
{
    public string? Status;
    public string Flags = "";
    public Dictionary<string, List<(string Name, string Ttl, string Type, string Data)>> Sections = new();
    public int? QTime;
    public string? Server;
    public string? Error;
    public int? AnswerCount;
    public string Raw = "";
    public double Elapsed;
    public int Rc;
    public List<(string Name, string Ttl, string Type, string Data)> Sec(string s) => Sections.TryGetValue(s, out var l) ? l : new();
    public object Plain() => new { status = Status, flags = Flags, sections = Sections.ToDictionary(k => k.Key, k => k.Value.Select(v => new[] { v.Name, v.Ttl, v.Type, v.Data })), qtime = QTime, server = Server, error = Error, answer_count = AnswerCount };
}

public static class DnsTool
{
    public static readonly string[] Types = { "A", "AAAA", "MX", "TXT", "NS", "CNAME", "SOA", "SRV", "PTR", "ANY" };
    static readonly Dictionary<int, string> RrNames = new()
    {
        [1] = "A", [2] = "NS", [5] = "CNAME", [6] = "SOA", [12] = "PTR", [13] = "HINFO", [15] = "MX", [16] = "TXT", [28] = "AAAA",
        [33] = "SRV", [43] = "DS", [46] = "RRSIG", [47] = "NSEC", [48] = "DNSKEY", [64] = "SVCB", [65] = "HTTPS", [257] = "CAA",
    };
    static readonly Dictionary<int, string> Rcodes = new() { [0] = "NOERROR", [1] = "FORMERR", [2] = "SERVFAIL", [3] = "NXDOMAIN", [4] = "NOTIMP", [5] = "REFUSED" };
    // DNS-over-HTTPS by IP, so it works even when DNS itself is broken or intercepted on port 53.
    static readonly (string Url, string Label)[] DohEndpoints = { ("https://1.1.1.1/dns-query", "1.1.1.1 DoH"), ("https://8.8.8.8/resolve", "8.8.8.8 DoH") };
    /// <summary>Documentation-only address (RFC 5737): any DNS reply from it means interception.</summary>
    public const string Canary = "198.51.100.53";

    public static DnsResult ParseDig(string output)
    {
        var res = new DnsResult { Raw = output };
        string? sect = null;
        foreach (var line in output.Split('\n'))
        {
            var s = line.Trim();
            if (s == "") continue;
            var m = Regex.Match(s, @"status: (\w+)");
            if (m.Success) { res.Status = m.Groups[1].Value; continue; }
            if (s.StartsWith(";; flags:"))
            {
                res.Flags = s[3..].Split(';')[0].Replace("flags:", "").Trim();
                m = Regex.Match(s, @"ANSWER: (\d+)");
                if (m.Success) res.AnswerCount = int.Parse(m.Groups[1].Value);
                continue;
            }
            m = Regex.Match(s, @"^;; (\w+) SECTION:");
            if (m.Success)
            {
                var v = m.Groups[1].Value;
                sect = char.ToUpperInvariant(v[0]) + v[1..].ToLowerInvariant();
                if (sect is "Question" or "Opt") sect = null;
                continue;
            }
            m = Regex.Match(s, @"^;; Query time: (\d+) msec");
            if (m.Success) { res.QTime = int.Parse(m.Groups[1].Value); continue; }
            m = Regex.Match(s, @"^;; SERVER: (\S+)");
            if (m.Success) { res.Server = m.Groups[1].Value.Split('#')[0]; continue; }
            if (s.Contains("timed out") || s.Contains("no servers could be reached") || s.Contains("couldn't get address"))
            {
                res.Error = s.TrimStart(';', ' ');
                continue;
            }
            if (s.StartsWith(';')) continue;
            if (sect != null)
            {
                var p = Regex.Split(s, @"\s+", RegexOptions.None);
                if (!res.Sections.TryGetValue(sect, out var list)) res.Sections[sect] = list = new();
                if (p.Length >= 5) list.Add((p[0], p[1], p[3], string.Join(' ', p.Skip(4))));
                else list.Add(("", "", "", s));
            }
        }
        return res;
    }

    static DnsResult ParseDoh(JsonNode js, string label)
    {
        int status = js["Status"]?.GetValue<int>() ?? -1;
        var res = new DnsResult
        {
            Status = Rcodes.GetValueOrDefault(status, $"rcode {status}"),
            Flags = string.Join(' ', new[] { ("tc", "TC"), ("rd", "RD"), ("ra", "RA"), ("ad", "AD") }.Where(f => js[f.Item2]?.GetValue<bool>() == true).Select(f => f.Item1)),
            Server = label, Raw = js.ToJsonString(),
        };
        foreach (var key in new[] { "Answer", "Authority" })
            if (js[key] is JsonArray arr)
                foreach (var rr in arr)
                {
                    if (!res.Sections.TryGetValue(key, out var list)) res.Sections[key] = list = new();
                    int t = rr?["type"]?.GetValue<int>() ?? 0;
                    list.Add((N.S(rr, "name"), rr?["TTL"]?.ToString() ?? "", RrNames.GetValueOrDefault(t, t.ToString()), N.S(rr, "data")));
                }
        res.AnswerCount = res.Sec("Answer").Count;
        return res;
    }

    public static string ReversePointer(string ip)
    {
        var a = IPAddress.Parse(ip);
        if (a.AddressFamily == AddressFamily.InterNetwork) return string.Join('.', ip.Split('.').Reverse()) + ".in-addr.arpa";
        var hex = string.Concat(a.GetAddressBytes().Select(b => b.ToString("x2")));
        return string.Join('.', hex.Reverse()) + ".ip6.arpa";
    }

    public static DnsResult DohQuery(string name, string typ, int timeout = 6)
    {
        bool ip = N.IsIp(name);
        var qname = ip ? ReversePointer(name) : name;
        var qtype = ip ? "PTR" : typ;
        string last = "";
        foreach (var (url, label) in DohEndpoints)
        {
            var sw = Stopwatch.StartNew();
            try
            {
                using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(timeout) };
                var req = new HttpRequestMessage(HttpMethod.Get, $"{url}?name={Uri.EscapeDataString(qname)}&type={qtype}");
                req.Headers.Add("accept", "application/dns-json");
                req.Headers.Add("User-Agent", "netmon");
                var body = http.Send(req).Content.ReadAsStringAsync().GetAwaiter().GetResult();
                var res = ParseDoh(JsonNode.Parse(body)!, label);
                res.QTime = (int)sw.ElapsedMilliseconds;
                return res;
            }
            catch (Exception e) { last = $"{e.GetType().Name}: {e.InnerException?.Message ?? e.Message}"; }
        }
        return new DnsResult { Error = $"DNS-over-HTTPS unreachable ({last})", Server = "DoH" };
    }

    public static List<string> AnswerSet(DnsResult r) => r.Sec("Answer").Select(a => a.Data.TrimEnd('.').ToLowerInvariant()).OrderBy(x => x).ToList();

    public static DnsResult Dig(string name, string typ, string? server, string? iface = null)
    {
        var cmd = new List<string> { "dig", "+time=3", "+tries=1", "+nocmd" };
        if (server != null) cmd.Add("@" + server);
        if (typ == "PTR" || N.IsIp(name)) { cmd.Add("-x"); cmd.Add(name); }
        else { cmd.Add(name); cmd.Add(typ); }
        var sw = Stopwatch.StartNew();
        var (rc, o) = N.Sh(cmd, 12);
        var res = ParseDig(o);
        res.Elapsed = sw.Elapsed.TotalMilliseconds;
        res.Rc = rc;
        return res;
    }

    /// <summary>True if a DNS query to an address with no DNS server still gets an answer.</summary>
    public static bool Intercepted()
    {
        var (_, o) = N.Sh(new[] { "dig", "+time=2", "+tries=1", "@" + Canary, "example.com", "A" }, 6);
        return ParseDig(o).Status != null;
    }
}

public sealed class DnsScreen : ToolScreen
{
    protected override string? CfgKey => "dns_name";
    int typeI, srvI;
    bool raw;
    List<string> servers = new();
    Button btnType = null!, btnSrv = null!, btnRaw = null!;
    public readonly List<(string Name, DnsResult R)> Results = new();

    public DnsScreen(App app) : base(app) { Title = "DNS Lookup"; }

    protected override void Build()
    {
        servers = new List<string> { "system" }.Concat(Cfg.Strings("dns_extra_servers")).Concat(new[] { "gateway", "doh", "compare" }).ToList();
        int y = MakeTargetRow(Hdr + M, "▶ Query");
        var (chips, y2) = MakeChips(y, new (string, Action)[] { ("Type A", CycleType), ("Server: System", CycleServer), ("Raw off", ToggleRaw) });
        btnType = chips[0]; btnSrv = chips[1]; btnRaw = chips[2];
        Log = Add(new LogView(new R(M, y2, W - 2 * M, H - y2 - M), contIndent: 4));
        var sysdns = string.Join(", ", N.DnsServers(Iface));
        Log.Append($"System DNS: {(sysdns == "" ? "none" : sysdns)}", T.DIM);
        Log.Append("Empty answers are cross-checked against public DNS over HTTPS.", T.DIM);
        RV = new ResultViews(this, "dns", Log, Data, btnRaw);
    }

    void CycleType() { typeI = (typeI + 1) % DnsTool.Types.Length; btnType.Label = "Type " + DnsTool.Types[typeI]; }

    void CycleServer()
    {
        srvI = (srvI + 1) % servers.Count;
        var v = servers[srvI];
        btnSrv.Label = "Server: " + (v switch { "system" => "System", "gateway" => "Gateway", "doh" => "DoH (HTTPS)", "compare" => "Compare all", _ => v });
    }

    void ToggleRaw() { raw = !raw; btnRaw.Label = raw ? "Raw on" : "Raw off"; }

    protected override void Start()
    {
        lock (Results) Results.Clear();
        var name = Target.Trim().TrimEnd('.');
        if (name == "") name = Target;
        var typ = DnsTool.Types[typeI];
        var srv = servers[srvI];
        Begin(new N.ThreadJob(j => Run(j, name, typ, srv)), $"{name}  {typ}  @{srv}");
    }

    string? ServerIp(string srv) => srv == "system" ? null : srv == "gateway" ? N.GatewayFor(Iface) : srv;

    DnsResult Query(string name, string typ, string srv)
    {
        var r = srv == "doh" ? DnsTool.DohQuery(name, typ) : DnsTool.Dig(name, typ, ServerIp(srv));
        lock (Results) Results.Add((srv, r));
        return r;
    }

    void Fallback(N.ThreadJob job, string name, string typ)
    {
        job.Emit("dig not installed - using system resolver (A/AAAA only)", T.WARN);
        var sw = Stopwatch.StartNew();
        try
        {
            var fam = typ == "AAAA" ? AddressFamily.InterNetworkV6 : AddressFamily.InterNetwork;
            foreach (var ip in Dns.GetHostAddresses(name).Where(a => a.AddressFamily == fam).Select(a => a.ToString()).Distinct().OrderBy(x => x))
                job.Emit($"  {name}  {typ}  {ip}", T.GOOD);
        }
        catch (Exception e) { job.Emit($"  {e.Message}", T.BAD); }
        job.Emit($"  {sw.ElapsedMilliseconds} ms", T.DIM);
    }

    static void EmitRaw(N.ThreadJob job, DnsResult r)
    {
        job.Emit("── raw ──", T.HEAD);
        foreach (var line in r.Raw.Split('\n')) if (line.Trim() != "") job.Emit(line, T.DIM);
    }

    static void EmitResult(N.ThreadJob job, DnsResult r)
    {
        bool ok = r.Status == "NOERROR";
        job.Emit($"Status: {r.Status}   flags: {r.Flags}", ok ? T.GOOD : T.WARN);
        job.Emit($"Server: {r.Server}   time: {r.QTime} ms", T.DIM);
        if (ok && r.Sec("Answer").Count == 0) job.Emit("(no records of this type)", T.WARN);
        foreach (var sect in new[] { "Answer", "Authority", "Additional" })
        {
            var recs = r.Sec(sect);
            if (recs.Count == 0) continue;
            job.Emit($"── {sect} ──", T.HEAD);
            foreach (var (n, ttl, rt, data) in recs)
            {
                job.Emit($"{rt,-5} {data}", T.FG);
                job.Emit($"      {n}  ttl {ttl}", T.DIM);
            }
        }
    }

    void Diagnose(N.ThreadJob job, string name, string typ, DnsResult r)
    {
        job.Emit("", null);
        job.Emit("── Cross-check: public DNS over HTTPS ──", T.HEAD);
        var pub = DnsTool.DohQuery(name, typ);
        lock (Results) Results.Add(("doh", pub));
        if (pub.Error != null || pub.Status == null)
        {
            job.Emit(pub.Error ?? "no response", T.WARN);
            job.Emit("(DoH may be blocked by a web filter.)", T.DIM);
            return;
        }
        var recs = pub.Sec("Answer");
        if (recs.Count == 0) { job.Emit($"Public DNS agrees: {pub.Status}, no {typ} records ({pub.Server}).", T.GOOD); return; }
        job.Emit($"⚠ Public DNS has {recs.Count} record(s) your DNS did not return:", T.WARN);
        foreach (var (_, _, rt, data) in recs.Take(8)) job.Emit($"{rt,-5} {data}", T.FG);
        var soa = r.Sec("Authority").Where(a => a.Type == "SOA").Select(a => a.Data).ToList();
        if (DnsTool.Intercepted())
            job.Emit($"⚠ DNS INTERCEPTION: a query to {DnsTool.Canary} (where no DNS server exists) was answered. Something on this network (firewall / DNS filter) answers all port-53 traffic itself, so 'Server: 1.1.1.1' etc. still reach your local DNS. Use the DoH server option to see real public answers.", T.BAD);
        else
            job.Emit("No port-53 interception detected, so the DNS server you queried has its own copy of this zone without these records: typically an internal Active Directory zone with the same name as the public domain (split-horizon). Add the record internally if internal clients need it.", T.WARN);
        if (soa.Count > 0) job.Emit($"Zone answered by: {soa[0].Split(' ')[0]}", T.DIM);
    }

    void Run(N.ThreadJob job, string name, string typ, string srv)
    {
        if (!N.Have("dig") && srv != "doh") { Fallback(job, name, typ); return; }
        if (srv == "compare") { Compare(job, name, typ); return; }
        var r = Query(name, typ, srv);
        if (r.Error != null || r.Status == null)
        {
            job.Emit(r.Error ?? "No response", T.BAD);
            if (raw) EmitRaw(job, r);
            return;
        }
        EmitResult(job, r);
        int parsed = r.Sec("Answer").Count;
        if (r.AnswerCount is int ac && ac > 0 && parsed < ac)
        {
            job.Emit($"⚠ Header says {ac} answer(s) but {parsed} were read; raw output below.", T.BAD);
            EmitRaw(job, r);
        }
        else if (raw) EmitRaw(job, r);
        if (srv != "doh" && (r.Status is "NXDOMAIN" or "SERVFAIL" or "REFUSED" || r.Status == "NOERROR" && parsed == 0))
            Diagnose(job, name, typ, r);
    }

    void Compare(N.ThreadJob job, string name, string typ)
    {
        var targets = new List<string> { "system" }.Concat(Cfg.Strings("dns_extra_servers")).Append("gateway").Append("doh").ToList();
        var results = new Dictionary<string, DnsResult>();
        foreach (var t in targets)
        {
            if (job.Cancel) return;
            var ip = ServerIp(t);
            if (t == "gateway" && ip == null) continue;
            var r = Query(name, typ, t);
            string label = t == "doh" ? r.Server ?? "DoH" : t == "system" ? $"system ({r.Server ?? ip ?? t})" : ip ?? t;
            if (r.Error != null || r.Status == null) { job.Emit($"✗ {label}: {r.Error ?? "no response"}", T.BAD); continue; }
            results[t] = r;
            bool ok = r.Status == "NOERROR" && r.Sec("Answer").Count > 0;
            int qt = r.QTime ?? (int)r.Elapsed;
            var empty = r.Sec("Answer").Count > 0 || r.Status != "NOERROR" ? "" : " (empty)";
            job.Emit($"{(ok ? "✓" : "✗")} {label}: {r.Status}{empty}  {qt} ms", ok ? T.GOOD : T.WARN);
            foreach (var (_, _, rt, data) in r.Sec("Answer").Take(6)) job.Emit($"    {rt,-5} {data}");
        }
        if (!results.TryGetValue("doh", out var pub) || job.Cancel) return;
        var differ = results.Where(kv => kv.Key != "doh" && !DnsTool.AnswerSet(kv.Value).SequenceEqual(DnsTool.AnswerSet(pub))).Select(kv => kv.Key).ToList();
        if (differ.Count == 0) { job.Emit("All servers agree with public DNS.", T.GOOD); return; }
        job.Emit("", null);
        job.Emit($"⚠ {differ.Count} server(s) disagree with public DNS (DoH).", T.WARN);
        if (DnsTool.Intercepted())
            job.Emit($"⚠ DNS INTERCEPTION detected (a query to {DnsTool.Canary} was answered): port-53 queries to 1.1.1.1/8.8.8.8 are being answered by your network, not by those servers.", T.BAD);
        else
            job.Emit("No interception detected: the disagreeing servers hold their own copy of the zone (split-horizon / internal DNS) or cached old data.", T.WARN);
    }

    (List<Card>, string) Data()
    {
        List<(string Name, DnsResult R)> results;
        lock (Results) results = Results.ToList();
        var cards = new List<Card>();
        var baseline = results.FirstOrDefault(x => x.Name == "doh").R;
        foreach (var (name, r) in results)
        {
            bool differs = baseline != null && name != "doh" && !DnsTool.AnswerSet(r).SequenceEqual(DnsTool.AnswerSet(baseline));
            var status = r.Error ?? r.Status ?? "No response";
            var colour = differs ? T.WARN : status == "NOERROR" ? T.GOOD : T.BAD;
            cards.Add(new Card($"DNS · {name}", status, $"{r.QTime} ms · {r.Server ?? name}" + (differs ? " · differs from DoH" : ""), colour));
            foreach (var (section, records) in r.Sections)
                foreach (var (owner, ttl, typ, value) in records)
                    cards.Add(new Card($"{section} · {typ}", value, $"{owner} · TTL {ttl}", T.HEAD));
        }
        var rawText = string.Join("\n\n", results.Select(x => $"── {x.Name} ──\n{(x.R.Raw != "" ? x.R.Raw : ResultViews.Dump("Decoded response", x.R.Plain()))}"));
        rawText += "\n\nDiagnostics\n" + string.Join("\n", SourceLines().Select(l => l.Text));
        return DefaultData(cards, rawText);
    }

    protected override Rgb? Color(string t) => null;
}
