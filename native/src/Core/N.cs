using System.Diagnostics;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PiNetMon.Gfx;

namespace PiNetMon.Core;

/// <summary>Thread-safe list of (text, colour) output lines shared by jobs and screens.</summary>
public sealed class Lines
{
    readonly List<(string Text, Rgb? Colour)> items = new();
    public int Count { get { lock (items) return items.Count; } }
    public void Add(string t, Rgb? c = null) { lock (items) items.Add((t, c)); }
    public void Clear() { lock (items) items.Clear(); }
    public List<(string Text, Rgb? Colour)> From(int i) { lock (items) return i >= items.Count ? new() : items.GetRange(i, items.Count - i); }
    public List<(string Text, Rgb? Colour)> All() { lock (items) return new(items); }
    public (string Text, Rgb? Colour) this[int i] { get { lock (items) return items[i]; } }
}

/// <summary>Port of netutil.py: shelling out and reading interface state.</summary>
public static partial class N
{
    [DllImport("libc", SetLastError = true)] static extern int kill(int pid, int sig);
    public const int SIGINT = 2, SIGKILL = 9, SIGTERM = 15;
    public static void Kill(int pid, int sig) { try { kill(pid, sig); } catch { } }

    static readonly Dictionary<string, bool> haveCache = new();

    public static string? Which(string cmd)
    {
        if (cmd.Contains('/')) return File.Exists(cmd) ? cmd : null;
        var path = (Environment.GetEnvironmentVariable("PATH") ?? "/usr/bin:/bin") + ":/usr/sbin:/sbin:/usr/local/sbin";
        foreach (var d in path.Split(':'))
        {
            var p = System.IO.Path.Combine(d, cmd);
            if (File.Exists(p)) return p;
        }
        return null;
    }

    public static bool Have(string cmd)
    {
        lock (haveCache)
        {
            if (haveCache.TryGetValue(cmd, out var v)) return v;
            return haveCache[cmd] = Which(cmd) != null;
        }
    }

    static ProcessStartInfo Psi(IList<string> cmd, Dictionary<string, string>? env = null)
    {
        var psi = new ProcessStartInfo(cmd[0])
        {
            RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true,
            UseShellExecute = false, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        foreach (var a in cmd.Skip(1)) psi.ArgumentList.Add(a);
        psi.Environment["PATH"] = (Environment.GetEnvironmentVariable("PATH") ?? "/usr/bin:/bin") + ":/usr/sbin:/sbin";
        psi.Environment["LC_ALL"] = "C.UTF-8";
        if (env != null) foreach (var kv in env) psi.Environment[kv.Key] = kv.Value;
        return psi;
    }

    /// <summary>Run a command, return (rc, combined output). Never throws.</summary>
    public static (int Rc, string Out) Sh(IList<string> cmd, double timeout = 8, string? input = null, Dictionary<string, string>? env = null)
    {
        if (Which(cmd[0]) == null) return (127, $"{cmd[0]}: not installed");
        try
        {
            using var p = Process.Start(Psi(cmd, env))!;
            var sb = new StringBuilder();
            var gate = new object();
            var eof = new CountdownEvent(2);   // both streams closed; not disposed, a late callback may still signal
            var sw = Stopwatch.StartNew();
            p.OutputDataReceived += (_, e) => { if (e.Data == null) eof.Signal(); else lock (gate) sb.Append(e.Data).Append('\n'); };
            p.ErrorDataReceived += (_, e) => { if (e.Data == null) eof.Signal(); else lock (gate) sb.Append(e.Data).Append('\n'); };
            p.BeginOutputReadLine(); p.BeginErrorReadLine();
            if (input != null) p.StandardInput.Write(input);
            p.StandardInput.Close();
            int ms = (int)(timeout * 1000);
            if (!p.WaitForExit(ms))
            {
                try { p.Kill(true); } catch { }
                lock (gate) return (124, sb.ToString());
            }
            // Collect the remaining output, but a background child that inherited stdout must not
            // hold this call open past its timeout (the parameterless WaitForExit waits for it forever).
            eof.Wait(Math.Max(1000, ms - (int)sw.ElapsedMilliseconds));
            lock (gate) return (p.ExitCode, sb.ToString());
        }
        catch (Exception e) { return (1, e.Message); }
    }

    public static (int Rc, string Out) Sh(string cmd, double timeout = 8) => Sh(cmd.Split(' ', StringSplitOptions.RemoveEmptyEntries), timeout);

    public static List<string> LineBuf(List<string> cmd) => Have("stdbuf") ? new List<string> { "stdbuf", "-oL" }.Concat(cmd).ToList() : cmd;

    public static string ReadF(string path, string dflt = "")
    {
        try { return File.ReadAllText(path).Trim().TrimEnd('\0'); } catch { return dflt; }
    }

    public static List<string> Interfaces()
    {
        try { return Directory.GetDirectories("/sys/class/net").Select(System.IO.Path.GetFileName).OfType<string>().Where(n => n != "lo").OrderBy(n => n, StringComparer.Ordinal).ToList(); }
        catch { return new(); }
    }

    public sealed record LinkInfo(bool Exists, string Oper = "", bool Carrier = false, int? Speed = null, string Duplex = "", string Mac = "", string Mtu = "", bool Wireless = false);

    public static LinkInfo Link(string iface)
    {
        var b = $"/sys/class/net/{iface}";
        if (!Directory.Exists(b)) return new LinkInfo(false);
        int? speed = int.TryParse(ReadF(b + "/speed"), out var s) && s > 0 ? s : null;
        return new LinkInfo(true, ReadF(b + "/operstate", "unknown"), ReadF(b + "/carrier", "0") == "1", speed,
            ReadF(b + "/duplex"), ReadF(b + "/address"), ReadF(b + "/mtu"), Directory.Exists(b + "/wireless"));
    }

    public static JsonNode? Json(string text)
    {
        try { return JsonNode.Parse(text); } catch { return null; }
    }

    public static string S(JsonNode? n, string key, string dflt = "")
    {
        var v = n?[key];
        if (v is JsonValue jv) return jv.TryGetValue<string>(out var s) ? s : jv.ToJsonString();
        return dflt;
    }

    public static List<JsonObject> IpAddrs(string iface)
    {
        var (_, o) = Sh(new[] { "ip", "-j", "addr", "show", "dev", iface }, 3);
        var res = new List<JsonObject>();
        if (Json(o) is JsonArray arr)
            foreach (var ifc in arr)
                if (ifc?["addr_info"] is JsonArray ai)
                    foreach (var a in ai) if (a is JsonObject ao) res.Add(ao);
        return res;
    }

    public static string Ipv4Cidr(string iface)
    {
        foreach (var a in IpAddrs(iface))
            if (S(a, "family") == "inet") return $"{S(a, "local")}/{S(a, "prefixlen")}";
        return "";
    }

    public static string? DefaultGateway(string? iface = null)
    {
        var cmd = new List<string> { "ip", "-j", "route", "show", "default" };
        if (iface != null) { cmd.Add("dev"); cmd.Add(iface); }
        var (_, o) = Sh(cmd, 3);
        if (Json(o) is JsonArray arr)
            foreach (var r in arr) { var g = S(r, "gateway"); if (g != "") return g; }
        return null;
    }

    public static string? GatewayFor(string iface) => DefaultGateway(iface) ?? DefaultGateway(null);

    [GeneratedRegex(@"(?:\d{1,3}\.){3}\d{1,3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+")]
    public static partial Regex IpRe();

    public static bool IsIp(string s) => IPAddress.TryParse(s.Trim().Split('%')[0], out _) && (s.Contains('.') && s.Count(c => c == '.') == 3 || s.Contains(':'));

    public static List<string> DnsServers(string? iface = null)
    {
        var servers = new List<string>();
        foreach (var line in ReadF("/etc/resolv.conf").Split('\n'))
        {
            var p = line.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
            if (p.Length >= 2 && p[0] == "nameserver") servers.Add(p[1]);
        }
        if (servers.Count > 0 && !servers.All(s => s.StartsWith("127."))) return servers;
        var up = new List<string>();
        if (iface != null && Have("nmcli"))
        {
            var (_, o) = Sh(new[] { "nmcli", "-t", "-g", "IP4.DNS,IP6.DNS", "device", "show", iface }, 4);
            up = IpRe().Matches(o).Select(m => m.Value).Where(IsIp).ToList();
        }
        if (up.Count == 0 && Have("resolvectl"))
        {
            var cmd = new List<string> { "resolvectl", "dns" };
            if (iface != null) cmd.Add(iface);
            var (_, o) = Sh(cmd, 4);
            foreach (var line in o.Split('\n'))
                if (line.Contains(':'))
                    up.AddRange(line.Split(':', 2)[1].Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries).Where(IsIp));
        }
        return up.Count > 0 ? up : servers;
    }

    public static List<string> SearchDomains()
    {
        foreach (var line in ReadF("/etc/resolv.conf").Split('\n'))
        {
            var p = line.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
            if (p.Length > 0 && (p[0] == "search" || p[0] == "domain")) return p.Skip(1).ToList();
        }
        return new();
    }

    public static string ResolveAlias(string target, string iface)
    {
        var t = target.Trim();
        if (t.ToLowerInvariant() is "gateway" or "gw") return GatewayFor(iface) ?? t;
        return t;
    }

    static readonly Dictionary<string, string> oui = new();

    public static string OuiVendor(string? mac)
    {
        if (string.IsNullOrEmpty(mac) || mac.Length < 8) return "";
        var key = mac.ToUpperInvariant().Replace(':', '-')[..8];
        lock (oui)
        {
            if (oui.TryGetValue(key, out var v)) return v;
            try { if ((Convert.ToInt32(key[..2], 16) & 2) != 0) return oui[key] = "locally administered"; }
            catch { return ""; }
        }
        string val = "";
        foreach (var path in new[] { "/usr/share/ieee-data/oui.txt", "/usr/share/misc/oui.txt" })
        {
            try
            {
                foreach (var line in File.ReadLines(path))
                    if (line.StartsWith(key) && line.Contains("(hex)")) { val = line.Split("(hex)", 2)[1].Trim(); break; }
                if (val != "") break;
            }
            catch { }
        }
        lock (oui) oui[key] = val;
        return val;
    }

    // ---------------------------------------------------------------- jobs

    /// <summary>Common shape for background work screens watch: lines + running + version.</summary>
    public abstract class JobBase
    {
        public readonly Lines Lines = new();
        public volatile bool Running = true;
        public volatile int Version;
        public int? Rc;
        public virtual void Emit(string text, Rgb? colour = null) { Lines.Add(text, colour); Version++; }
        public abstract void Stop();
    }

    /// <summary>Run a command and collect its output lines in a background thread.</summary>
    public sealed class Job : JobBase
    {
        public readonly IList<string> Cmd;
        Process? proc;
        public int Pid => proc?.Id ?? 0;

        public Job(IList<string> cmd, Dictionary<string, string>? env = null)
        {
            Cmd = cmd;
            if (Which(cmd[0]) == null)
            {
                Lines.Add($"{cmd[0]}: not installed - run install.sh", T.BAD);
                Running = false; Rc = 127; return;
            }
            // setsid gives the command its own process group, so stop() reaches its children.
            var full = Have("setsid") ? new List<string> { "setsid" }.Concat(cmd).ToList() : cmd.ToList();
            try { proc = Process.Start(Psi(full, env)); }
            catch (Exception e) { Lines.Add(e.Message, T.BAD); Running = false; Rc = 127; return; }
            proc!.StandardInput.Close();
            int open = 2;
            // Both streams have closed. Wait for the exit code off this callback thread: WaitForExit()
            // also waits for these output callbacks to finish, so calling it here deadlocked and the
            // job never reported done (every command "timed out", Stop never took effect).
            void Done()
            {
                if (Interlocked.Decrement(ref open) != 0) return;
                Task.Run(() =>
                {
                    try { proc.WaitForExit(); Rc = proc.ExitCode; }
                    catch (Exception) { Rc ??= 1; }
                    Running = false; Version++;
                });
            }
            proc.OutputDataReceived += (_, e) => { if (e.Data == null) Done(); else { Lines.Add(e.Data.TrimEnd('\r'), null); Version++; } };
            proc.ErrorDataReceived += (_, e) => { if (e.Data == null) Done(); else { Lines.Add(e.Data.TrimEnd('\r'), null); Version++; } };
            proc.BeginOutputReadLine(); proc.BeginErrorReadLine();
        }

        public void Signal(int sig)
        {
            if (proc == null || !Running) return;
            Kill(-proc.Id, sig);
            Kill(proc.Id, sig);
        }

        public override void Stop() => Stop(SIGINT);

        public void Stop(int sig)
        {
            if (proc == null || !Running) return;
            Signal(sig);
            var p = proc;
            Task.Delay(2500).ContinueWith(_ => { if (Running) { Kill(-p.Id, SIGKILL); try { p.Kill(true); } catch { } } });
        }
    }

    /// <summary>Run fn(job) in a thread; fn calls job.Emit(text, colour).</summary>
    public class ThreadJob : JobBase
    {
        public volatile bool Cancel;
        public ThreadJob(Action<ThreadJob> fn, bool start = true)
        {
            if (start) Start(fn);
        }

        protected ThreadJob() { }

        protected void Start(Action<ThreadJob> fn)
        {
            new Thread(() =>
            {
                try { fn(this); Rc = 0; }
                catch (Exception e) { Emit($"Error: {e.Message}", T.BAD); Rc = 1; }
                Running = false; Version++;
            }) { IsBackground = true }.Start();
        }

        public override void Stop() => Cancel = true;

        /// <summary>Sleep in small steps; returns false once cancelled.</summary>
        public bool Sleep(double seconds)
        {
            var end = DateTime.UtcNow.AddSeconds(seconds);
            while (DateTime.UtcNow < end)
            {
                if (Cancel) return false;
                Thread.Sleep(Math.Min(100, Math.Max(1, (int)(end - DateTime.UtcNow).TotalMilliseconds)));
            }
            return !Cancel;
        }
    }

    // ---------------------------------------------------------------- interface discovery
    static readonly Dictionary<string, string> OnboardDrivers = new()
    {
        ["smsc95xx"] = "Onboard Ethernet", ["lan78xx"] = "Onboard Ethernet", ["bcmgenet"] = "Onboard Ethernet",
        ["macb"] = "Onboard Ethernet", ["brcmfmac"] = "Onboard Wi-Fi",
    };
    static readonly string[] VirtualPrefixes = { "lo", "docker", "veth", "br-", "virbr", "tun", "tap", "wg", "zt", "tailscale", "dummy", "bond", "p2p" };

    public sealed record IfaceInfo(string Name, string Kind, string Bus, string Driver, string Product, string Label);

    static string Real(string p)
    {
        try
        {
            var fi = new FileInfo(p);
            var t = fi.ResolveLinkTarget(true);
            if (t != null) return t.FullName;
            var di = new DirectoryInfo(p);
            var td = di.ResolveLinkTarget(true);
            return td?.FullName ?? System.IO.Path.GetFullPath(p);
        }
        catch { return p; }
    }

    public static string RealPath(string p) => Real(p);

    public static IfaceInfo IfaceDetails(string iface, string sysroot = "/sys/class/net")
    {
        var b = System.IO.Path.Combine(sysroot, iface);
        bool wireless = Directory.Exists(b + "/wireless") || File.Exists(b + "/phy80211") || Directory.Exists(b + "/phy80211");
        bool hasDev = Directory.Exists(b + "/device") || File.Exists(b + "/device");
        var dev = hasDev ? Real(b + "/device") : "";
        var driver = Directory.Exists(b + "/device/driver") ? System.IO.Path.GetFileName(Real(b + "/device/driver")) : "";
        var arptype = ReadF(b + "/type", "1");
        var kind = wireless ? "wifi" : (arptype == "1" && dev != "" ? "ethernet" : "other");
        string bus = OnboardDrivers.ContainsKey(driver) ? "onboard" : dev.Contains("/usb") ? "usb" : dev.Contains("/pci") ? "pci" : dev == "" ? "virtual" : "other";
        string product = "";
        if (bus == "usb" && dev != "")
        {
            var udev = System.IO.Path.GetDirectoryName(dev)!;
            var mfr = ReadF(udev + "/manufacturer");
            var prod = ReadF(udev + "/product");
            product = mfr != "" && prod.ToLowerInvariant().StartsWith(mfr.Split(' ')[0].ToLowerInvariant()) ? prod : $"{mfr} {prod}".Trim();
        }
        string label = kind == "wifi" ? (bus == "onboard" ? "Onboard Wi-Fi" : bus == "usb" ? "USB Wi-Fi" : "Wi-Fi")
            : kind == "ethernet" ? (bus == "onboard" ? "Onboard Ethernet" : bus == "usb" ? "USB Ethernet" : "Ethernet") : "Other";
        return new IfaceInfo(iface, kind, bus, driver, product, label);
    }

    public static List<IfaceInfo> ListIfaces(string sysroot = "/sys/class/net")
    {
        var outp = new List<IfaceInfo>();
        string[] names;
        try { names = Directory.GetFileSystemEntries(sysroot).Select(System.IO.Path.GetFileName).OfType<string>().OrderBy(n => n, StringComparer.Ordinal).ToArray(); }
        catch { return outp; }
        foreach (var n in names)
        {
            if (VirtualPrefixes.Any(n.StartsWith)) continue;
            var d = IfaceDetails(n, sysroot);
            if (d.Kind == "other" && d.Bus == "virtual") continue;
            outp.Add(d);
        }
        int Rank(string k) => k == "ethernet" ? 0 : k == "wifi" ? 1 : 2;
        int Busr(string b) => b == "onboard" ? 0 : b == "usb" ? 1 : b == "pci" ? 2 : 3;
        return outp.OrderBy(d => Rank(d.Kind)).ThenBy(d => Busr(d.Bus)).ThenBy(d => d.Name, StringComparer.Ordinal).ToList();
    }

    public static string PickAuto(List<IfaceInfo>? ifaces = null, string sysroot = "/sys/class/net")
    {
        ifaces ??= ListIfaces(sysroot);
        bool Carrier(string n) => ReadF($"{sysroot}/{n}/carrier", "0") == "1";
        var wired = ifaces.Where(d => d.Kind == "ethernet").Select(d => d.Name).ToList();
        var wifi = ifaces.Where(d => d.Kind == "wifi").Select(d => d.Name).ToList();
        foreach (var n in wired) if (Carrier(n)) return n;
        foreach (var n in wifi) if (Carrier(n) && Ipv4Cidr(n) != "") return n;
        if (wired.Count > 0) return wired[0];
        if (wifi.Count > 0) return wifi[0];
        return "eth0";
    }

    public static bool IsWireless(string iface) =>
        Directory.Exists($"/sys/class/net/{iface}/wireless") || Directory.Exists($"/sys/class/net/{iface}/phy80211") || File.Exists($"/sys/class/net/{iface}/phy80211");

    public static (bool Ok, string Message) RenewDhcp(string iface)
    {
        if (Have("nmcli"))
        {
            var (rc, o) = Sh(new[] { "nmcli", "device", "reapply", iface }, 15);
            if (rc != 0) (rc, o) = Sh(new[] { "nmcli", "device", "connect", iface }, 30);
            var t = o.Trim();
            return (rc == 0, t != "" ? t.Split('\n').Last() : "nmcli done");
        }
        if (Have("dhcpcd")) { var (rc, _) = Sh(new[] { "dhcpcd", "-n", iface }, 20); return (rc == 0, "dhcpcd rebind requested"); }
        if (Have("dhclient"))
        {
            Sh(new[] { "dhclient", "-r", iface }, 10);
            var (rc, _) = Sh(new[] { "dhclient", "-1", iface }, 30);
            return (rc == 0, rc == 0 ? "dhclient renewed" : "dhclient failed");
        }
        return (false, "no DHCP client found");
    }

    public sealed record Neigh(string Ip, string Mac, string State);

    public static List<Neigh> IpNeigh(string? iface = null)
    {
        var cmd = new List<string> { "ip", "-j", "-4", "neigh", "show" };
        if (iface != null) { cmd.Add("dev"); cmd.Add(iface); }
        var (_, o) = Sh(cmd, 3);
        var res = new List<Neigh>();
        if (Json(o) is JsonArray arr)
            foreach (var n in arr)
            {
                var st = n?["state"];
                string state = st is JsonArray sa && sa.Count > 0 ? sa[0]!.ToString() : st?.ToString() ?? "";
                res.Add(new Neigh(S(n, "dst"), S(n, "lladdr"), state));
            }
        return res;
    }

    // ---------------------------------------------------------------- practical throughput
    static readonly Dictionary<double, double> LinkPractical = new() { [10] = 9.4, [100] = 94, [1000] = 940, [2500] = 2350, [5000] = 4700, [10000] = 9400 };
    static readonly Dictionary<double, double> UsbPractical = new() { [1.5] = 1, [12] = 8, [480] = 300, [5000] = 3200, [10000] = 6400, [20000] = 12800 };

    public static (double Mbps, string Version)? UsbLink(string iface, string sysroot = "/sys/class/net")
    {
        var dev = System.IO.Path.Combine(sysroot, iface, "device");
        if (!Directory.Exists(dev) && !File.Exists(dev)) return null;
        var d = Real(dev);
        if (!d.Contains("/usb")) return null;
        while (!string.IsNullOrEmpty(d) && d != System.IO.Path.GetDirectoryName(d))
        {
            var name = System.IO.Path.GetFileName(d);
            if (!name.Contains(':') && File.Exists(System.IO.Path.Combine(d, "speed")))
            {
                if (double.TryParse(ReadF(System.IO.Path.Combine(d, "speed")), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var s))
                    return (s, ReadF(System.IO.Path.Combine(d, "version")).Trim());
                return null;
            }
            d = System.IO.Path.GetDirectoryName(d) ?? "";
        }
        return null;
    }

    public static bool Usb3PortsAvailable(string devroot = "/sys/bus/usb/devices")
    {
        try
        {
            foreach (var n in Directory.GetFileSystemEntries(devroot).Select(System.IO.Path.GetFileName))
                if (n!.StartsWith("usb") && double.TryParse(ReadF(System.IO.Path.Combine(devroot, n, "speed"), "0"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var s) && s >= 5000)
                    return true;
        }
        catch { }
        return false;
    }

    public static string G(double v) => v.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture);

    public static (double? Mbps, string Note, string Tip) PracticalMax(string iface, int? speed, string sysroot = "/sys/class/net", string devroot = "/sys/bus/usb/devices")
    {
        if (speed is not int sp || sp == 0) return (null, "", "");
        double linkCap = LinkPractical.TryGetValue(sp, out var lc) ? lc : Math.Round(sp * 0.94);
        var usb = UsbLink(iface, sysroot);
        if (usb == null) return (linkCap, $"≈{G(linkCap)} Mbps", "");
        double usbCap = UsbPractical.TryGetValue(usb.Value.Mbps, out var uc) ? uc : usb.Value.Mbps * 0.6;
        string gen = usb.Value.Mbps switch { 480 => "USB 2.0", 5000 => "USB 3", 10000 => "USB 3 (10 Gb/s)", 12 => "USB 1.1", _ => $"USB {G(usb.Value.Mbps)} Mb/s" };
        double cap; string note;
        if (usbCap < linkCap) { cap = usbCap; note = $"≈{G(cap)} Mbps: limited by its {gen} connection"; }
        else { cap = linkCap; note = $"≈{G(cap)} Mbps (via {gen})"; }
        string tip = "";
        if (usb.Value.Mbps <= 480 && sp >= 1000 && usb.Value.Version.StartsWith("3") && Usb3PortsAvailable(devroot))
            tip = "This adapter supports USB 3 but is in a USB 2.0 port: move it to a blue USB 3 port.";
        return (cap, note, tip);
    }

    // ---------------------------------------------------------------- small helpers used by tools
    public static string F(double v, string fmt) => v.ToString(fmt, System.Globalization.CultureInfo.InvariantCulture);
    public static double? ParseD(string? s) =>
        double.TryParse(s, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var d) ? d : null;
    public static int? ParseI(string? s) => int.TryParse(s, out var i) ? i : null;
}
