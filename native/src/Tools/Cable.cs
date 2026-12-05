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

public sealed class CableJob : N.ThreadJob
{
    public volatile List<PairResult> Pairs = new();
    public volatile string Summary = "Pi 4 onboard · test interrupts link";
    public volatile string RestoreError = "";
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
        job.Emit("Experimental Broadcom ECD. Link drops during testing; far end unplugged gives cleaner reflections.", T.WARN);
        if (factory == null && !Supported(iface))
        {
            job.Summary = "Use the Pi 4 onboard Ethernet port";
            job.Emit(job.Summary + "; USB adapters are not supported by this backend.", T.WARN);
            return;
        }
        if (!Monitor.TryEnter(Lock)) { job.Summary = "Another cable test is finishing"; job.Emit(job.Summary, T.WARN); return; }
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
            WriteExp(mdio, CTRL, RUN | 0x1000);
            var sw = Stopwatch.StartNew();
            Thread.Sleep(250);
            int ctrl;
            while (true)
            {
                if (job.Cancel) { job.Summary = "Stopped; restoring link"; return; }
                ctrl = ReadExp(mdio, CTRL);
                if ((ctrl & (RUN | BUSY)) == 0) break;
                if (sw.Elapsed.TotalSeconds >= 3) throw new TimeoutException("TDR did not finish; no cable verdict available");
                Thread.Sleep(50);
            }
            int fault = ReadExp(mdio, FAULT);
            var lengths = Enumerable.Range(0, 4).Select(i => ReadExp(mdio, LENGTH + i)).ToArray();
            job.Emit($"ECD ctrl=0x{ctrl:x4} fault=0x{fault:x4} lengths=" + string.Join(",", lengths.Select(x => $"0x{x:x4}")), T.HEAD);
            job.Pairs = Decode(ctrl, fault, lengths, nvp);
            foreach (var p in job.Pairs)
            {
                var distance = p.Distance == null ? "not measured" : $"~{p.Distance:0.0} m";
                job.Emit($"Pair {p.Pair}: {p.Status}; reflection {distance}", p.Status == "OK" ? T.GOOD : T.WARN);
            }
            job.Summary = job.Pairs.All(p => p.Status != "Unknown") ? "Measurement complete" : "Inconclusive pairs; see RAW";
        }
        catch (Exception e) when (e is IOException or ArgumentException or TimeoutException or KeyNotFoundException or IndexOutOfRangeException)
        {
            job.Summary = "Inconclusive / unavailable";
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
                job.Emit("Original advertised capabilities and PHY mode restored; link may take a few seconds to renegotiate.", T.DIM);
            }
            Monitor.Exit(Lock);
        }
    }
}
