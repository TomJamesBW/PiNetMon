using System.Diagnostics;
using System.Net.Sockets;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Native;

namespace PiNetMon.Tools;

public interface IMdio : IDisposable
{
    int Read(int reg);
    void Write(int reg, int value);
}

/// <summary>Simulated BCM54213PE for --selftest and screenshots: expansion registers return set values.</summary>
public sealed class FakeMdio : IMdio
{
    readonly Dictionary<int, int> regs = new() { [0] = 0x1140, [2] = 0x600d, [3] = 0x84a2, [4] = 0x1e1, [9] = 0x200, [0x1f] = 0 };
    readonly Queue<int> ctrls;
    readonly int fault;
    readonly int[] lengths;
    int sel;
    public FakeMdio(int fault, int[] lengths, params int[] ctrlSequence) { this.fault = fault; this.lengths = lengths; ctrls = new(ctrlSequence.Length > 0 ? ctrlSequence : new[] { 0 }); }
    public int Read(int reg)
    {
        if (reg != 0x15) return regs.GetValueOrDefault(reg);
        return sel switch
        {
            0xfc0 => ctrls.Count > 1 ? ctrls.Dequeue() : ctrls.Peek(),
            0xfc1 => fault,
            >= 0xfc2 and <= 0xfc5 => lengths[sel - 0xfc2],
            _ => 0,
        };
    }
    public void Write(int reg, int value) { if (reg == 0x17) sel = value; else regs[reg] = value; }
    public void Dispose() { }
}

/// <summary>Clause-22 MDIO access through SIOCGMIIPHY / SIOCGMIIREG / SIOCSMIIREG.</summary>
public sealed unsafe class Mdio : IMdio
{
    readonly byte[] name;
    readonly Socket sock;
    readonly int phy;

    public Mdio(string iface)
    {
        name = System.Text.Encoding.ASCII.GetBytes(iface);
        if (name.Length is 0 or > 15) throw new ArgumentException("Invalid interface name");
        sock = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
        try { phy = Ioctl(0x8947, 0, 0, 0, 16); }
        catch { sock.Dispose(); throw; }
    }

    int Ioctl(uint cmd, int phyId, int reg, int value, int outOffset)
    {
        var buf = new byte[40];
        name.CopyTo(buf, 0);
        buf[16] = (byte)phyId; buf[17] = (byte)(phyId >> 8);
        buf[18] = (byte)reg; buf[19] = (byte)(reg >> 8);
        buf[20] = (byte)value; buf[21] = (byte)(value >> 8);
        fixed (byte* b = buf)
            if (Libc.ioctl((int)sock.Handle, cmd, b) < 0) throw new IOException($"MDIO ioctl 0x{cmd:x} failed (errno {System.Runtime.InteropServices.Marshal.GetLastPInvokeError()})");
        return buf[outOffset] | buf[outOffset + 1] << 8;
    }

    public int Read(int reg) => Ioctl(0x8948, phy, reg, 0, 22);
    public void Write(int reg, int value) => Ioctl(0x8949, phy, reg, value & 0xffff, 22);
    public void Dispose() => sock.Dispose();
}

public sealed record PairResult(string Pair, string Status, double? Distance, int Raw, int Code);

/// <summary>Plain-language result: Kind is pass/fail/warn; Notes give each pair's label and kind.</summary>
public sealed record CableVerdict(string Kind, string Headline, string Detail, Dictionary<string, (string Label, string Kind)> Notes);

public sealed class CableJob : N.ThreadJob
{
    public volatile List<PairResult> Pairs = new();
    public volatile string Summary = "Pi 4 onboard · test interrupts link";
    public volatile string RestoreError = "";
    public volatile string Reason = "";
    public volatile CableVerdict? Verdict;
    public volatile bool FarEndLive;
    public volatile string LinkNote = "";
    /// <summary>null while waiting, true when the link (and address) came back, false otherwise.</summary>
    public volatile object? LinkOk;
    public CableJob(string iface, double nvp, Func<IMdio>? factory = null) : base(_ => { }, false) { Start(_ => CableTest.Run(this, iface, nvp, factory)); }
}

/// <summary>Experimental Pi 4 BCM54213PE cable diagnostics (ECD) via MDIO, inspired by JackTrace (MIT).
/// Only the identified onboard PHY is written; invalid/busy data never becomes a verdict.</summary>
public static class CableTest
{
    const int PhyId = 0x600d84a2;
    const int BMCR = 0, ID1 = 2, ID2 = 3, ADV = 4, GIG = 9;
    const int EXP_DATA = 0x15, EXP_SEL = 0x17, RDB_ADDR = 0x1e, RDB_DATA = 0x1f;
    const int CTRL = 0xfc0, FAULT = 0xfc1, LENGTH = 0xfc2;
    const int RUN = 0x8000, BUSY = 0x0800, INVALID = 0x0008, METRES = 0x0400;
    static readonly object Lock = new();

    static int ReadExp(IMdio m, int reg) { m.Write(EXP_SEL, reg); return m.Read(EXP_DATA); }
    static void WriteExp(IMdio m, int reg, int v) { m.Write(EXP_SEL, reg); m.Write(EXP_DATA, v); }

    public static List<PairResult> Decode(int ctrl, int fault, int[] lengths, double nvp = 69)
    {
        if ((ctrl & (RUN | BUSY | INVALID | METRES)) != 0) throw new ArgumentException("Hardware returned busy, invalid or unexpected-unit data; unplug the far end and retry");
        if (!double.IsFinite(nvp) || nvp < 55 || nvp > 85) throw new ArgumentException("NVP must be 55–85%");
        var codes = new Dictionary<int, string> { [1] = "OK", [2] = "Open", [3] = "Short", [4] = "Cross-short" };
        double ticksPerM = 97.4 * 69.0 / nvp;
        var pairs = new List<PairResult>();
        for (int i = 0; i < lengths.Length; i++)
        {
            int code = (fault >> (12 - 4 * i)) & 15;
            double? distance = null;
            if (code is 2 or 3 or 4 && lengths[i] >= 0 && lengths[i] < 35000) distance = Math.Round(lengths[i] / ticksPerM, 1);
            pairs.Add(new PairResult("ABCD"[i].ToString(), codes.GetValueOrDefault(code, "Unknown"), distance, lengths[i], code));
        }
        return pairs;
    }

    public const int Attempts = 3;   // a busy/invalid reading is retried when nothing is plugged in at the far end
    public const int LinkWait = 12;  // seconds to wait for the link to come back after the test
    public const int AddrWait = 30;  // seconds to wait for an IPv4 address once the link is back
    public const int KickAfter = 8;  // seconds without an address before asking the network service to reconnect

    /// <summary>
    /// An open pair reflects where the copper ends. All four open at about the same distance is a
    /// good cable with nothing terminating the far end; one open noticeably short of the others is
    /// a break at that point (cable.verdict in the Python app).
    /// </summary>
    public static CableVerdict? Verdict(List<PairResult> pairs, bool farEndLive = false)
    {
        if (pairs.Count == 0) return null;
        var notes = new Dictionary<string, (string, string)>();
        var unknown = pairs.Where(p => p.Status == "Unknown").Select(p => p.Pair).ToList();
        var shorts = pairs.Where(p => p.Status is "Short" or "Cross-short").ToList();
        var opens = pairs.Where(p => p.Status == "Open").ToList();
        var oks = pairs.Where(p => p.Status == "OK").ToList();
        var reached = opens.Where(p => p.Distance != null).Select(p => p.Distance!.Value).ToList();
        double? far = reached.Count > 0 ? reached.Max() : null;
        double tolerance = far is double f ? Math.Max(0.5, 0.10 * f) : 0;
        var breaks = new List<PairResult>();
        foreach (var p in opens)
        {
            if (p.Distance is not double d) notes[p.Pair] = ("Open", "warn");
            else if (oks.Count > 0 || d < far!.Value - tolerance) { breaks.Add(p); notes[p.Pair] = ("Break", "fail"); }
            else notes[p.Pair] = ("Reaches end", "pass");
        }
        foreach (var p in oks) notes[p.Pair] = ("Terminated", "pass");
        foreach (var p in shorts) notes[p.Pair] = (p.Status, "fail");
        foreach (var l in unknown) notes[l] = ("No reading", "warn");
        static string Where(PairResult p) => p.Distance is double d ? $" at {d:0.0} m" : "";
        if (shorts.Count > 0)
        {
            var p = shorts[0];
            var kind = p.Status == "Short" ? "short" : "cross-short";
            var more = shorts.Count > 1 ? $" (+{shorts.Count - 1} more)" : "";
            return new("fail", $"Pair {p.Pair} {kind}{Where(p)}{more}", "Wires touching or mis-terminated at that point; re-terminate or replace the cable.", notes);
        }
        if (breaks.Count > 0)
        {
            var p = breaks.OrderBy(b => b.Distance).First();
            var rest = oks.Count == 0 && far != null ? $"; others reach ≈ {far:0.0} m" : "";
            var more = breaks.Count > 1 ? $" (+{breaks.Count - 1} more)" : "";
            return new("fail", $"Pair {p.Pair} break{Where(p)}{more}", $"Copper ends early on that pair{rest}.", notes);
        }
        if (unknown.Count > 0)
            return new("warn", $"No reading on pair{(unknown.Count > 1 ? "s" : "")} {string.Join(", ", unknown)}", "Retry with the far end unplugged.", notes);
        if (opens.Count == pairs.Count && far != null)
        {
            var detail = $"Cable ≈ {far:0.0} m · nothing terminating the far end";
            if (farEndLive) detail += " (a device was connected; unplug it if this is unexpected)";
            return new("pass", $"All {pairs.Count} pairs reach the far end", detail, notes);
        }
        if (oks.Count == pairs.Count)
            return new("pass", $"All {pairs.Count} pairs terminated at the far end", "A device is connected. Unplug the far end to measure the length.", notes);
        return new("warn", "Mixed result", "Retry with the far end unplugged.", notes);
    }

    /// <summary>True when the link was up before the test: a device is signalling at the far end.</summary>
    public static bool FarEndActive(string iface) => N.ReadF($"/sys/class/net/{iface}/carrier") == "1";

    static bool Carrier(string iface) => N.ReadF($"/sys/class/net/{iface}/carrier") == "1";

    static (string Name, string[] Cmd)? ReconnectCmd(string iface) => IpConfig.Backend() switch
    {
        // Also clears NetworkManager's autoconnect block after repeated failures.
        "nm" => ("NetworkManager", new[] { "nmcli", "--wait", "20", "device", "connect", iface }),
        "dhcpcd" => ("dhcpcd", new[] { "dhcpcd", "-n", iface }),
        _ => null,
    };

    /// <summary>After the PHY is restored: wait for the link, then make sure the address comes back.
    /// The test drops the link for several seconds, long enough for NetworkManager or dhcpcd to remove the address.</summary>
    public static void RecoverLink(CableJob job, string iface, string hadIpv4)
    {
        job.Summary = "Waiting for the link to return";
        job.LinkNote = "Waiting for the link to return…"; job.LinkOk = null;
        for (int i = 0; i < LinkWait * 2 && !job.Cancel && !Carrier(iface); i++) Thread.Sleep(500);
        if (!Carrier(iface))
        {
            job.LinkNote = "Link did not come back; check the cable and switch port"; job.LinkOk = false;
            job.Emit($"Link did not come back within {LinkWait} s. Check the cable and the switch port.", T.WARN);
            return;
        }
        job.Emit("Link is back.", T.DIM);
        if (hadIpv4 == "") { job.LinkNote = "Link restored"; job.LinkOk = true; return; }
        job.Summary = "Waiting for an IP address";
        bool kicked = false;
        for (int step = 0; step < AddrWait * 2; step++)
        {
            var cidr = N.Ipv4Cidr(iface);
            if (cidr != "")
            {
                job.LinkNote = $"Link restored · {cidr}"; job.LinkOk = true;
                job.Emit($"IPv4 address back: {cidr}", T.GOOD);
                return;
            }
            if (job.Cancel) break;
            if (!kicked && step >= KickAfter * 2)
            {
                kicked = true;
                if (ReconnectCmd(iface) is { } cmd)
                {
                    job.Emit($"No address yet; asking {cmd.Name} to reconnect {iface}", T.DIM);
                    var (rc, o) = N.Sh(cmd.Cmd, 25);
                    if (rc != 0) job.Emit($"{cmd.Name}: {o.Trim()[..Math.Min(120, o.Trim().Length)]}", T.WARN);
                }
            }
            Thread.Sleep(500);
        }
        job.LinkNote = "Link restored · no IPv4 address yet"; job.LinkOk = false;
        job.Emit($"Link is up but no IPv4 address after {AddrWait} s. Check DHCP, and the switch port (spanning tree can hold a port for 30 s after it comes up).", T.WARN);
    }

    public static bool Supported(string iface)
    {
        var model = N.ReadF("/proc/device-tree/model").TrimEnd('\0');
        return OperatingSystem.IsLinux() && model.Contains("Raspberry Pi 4 Model B") && N.IfaceDetails(iface).Driver == "bcmgenet";
    }

    public static void Run(CableJob job, string iface, double nvp, Func<IMdio>? factory)
    {
        job.Pairs = new();
        job.Summary = "Preparing hardware";
        job.RestoreError = "";
        job.Reason = "";
        job.Verdict = null;
        job.FarEndLive = false;
        job.LinkNote = "";
        job.LinkOk = true;
        job.Emit("Experimental Broadcom ECD. Link drops during testing; far end unplugged gives cleaner reflections.", T.WARN);
        if (factory == null && !Supported(iface))
        {
            job.Summary = "Use the Pi 4 onboard Ethernet port";
            job.Reason = "Cable testing needs the Pi 4 onboard Ethernet port; USB adapters are not supported.";
            job.Emit(job.Summary + "; USB adapters are not supported by this backend.", T.WARN);
            return;
        }
        if (!Monitor.TryEnter(Lock)) { job.Summary = "Another cable test is finishing"; job.Reason = job.Summary + "; try again in a moment."; job.Emit(job.Summary, T.WARN); return; }
        string hadIpv4 = "";
        if (factory == null && FarEndActive(iface))
        {
            job.FarEndLive = true;
            try { hadIpv4 = N.Ipv4Cidr(iface); } catch { hadIpv4 = ""; }
            job.Emit("A device is connected at the far end. Its link signals disturb the measurement: unplug the cable from the switch or device for reliable results.", T.WARN);
        }
        IMdio? mdio = null;
        var saved = new Dictionary<int, int>();
        int? legacy = null;
        bool changed = false, adminChanged = false;
        try
        {
            if (!double.IsFinite(nvp) || nvp < 55 || nvp > 85) throw new ArgumentException("NVP must be 55–85%");
            if (job.Cancel) { job.Summary = "Stopped"; return; }
            if (factory == null)
            {
                // Restore the administrative state afterwards, including on an early error.
                var (rc, o) = N.Sh(new[] { "ip", "-j", "link", "show", "dev", iface }, 3);
                if (rc != 0) throw new IOException(o);
                var flags = (N.Json(o) as System.Text.Json.Nodes.JsonArray)?[0]?["flags"]?.AsArray().Select(f => f!.ToString()).ToList() ?? new();
                if (!flags.Contains("UP"))
                {
                    (rc, o) = N.Sh(new[] { "ip", "link", "set", "dev", iface, "up" }, 3);
                    if (rc != 0) throw new IOException(o);
                    adminChanged = true;
                }
            }
            mdio = factory != null ? factory() : new Mdio(iface);
            int uid = mdio.Read(ID1) << 16 | mdio.Read(ID2);
            job.Emit($"Interface {iface}; PHY 0x{uid:x8}", T.HEAD);
            if (uid != PhyId) throw new ArgumentException("PHY is not the supported BCM54213PE; no diagnostic registers written");
            // Read every recovery value before changing any PHY configuration.
            foreach (var reg in new[] { BMCR, ADV, GIG }) saved[reg] = mdio.Read(reg);
            if ((saved[BMCR] & 0x8000) != 0) throw new ArgumentException("PHY is resetting; retry when ready");
            changed = true;
            mdio.Write(RDB_ADDR, 0x87);
            legacy = mdio.Read(RDB_DATA);
            mdio.Write(RDB_DATA, legacy.Value | 0x8000);
            // Wake the PHY, keep autoneg/full duplex/1G, suppress advertisements during the measurement. No PHY-wide reset.
            mdio.Write(BMCR, 0x1140);
            mdio.Write(ADV, 1);
            mdio.Write(GIG, 0);
            job.Summary = "Measuring four copper pairs";
            int ctrl = 0, fault = 0;
            int[] lengths = Array.Empty<int>();
            bool timedOut = false;
            // Each attempt drops the link again; with a live far end the switch keeps disturbing the
            // reading, so retrying only adds link flaps. Retry only when the far end is unplugged.
            int attempts = job.FarEndLive ? 1 : Attempts;
            for (int attempt = 1; attempt <= attempts; attempt++)
            {
                WriteExp(mdio, CTRL, RUN | 0x1000);
                var sw = Stopwatch.StartNew();
                Thread.Sleep(250);
                timedOut = false;
                while (true)
                {
                    if (job.Cancel) { job.Summary = "Stopped; restoring link"; return; }
                    ctrl = ReadExp(mdio, CTRL);
                    if ((ctrl & (RUN | BUSY)) == 0) break;
                    if (sw.Elapsed.TotalSeconds >= 3) { timedOut = true; break; }
                    Thread.Sleep(50);
                }
                if (!timedOut)
                {
                    fault = ReadExp(mdio, FAULT);
                    lengths = Enumerable.Range(0, 4).Select(i => ReadExp(mdio, LENGTH + i)).ToArray();
                    job.Emit($"ECD ctrl=0x{ctrl:x4} fault=0x{fault:x4} lengths=" + string.Join(",", lengths.Select(x => $"0x{x:x4}")), T.HEAD);
                }
                bool usable = !timedOut && (ctrl & (RUN | BUSY | INVALID | METRES)) == 0;
                if (usable || attempt == attempts) break;
                job.Emit($"Attempt {attempt} of {attempts}: {(timedOut ? "did not finish" : "reading was invalid")}; retrying", T.WARN);
                Thread.Sleep(1000);
            }
            if (timedOut) throw new TimeoutException("TDR did not finish; no cable verdict available");
            job.Pairs = Decode(ctrl, fault, lengths, nvp);
            foreach (var p in job.Pairs)
            {
                var distance = p.Distance == null ? "not measured" : $"~{p.Distance:0.0} m";
                job.Emit($"Pair {p.Pair}: {p.Status}; reflection {distance}", p.Status == "OK" ? T.GOOD : T.WARN);
            }
            job.Summary = job.Pairs.All(p => p.Status != "Unknown") ? "Measurement complete" : "Inconclusive pairs; see RAW";
            var v = Verdict(job.Pairs, job.FarEndLive);
            job.Verdict = v;
            if (v != null) job.Emit($"{v.Headline}. {v.Detail}", v.Kind == "pass" ? T.GOOD : v.Kind == "fail" ? T.BAD : T.WARN);
        }
        catch (Exception e) when (e is IOException or ArgumentException or TimeoutException or KeyNotFoundException or IndexOutOfRangeException)
        {
            job.Summary = "Inconclusive / unavailable";
            job.Reason = job.FarEndLive && e is not IOException
                ? "No usable reading with a device connected at the far end. Unplug the cable from the switch and test again."
                : e.Message;
            job.Emit(e.Message, T.WARN);
        }
        finally
        {
            var errors = new List<string>();
            if (mdio != null)
            {
                if (changed)
                {
                    // Attempt every recovery write even if a preceding write fails.
                    var writes = new List<(int, int)> { (EXP_SEL, 0), (ADV, saved[ADV]), (GIG, saved[GIG]) };
                    if (legacy != null) { writes.Add((RDB_ADDR, 0x87)); writes.Add((RDB_DATA, legacy.Value)); }
                    int original = saved[BMCR];
                    writes.Add((BMCR, original | ((original & 0x1000) != 0 ? 0x200 : 0)));
                    foreach (var (reg, value) in writes)
                        try { mdio.Write(reg, value); } catch (Exception e) { errors.Add($"reg 0x{reg:x2}: {e.Message}"); }
                    if (errors.Count == 0)
                    {
                        // Read back what was restored; reset and restart-autoneg bits self-clear.
                        foreach (var (reg, value, mask) in new[] { (ADV, saved[ADV], 0xffff), (GIG, saved[GIG], 0xffff), (BMCR, original, ~0x8200 & 0xffff) })
                        {
                            try
                            {
                                int got = mdio.Read(reg);
                                if ((got & mask) != (value & mask)) errors.Add($"reg 0x{reg:x2} is 0x{got:x4}, expected 0x{value & mask:x4}");
                            }
                            catch (Exception e) { errors.Add($"reg 0x{reg:x2} read-back: {e.Message}"); }
                        }
                    }
                }
                try { mdio.Dispose(); } catch (Exception e) { errors.Add(e.Message); }
            }
            if (adminChanged)
            {
                var (rc, o) = N.Sh(new[] { "ip", "link", "set", "dev", iface, "down" }, 3);
                if (rc != 0) errors.Add(o);
            }
            if (errors.Count > 0)
            {
                job.RestoreError = string.Join("; ", errors);
                job.Summary = "Link recovery needs attention";
                job.Emit("Recovery error: " + job.RestoreError, T.BAD);
            }
            else if (changed)
            {
                if (job.Cancel) job.Summary = "Stopped · link settings restored";
                job.Emit("Original advertised capabilities and PHY mode restored (verified); link may take a few seconds to renegotiate.", T.DIM);
            }
            if (changed && errors.Count == 0 && job.FarEndLive && !adminChanged && factory == null)
            {
                try { RecoverLink(job, iface, hadIpv4); }
                catch (Exception e) { job.Emit($"Link check failed: {e.Message}", T.WARN); }
            }
            Monitor.Exit(Lock);
        }
    }
}
