using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

/// <summary>
/// Native ICMP echo (no `ping` process): raw socket bound to the chosen interface, a stopwatch
/// for sub-millisecond RTTs, one probe a second. Falls back to the `ping` command for IPv6 or
/// when raw sockets are not permitted. Output lines match iputils ping so RAW reads the same.
/// </summary>
public sealed class IcmpPing : N.ThreadJob
{
    readonly object gate = new();
    public readonly SortedDictionary<int, double?> Samples = new();   // seq -> rtt (null = lost)
    public readonly List<double> Rtts = new();
    public int Sent, Recv;
    public string Address = "";
    public string Note = "";
    readonly string target, iface;
    readonly int count;
    readonly double interval, wait;

    public IcmpPing(string target, string iface, int count = 0, double interval = 1.0, double wait = 2.0) : base(_ => { }, false)
    {
        this.target = target; this.iface = iface; this.count = count; this.interval = interval; this.wait = wait;
        Start(Run);
    }

    IcmpPing(string target) : base(_ => { }, false) { this.target = target; iface = ""; Running = false; }

    /// <summary>A finished run with given samples (screenshots and tests).</summary>
    public static IcmpPing Demo(string target, string address, IEnumerable<double?> samples)
    {
        var p = new IcmpPing(target) { Address = address };
        int seq = 0;
        foreach (var v in samples)
        {
            p.Samples[++seq] = v; p.Sent = seq;
            if (v is double d) { p.Rtts.Add(d); p.Recv++; p.Lines.Add($"64 bytes from {address}: icmp_seq={seq} ttl=57 time={Fmt(d)} ms", T.GOOD); }
            else p.Lines.Add($"no answer yet for icmp_seq={seq}", T.BAD);
        }
        return p;
    }

    public (List<double?> History, List<double> Rtts, int Sent, int Recv) Snapshot()
    {
        lock (gate) return (Samples.Values.ToList(), Rtts.ToList(), Sent, Recv);
    }

    static ushort Checksum(byte[] b)
    {
        uint sum = 0;
        for (int i = 0; i + 1 < b.Length; i += 2) sum += (uint)(b[i] << 8 | b[i + 1]);
        if (b.Length % 2 == 1) sum += (uint)(b[^1] << 8);
        while (sum >> 16 != 0) sum = (sum & 0xffff) + (sum >> 16);
        return (ushort)~sum;
    }

    void Run(N.ThreadJob _)
    {
        IPAddress? addr = null;
        if (!IPAddress.TryParse(target, out addr))
        {
            try { addr = Dns.GetHostAddresses(target).FirstOrDefault(a => a.AddressFamily == AddressFamily.InterNetwork) ?? Dns.GetHostAddresses(target).FirstOrDefault(); }
            catch (Exception e) { Emit($"ping: {target}: {e.Message}", T.BAD); Rc = 2; return; }
        }
        if (addr == null) { Emit($"ping: {target}: Name or service not known", T.BAD); return; }
        Address = addr.ToString();
        Socket? sock = null;
        if (addr.AddressFamily == AddressFamily.InterNetwork)
        {
            try
            {
                sock = new Socket(AddressFamily.InterNetwork, SocketType.Raw, ProtocolType.Icmp);
                if (N.Link(iface).Exists)
                    sock.SetRawSocketOption(1, 25, System.Text.Encoding.ASCII.GetBytes(iface + "\0"));   // SO_BINDTODEVICE
            }
            catch { sock?.Dispose(); sock = null; }
        }
        if (sock == null) { RunCommand(addr); return; }
        using var s = sock;
        ushort ident = (ushort)Random.Shared.Next(1, 65535);
        var payload = new byte[56];
        for (int i = 8; i < payload.Length; i++) payload[i] = (byte)i;
        Emit($"PING {target} ({Address}) 56(84) bytes of data." + (N.Link(iface).Exists ? $" via {iface}" : ""), null);
        var pending = new Dictionary<int, long>();
        var clock = Stopwatch.StartNew();
        long nextSend = 0;
        int seq = 0;
        var buf = new byte[1500];
        while (!Cancel)
        {
            long now = clock.ElapsedTicks;
            if ((count == 0 || seq < count) && now >= nextSend)
            {
                seq++;
                var pkt = new byte[8 + payload.Length];
                pkt[0] = 8; pkt[4] = (byte)(ident >> 8); pkt[5] = (byte)ident; pkt[6] = (byte)(seq >> 8); pkt[7] = (byte)seq;
                Array.Copy(payload, 0, pkt, 8, payload.Length);
                var ck = Checksum(pkt); pkt[2] = (byte)(ck >> 8); pkt[3] = (byte)ck;
                try { s.SendTo(pkt, new IPEndPoint(addr, 0)); }
                catch (SocketException e) { Emit($"From {iface}: icmp_seq={seq} {e.Message}", T.BAD); }
                lock (gate) { Sent = seq; Samples[seq] = null; Trim(); }
                pending[seq] = clock.ElapsedTicks;
                nextSend = now + (long)(interval * Stopwatch.Frequency);
                Version++;
            }
            // Expire probes that waited too long.
            foreach (var (k, t0) in pending.ToList())
                if ((clock.ElapsedTicks - t0) / (double)Stopwatch.Frequency > wait)
                {
                    pending.Remove(k);
                    Emit($"no answer yet for icmp_seq={k}", T.BAD);
                }
            if (count > 0 && seq >= count && pending.Count == 0) break;
            if (!s.Poll(20_000, SelectMode.SelectRead)) continue;
            EndPoint from = new IPEndPoint(IPAddress.Any, 0);
            int n;
            try { n = s.ReceiveFrom(buf, ref from); } catch { continue; }
            long at = clock.ElapsedTicks;
            int ihl = (buf[0] & 0x0f) * 4;
            if (n < ihl + 8) continue;
            int type = buf[ihl], ttl = buf[8];
            if (type == 0)
            {
                int id = buf[ihl + 4] << 8 | buf[ihl + 5], sq = buf[ihl + 6] << 8 | buf[ihl + 7];
                if (id != ident || !pending.TryGetValue(sq, out var t0)) continue;
                pending.Remove(sq);
                double ms = (at - t0) * 1000.0 / Stopwatch.Frequency;
                lock (gate) { Samples[sq] = ms; Rtts.Add(ms); Recv++; }
                Emit($"{n - ihl} bytes from {((IPEndPoint)from).Address}: icmp_seq={sq} ttl={ttl} time={Fmt(ms)} ms", T.GOOD);
            }
            else if (type is 3 or 11 && n >= ihl + 8 + 28)
            {
                // Error quoting our echo: unreachable / TTL exceeded.
                int inner = ihl + 8, iihl = (buf[inner] & 0x0f) * 4;
                int id = buf[inner + iihl + 4] << 8 | buf[inner + iihl + 5], sq = buf[inner + iihl + 6] << 8 | buf[inner + iihl + 7];
                if (id != ident || !pending.Remove(sq)) continue;
                var why = type == 3 ? "Destination Host Unreachable" : "Time to live exceeded";
                Emit($"From {((IPEndPoint)from).Address} icmp_seq={sq} {why}", T.BAD);
            }
        }
        Summary();
    }

    void Trim()
    {
        while (Samples.Count > 3600) Samples.Remove(Samples.Keys.First());
    }

    static string Fmt(double ms) => ms < 10 ? ms.ToString("0.00") : ms < 100 ? ms.ToString("0.0") : ms.ToString("0");

    void Summary()
    {
        List<double> r; int sent, recv;
        lock (gate) { r = Rtts.ToList(); sent = Sent; recv = Recv; }
        Emit($"--- {target} ping statistics ---", T.HEAD);
        double loss = sent > 0 ? 100.0 * (sent - recv) / sent : 0;
        Emit($"{sent} packets transmitted, {recv} received, {loss:0.#}% packet loss", T.HEAD);
        if (r.Count > 0)
        {
            double avg = r.Average(), mdev = Math.Sqrt(r.Select(v => (v - avg) * (v - avg)).Average());
            Emit($"rtt min/avg/max/mdev = {r.Min():0.000}/{avg:0.000}/{r.Max():0.000}/{mdev:0.000} ms", T.HEAD);
        }
    }

    /// <summary>Fallback through iputils ping (IPv6, or no raw-socket permission).</summary>
    void RunCommand(IPAddress addr)
    {
        var cmd = new List<string> { "ping", "-n", "-O", "-W", "2" };
        if (N.Link(iface).Exists) { cmd.Add("-I"); cmd.Add(iface); }
        if (count > 0) { cmd.Add("-c"); cmd.Add(count.ToString()); }
        cmd.Add(addr.ToString());
        var job = new N.Job(cmd);
        Emit("$ " + string.Join(' ', cmd), T.DIM);
        int idx = 0;
        var seqRe = new System.Text.RegularExpressions.Regex(@"icmp_seq=(\d+)");
        var rttRe = new System.Text.RegularExpressions.Regex(@"time[=<]([\d.]+)\s*ms");
        while (true)
        {
            foreach (var (t, _) in job.Lines.From(idx))
            {
                idx++;
                var m = seqRe.Match(t);
                if (m.Success)
                {
                    int sq = int.Parse(m.Groups[1].Value);
                    var rm = rttRe.Match(t);
                    lock (gate)
                    {
                        Sent = Math.Max(Sent, sq);
                        if (rm.Success && t.Contains("bytes from")) { var v = N.ParseD(rm.Groups[1].Value) ?? 0; Samples[sq] = v; Rtts.Add(v); Recv++; }
                        else if (!Samples.ContainsKey(sq)) Samples[sq] = null;
                    }
                }
                Emit(t, t.Contains("bytes from") ? T.GOOD : t.Contains("no answer") || t.Contains("Unreachable") ? T.BAD : null);
            }
            if (!job.Running && idx >= job.Lines.Count) break;
            if (Cancel) { job.Stop(); Cancel = false; }
            Thread.Sleep(50);
        }
    }
}
