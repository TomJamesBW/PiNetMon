using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

public sealed class Bss
{
    public string Bssid = "?", Ssid = "", Security = "", Band = "?", Std = "";
    public double Freq;
    public double? Signal;
    public bool Associated;
    public int? Stations, Util, Gen;
    public int Width = 20, Channel;
    public object Plain() => new { bssid = Bssid, ssid = Ssid, freq = Freq, signal = Signal, associated = Associated, stations = Stations, util = Util, width = Width, gen = Gen, security = Security, channel = Channel, band = Band, std = Std };
}

public sealed class WifiCaps
{
    public Dictionary<string, (int Enabled, int Total)> Bands = new();
    public int? Gen;
    public string Std = "", Summary = "", BandText = "";
    public bool SixGhz, SixGhzUsable;
    public Dictionary<string, (List<int> Enabled, List<int> Disabled)> Channels = new();
    public object Plain() => new { bands = Bands.ToDictionary(k => k.Key, k => new { enabled = k.Value.Enabled, total = k.Value.Total }), gen = Gen, std = Std, summary = Summary, six_ghz = SixGhz, six_ghz_usable = SixGhzUsable, band_text = BandText, channels = Channels.ToDictionary(k => k.Key, k => new { enabled = k.Value.Enabled, disabled = k.Value.Disabled }) };
}

public sealed class WifiLink
{
    public bool Connected;
    public string Bssid = "", Ssid = "", Band = "", TxRate = "", RxRate = "", Std = "";
    public double Freq;
    public int? Channel, Signal, Gen;
    public object Plain() => new { connected = Connected, bssid = Bssid, ssid = Ssid, freq = Freq, channel = Channel, band = Band, signal = Signal, tx_rate = TxRate, rx_rate = RxRate, gen = Gen, std = Std };
}

public sealed class WifiGroup
{
    public string Ssid = "", Label = "", Security = "", Std = "";
    public List<Bss> Aps = new();
    public bool Connected;
    public double? Signal;
    public List<string> Bands = new();
    public List<int> Channels = new();
}

/// <summary>Wi-Fi helpers: scanning, link stats, radio enable, connect/disconnect (wifi.py).</summary>
public static class WifiTool
{
    public static readonly Dictionary<string, string> ScanOutput = new(), LinkOutput = new();

    public static int FreqToChannel(double fr)
    {
        int f = (int)Math.Round(fr);
        if (f == 2484) return 14;
        if (f >= 2412 && f <= 2472) return (f - 2407) / 5;
        if (f >= 5000 && f <= 5900) return (f - 5000) / 5;
        if (f >= 5955 && f <= 7115) return (f - 5950) / 5;
        return 0;
    }

    public static string BandOf(double f) => f < 3000 ? "2.4 GHz" : f < 5925 ? "5 GHz" : "6 GHz";

    public static string StdName(int? gen, string band = "", double freq = 0)
    {
        if (gen == null) return freq == 0 ? "" : band == "5 GHz" ? "802.11a" : "802.11b/g";
        if (gen == 6 && band == "6 GHz") return "Wi-Fi 6E";
        return gen switch { 7 => "Wi-Fi 7", 6 => "Wi-Fi 6", 5 => "Wi-Fi 5", 4 => "Wi-Fi 4", _ => "" };
    }

    sealed class PhyBand { public bool Ht, Vht, He, Eht; public List<double> Freqs = new(); public int Enabled; public List<int> On = new(), Off = new(); }

    public static WifiCaps ParseIwPhy(string output)
    {
        var bands = new List<PhyBand>();
        PhyBand? cur = null;
        bool inFreq = false;
        foreach (var raw in output.Split('\n'))
        {
            int depth = raw.Length - raw.TrimStart('\t').Length;
            var s = raw.Trim();
            if (depth == 1)
            {
                var m = Regex.Match(s, @"^Band (\d+):");
                cur = m.Success ? new PhyBand() : null;
                if (cur != null) bands.Add(cur);
                inFreq = false;
                continue;
            }
            if (cur == null || depth < 2) continue;
            if (depth == 2)
            {
                inFreq = s.StartsWith("Frequencies:");
                if (s.StartsWith("HT Max RX") || s.StartsWith("HT TX/RX MCS") || s.StartsWith("Capabilities: 0x")) cur.Ht = true;
                else if (s.StartsWith("VHT Capabilities")) cur.Vht = true;
                else if (s.StartsWith("HE Iftypes") || s.StartsWith("HE MAC Capabilities")) cur.He = true;
                else if (s.StartsWith("EHT Iftypes") || s.StartsWith("EHT MAC Capabilities")) cur.Eht = true;
                continue;
            }
            if (inFreq && s.StartsWith("*"))
            {
                var fm = Regex.Match(s, @"^\*\s+([\d.]+) MHz(?:\s*\[(\d+)\])?");
                if (fm.Success)
                {
                    double f = N.ParseD(fm.Groups[1].Value) ?? 0;
                    int ch = fm.Groups[2].Success ? int.Parse(fm.Groups[2].Value) : FreqToChannel(f);
                    cur.Freqs.Add(f);
                    if (!s.Contains("disabled")) { cur.Enabled++; cur.On.Add(ch); } else cur.Off.Add(ch);
                }
            }
            else if (s.StartsWith("HE MAC Capabilities") || s.StartsWith("HE PHY")) cur.He = true;
            else if (s.StartsWith("EHT MAC Capabilities") || s.StartsWith("EHT PHY")) cur.Eht = true;
        }
        var caps = new WifiCaps();
        foreach (var b in bands)
        {
            if (b.Freqs.Count == 0) continue;
            var name = BandOf(b.Freqs[0]);
            caps.Bands[name] = (b.Enabled, b.Freqs.Count);
            caps.Channels[name] = (b.On, b.Off);
            int? g = b.Eht ? 7 : b.He ? 6 : b.Vht ? 5 : b.Ht ? 4 : null;
            if (g != null && (caps.Gen == null || g > caps.Gen)) caps.Gen = g;
        }
        bool hasSix = caps.Bands.TryGetValue("6 GHz", out var six);
        caps.SixGhz = hasSix;
        caps.SixGhzUsable = hasSix && six.Enabled > 0;
        caps.Std = caps.Gen != null ? StdName(caps.Gen, hasSix ? "6 GHz" : "", 1) : "";
        var usable = new[] { "2.4 GHz", "5 GHz", "6 GHz" }.Where(b => caps.Bands.TryGetValue(b, out var v) && v.Enabled > 0).ToList();
        caps.BandText = usable.Count > 0 ? string.Join("/", usable.Select(b => b.Split(' ')[0])) + " GHz" : "no usable bands";
        caps.Summary = $"{(caps.Std != "" ? caps.Std : "Wi-Fi")} · {caps.BandText}";
        if (hasSix && six.Enabled == 0) caps.Summary += " (6 GHz blocked by country setting)";
        return caps;
    }

    static readonly Dictionary<string, WifiCaps> capsCache = new();

    public static WifiCaps AdapterCaps(string iface)
    {
        lock (capsCache) if (capsCache.TryGetValue(iface, out var c)) return c;
        var phy = N.ReadF($"/sys/class/net/{iface}/phy80211/name");
        var caps = new WifiCaps();
        if (phy != "" && N.Have("iw"))
        {
            var (rc, o) = N.Sh(new[] { "iw", "phy", phy, "info" }, 5);
            if (rc == 0) caps = ParseIwPhy(o);
        }
        lock (capsCache) capsCache[iface] = caps;
        return caps;
    }

    sealed class RegSection { public string? Country; public List<double[]> Ranges = new(); public bool SelfManaged; }

    static Dictionary<string, RegSection> RegSections(string output)
    {
        string section = "global";
        var found = new Dictionary<string, RegSection>();
        foreach (var raw in output.Split('\n'))
        {
            var s = raw.Trim();
            var m = Regex.Match(s, @"^(phy#\d+)");
            if (s == "global" || m.Success)
            {
                section = m.Success ? m.Groups[1].Value : "global";
                if (m.Success) { if (!found.ContainsKey(section)) found[section] = new(); found[section].SelfManaged = s.Contains("self-managed"); }
                continue;
            }
            m = Regex.Match(s, @"^country (\w\w):");
            if (m.Success && (!found.TryGetValue(section, out var sec0) || sec0.Country == null))
            {
                if (!found.ContainsKey(section)) found[section] = new();
                found[section].Country = m.Groups[1].Value;
                continue;
            }
            m = Regex.Match(s, @"^\(([\d.]+) - ([\d.]+) @");
            if (m.Success && found.TryGetValue(section, out var sec))
                sec.Ranges.Add(new[] { N.ParseD(m.Groups[1].Value) ?? 0, N.ParseD(m.Groups[2].Value) ?? 0 });
        }
        return found;
    }

    static string? PhyKey(string? phy) => string.IsNullOrEmpty(phy) ? null : phy.StartsWith("phy") ? "phy#" + phy[3..] : phy;

    static RegSection RegEntry(string output, string? phy = null)
    {
        var found = RegSections(output);
        if (phy != null && PhyKey(phy) is string k && found.TryGetValue(k, out var own) && own.SelfManaged) return own;
        return found.GetValueOrDefault("global") ?? new RegSection();
    }

    public static string ParseIwReg(string output, string? phy = null) => RegEntry(output, phy).Country ?? "";

    public static string ParseIwPhyCountry(string output, string? phy)
    {
        if (phy == null || PhyKey(phy) is not string k || !RegSections(output).TryGetValue(k, out var own) || own.SelfManaged || own.Country == ParseIwReg(output, phy)) return "";
        return own.Country ?? "";
    }

    public static List<double[]> ParseIwRegRanges(string output, string? phy = null) => RegEntry(output, phy).Ranges;

    static (string Out, string? Phy) RegGet(string iface)
    {
        if (!N.Have("iw")) return ("", null);
        var (rc, o) = N.Sh(new[] { "iw", "reg", "get" }, 5);
        return rc == 0 ? (o, N.ReadF($"/sys/class/net/{iface}/phy80211/name")) : ("", null);
    }

    public static string RegCountry(string iface) { var (o, phy) = RegGet(iface); return o != "" ? ParseIwReg(o, phy) : ""; }

    public static readonly int[] ApChannels5 = { 36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140, 144, 149, 153, 157, 161, 165 };
    static readonly Dictionary<string, int[]> FirmwareGaps = new() { ["brcmfmac"] = new[] { 149, 153, 157, 161, 165 } };

    public static List<int> Unscannable(Dictionary<string, (List<int> Enabled, List<int> Disabled)>? channels, List<double[]>? ranges = null, string band = "5 GHz")
    {
        if (band != "5 GHz" || channels == null || channels.Count == 0) return new();
        bool Permitted(int ch)
        {
            double lo = 5000 + 5 * ch - 10, hi = 5000 + 5 * ch + 10;
            return ranges == null || ranges.Count == 0 || ranges.Any(r => r[0] <= lo && hi <= r[1]);
        }
        var usable = channels.TryGetValue(band, out var rec) ? rec.Enabled.ToHashSet() : new HashSet<int>();
        return ApChannels5.Where(c => Permitted(c) && !usable.Contains(c)).ToList();
    }

    public static Dictionary<string, object?> AdapterIdentity(string iface)
    {
        var d = N.IfaceDetails(iface);
        var caps = AdapterCaps(iface);
        var (o, phy) = RegGet(iface);
        var ranges = o != "" ? ParseIwRegRanges(o, phy) : new();
        var ident = new Dictionary<string, object?>
        {
            ["iface"] = iface, ["mac"] = N.ReadF($"/sys/class/net/{iface}/address").ToLowerInvariant(), ["label"] = d.Label, ["bus"] = d.Bus,
            ["driver"] = d.Driver, ["product"] = d.Product, ["std"] = caps.Std, ["bands"] = caps.BandText,
            ["country"] = o != "" ? ParseIwReg(o, phy) : "",
            ["channels"] = caps.Channels.ToDictionary(k => k.Key, k => new Dictionary<string, List<int>> { ["enabled"] = k.Value.Enabled, ["disabled"] = k.Value.Disabled }),
        };
        var rc = o != "" ? ParseIwPhyCountry(o, phy) : "";
        if (rc != "") ident["radio_country"] = rc;
        if (caps.Channels.Count > 0)
        {
            var gaps = Unscannable(caps.Channels, ranges);
            var empty = new Dictionary<string, (List<int>, List<int>)> { ["5 GHz"] = (new List<int>(), new List<int>()) };
            var allowed = Unscannable(empty, ranges);
            var firmware = FirmwareGaps.GetValueOrDefault(d.Driver, Array.Empty<int>()).Where(c => !gaps.Contains(c) && allowed.Contains(c)).ToList();
            ident["unscannable"] = new Dictionary<string, List<int>> { ["5 GHz"] = gaps.Concat(firmware).OrderBy(x => x).ToList() };
            if (firmware.Count > 0) ident["unscannable_reason"] = "firmware";
        }
        return ident;
    }

    public static string ChannelRanges(IEnumerable<int> chs)
    {
        var outp = new List<string>();
        var run = new List<int>();
        void Flush() { if (run.Count > 0) outp.Add(run.Count == 1 ? run[0].ToString() : $"{run[0]}–{run[^1]}"); }
        foreach (var c in chs.OrderBy(x => x))
        {
            int step = c > 14 ? 4 : 1;
            if (run.Count > 0 && c - run[^1] == step) { run.Add(c); continue; }
            Flush();
            run = new List<int> { c };
        }
        Flush();
        return string.Join(", ", outp);
    }

    public static List<string> WirelessIfaces() => N.ListIfaces().Where(d => d.Kind == "wifi").Select(d => d.Name).ToList();

    // ------------------------------------------------------------------ radio state
    public static string RadioState(string iface)
    {
        bool soft = false, hard = false;
        var dir = $"/sys/class/net/{iface}/phy80211";
        string[] rf = Directory.Exists(dir) ? Directory.GetDirectories(dir, "rfkill*") : Array.Empty<string>();
        foreach (var d in rf) { soft |= N.ReadF(d + "/soft", "0") == "1"; hard |= N.ReadF(d + "/hard", "0") == "1"; }
        if (rf.Length == 0 && N.Have("rfkill"))
        {
            var (_, o) = N.Sh(new[] { "rfkill", "list", "wifi" }, 3);
            soft = o.Contains("Soft blocked: yes"); hard = o.Contains("Hard blocked: yes");
        }
        return hard ? "hard" : soft ? "soft" : "ok";
    }

    public static (bool Ok, string Message) EnableRadio(string iface, string country)
    {
        var msgs = new List<string>();
        if (country != "")
        {
            if (N.Have("raspi-config"))
            {
                var (rc, _) = N.Sh(new[] { "raspi-config", "nonint", "do_wifi_country", country }, 20);
                msgs.Add($"country {country} " + (rc == 0 ? "set" : "failed (raspi-config)"));
            }
            else
            {
                var (rc, _) = N.Sh(new[] { "iw", "reg", "set", country }, 5);
                msgs.Add($"country {country} " + (rc == 0 ? "set" : "failed"));
            }
        }
        N.Sh(new[] { "rfkill", "unblock", "wifi" }, 5);
        if (N.Have("nmcli")) N.Sh(new[] { "nmcli", "radio", "wifi", "on" }, 5);
        N.Sh(new[] { "ip", "link", "set", iface, "up" }, 5);
        Thread.Sleep(1000);
        var st = RadioState(iface);
        msgs.Add(st == "ok" ? "radio on" : $"still blocked ({st})");
        return (st == "ok", string.Join(", ", msgs));
    }

    // ------------------------------------------------------------------ scanning
    static string Security(bool rsn, bool wpa, bool privacy, List<string> auth)
    {
        var a = string.Join(" ", auth);
        if (rsn)
        {
            if (a.Contains("802.1X")) return a.Contains("SAE") ? "WPA3-Ent" : "WPA2-Ent";
            if (a.Contains("SAE") && a.Contains("PSK")) return "WPA2/WPA3";
            if (a.Contains("SAE")) return "WPA3";
            if (a.Contains("OWE")) return "OWE";
            return wpa ? "WPA/WPA2" : "WPA2";
        }
        if (wpa) return a.Contains("802.1X") ? "WPA-Ent" : "WPA";
        return privacy ? "WEP" : "Open";
    }

    /// <summary>iw prints non-ASCII SSID bytes as \xNN escapes; decode them as UTF-8.</summary>
    public static string Unescape(string s)
    {
        try
        {
            var bytes = new List<byte>();
            for (int i = 0; i < s.Length; i++)
            {
                if (s[i] == '\\' && i + 3 < s.Length && s[i + 1] == 'x' && Uri.IsHexDigit(s[i + 2]) && Uri.IsHexDigit(s[i + 3]))
                { bytes.Add(Convert.ToByte(s.Substring(i + 2, 2), 16)); i += 3; }
                else if (s[i] == '\\' && i + 1 < s.Length && s[i + 1] == '\\') { bytes.Add((byte)'\\'); i++; }
                else bytes.AddRange(System.Text.Encoding.UTF8.GetBytes(s[i].ToString()));
            }
            return System.Text.Encoding.UTF8.GetString(bytes.ToArray());
        }
        catch { return s; }
    }

    public static List<Bss> ParseIwScan(string output)
    {
        var nets = new List<Bss>();
        Bss? cur = null;
        bool rsn = false, wpa = false, priv = false, ht = false, vht = false, he = false, eht = false;
        var auth = new List<string>();
        void Finish()
        {
            if (cur == null) return;
            cur.Gen = eht ? 7 : he ? 6 : vht ? 5 : ht ? 4 : null;
            cur.Security = Security(rsn, wpa, priv, auth);
            cur.Channel = cur.Freq != 0 ? FreqToChannel(cur.Freq) : 0;
            cur.Band = cur.Freq != 0 ? BandOf(cur.Freq) : "?";
            cur.Std = StdName(cur.Gen, cur.Band, cur.Freq);
            nets.Add(cur);
        }
        foreach (var raw in output.Split('\n'))
        {
            if (raw.StartsWith("BSS "))
            {
                Finish();
                var m = Regex.Match(raw, @"BSS ([0-9a-f:]{17})");
                cur = new Bss { Bssid = m.Success ? m.Groups[1].Value : "?", Associated = raw.Contains("associated") };
                rsn = wpa = priv = ht = vht = he = eht = false;
                auth = new List<string>();
                continue;
            }
            if (cur == null) continue;
            var s = raw.Trim();
            if (s.StartsWith("freq:")) cur.Freq = N.ParseD(s.Split(' ', StringSplitOptions.RemoveEmptyEntries)[1]) ?? 0;
            else if (s.StartsWith("signal:")) cur.Signal = N.ParseD(s.Split(' ', StringSplitOptions.RemoveEmptyEntries)[1]);
            else if (s.StartsWith("SSID:")) cur.Ssid = Unescape(s[5..].Trim());
            else if (s.StartsWith("capability:")) priv = s.Contains("Privacy");
            else if (s.StartsWith("RSN:")) rsn = true;
            else if (s.StartsWith("WPA:")) wpa = true;
            else if (s.Contains("Authentication suites:")) auth.Add(s.Split(':', 2)[1]);
            else if (s.Contains("station count:")) cur.Stations = N.ParseI(s.Split(':')[1].Trim());
            else if (s.Contains("channel utilisation:") || s.Contains("channel utilization:"))
            {
                var ab = s.Split(':')[1].Trim().Split('/');
                if (ab.Length == 2 && int.TryParse(ab[0], out var a) && int.TryParse(ab[1], out var b) && b > 0) cur.Util = (int)Math.Round(100.0 * a / b);
            }
            else if (s.Contains("secondary channel offset:") && (s.Contains("above") || s.Contains("below"))) cur.Width = Math.Max(cur.Width, 40);
            else if (s.StartsWith("HT capabilities:") || s.StartsWith("HT operation:")) ht = true;
            else if (s.StartsWith("VHT capabilities:") || s.StartsWith("VHT operation:")) vht = true;
            else if (s.StartsWith("HE capabilities:") || s.StartsWith("HE operation:") || s.StartsWith("HE Operation:")) he = true;
            else if (s.StartsWith("EHT capabilities:") || s.StartsWith("EHT operation:") || s.StartsWith("EHT Operation:")) eht = true;
            else if (Regex.Match(s, @"channel width: (160|320) ?MHz") is { Success: true } wm) cur.Width = Math.Max(cur.Width, int.Parse(wm.Groups[1].Value));
            else if (Regex.IsMatch(s, @"\* channel width: [123] "))
            {
                var d = Regex.Match(s, @"width: (\d)").Groups[1].Value;
                cur.Width = Math.Max(cur.Width, d == "2" ? 160 : 80);
            }
        }
        Finish();
        return nets;
    }

    static List<string> NmSplit(string line) => Regex.Split(line, @"(?<!\\):").Select(p => p.Replace("\\:", ":")).ToList();

    public static List<Bss> ParseNmcliScan(string output)
    {
        var nets = new List<Bss>();
        foreach (var line in output.Split('\n'))
        {
            var p = NmSplit(line);
            if (p.Count < 7) continue;
            var (inuse, bssid, ssid, chan, freq, sig, sec) = (p[0], p[1], p[2], p[3], p[4], p[5], p[6]);
            var fr = N.ParseD(freq.Split(' ')[0]);
            if (fr == null || !int.TryParse(sig, out var pct)) continue;
            string secure;
            if (sec.Trim() is "" or "--") secure = "Open";
            else if (sec.Contains("802.1X")) secure = "WPA2-Ent";
            else if (sec.Contains("WPA3") && sec.Contains("WPA2")) secure = "WPA2/WPA3";
            else if (sec.Contains("WPA3")) secure = "WPA3";
            else if (sec.Contains("WPA2")) secure = "WPA2";
            else if (sec.Contains("WPA")) secure = "WPA";
            else secure = sec;
            nets.Add(new Bss
            {
                Bssid = bssid.ToLowerInvariant(), Ssid = ssid, Freq = fr.Value, Channel = int.TryParse(chan, out var ch) ? ch : FreqToChannel(fr.Value),
                Band = BandOf(fr.Value), Signal = pct / 2.0 - 100, Associated = inuse.Trim() == "*", Security = secure,
            });
        }
        return nets;
    }

    /// <summary>Returns (BSS list, error or null). flush drops cached results (surveys).</summary>
    public static (List<Bss>, string?) Scan(string iface, bool flush = false)
    {
        N.Sh(new[] { "ip", "link", "set", iface, "up" }, 5);
        string? err = null;
        if (N.Have("iw"))
        {
            for (int attempt = 0; attempt < 4; attempt++)
            {
                var cmd = new List<string> { "iw", "dev", iface, "scan" };
                if (flush) cmd.Add("flush");
                var (rc, o) = N.Sh(cmd, 25);
                lock (ScanOutput) ScanOutput[iface] = "$ iw dev " + iface + " scan\n" + o;
                if (rc == 0) return (ParseIwScan(o), null);
                err = o.Trim() != "" ? o.Trim().Split('\n').Last() : $"iw rc {rc}";
                if (o.ToLowerInvariant().Contains("busy")) { Thread.Sleep(1500); continue; }
                break;
            }
        }
        if (N.Have("nmcli"))
        {
            var (rc, o) = N.Sh(new[] { "nmcli", "-t", "-f", "IN-USE,BSSID,SSID,CHAN,FREQ,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", iface, "--rescan", "yes" }, 30);
            lock (ScanOutput) ScanOutput[iface] = "$ nmcli device wifi list\n" + o;
            if (rc == 0) return (ParseNmcliScan(o), null);
            err = o.Trim() != "" ? o.Trim() : err;
        }
        return (new List<Bss>(), err ?? "no scanner available (install iw)");
    }

    public static List<WifiGroup> GroupBySsid(IEnumerable<Bss> bss, string? connectedBssid = null)
    {
        var groups = new Dictionary<string, WifiGroup>();
        var order = new List<string>();
        foreach (var b in bss)
        {
            var key = b.Ssid != "" ? b.Ssid : $"(hidden {b.Bssid[^Math.Min(8, b.Bssid.Length)..]})";
            if (!groups.TryGetValue(key, out var g)) { groups[key] = g = new WifiGroup { Ssid = b.Ssid, Label = key }; order.Add(key); }
            g.Aps.Add(b);
            if (b.Associated || connectedBssid != null && b.Bssid == connectedBssid) g.Connected = true;
        }
        var outp = new List<WifiGroup>();
        foreach (var key in order)
        {
            var g = groups[key];
            g.Aps = g.Aps.OrderBy(b => -(b.Signal ?? -200)).ToList();
            g.Signal = g.Aps[0].Signal;
            g.Security = g.Aps[0].Security;
            g.Bands = g.Aps.Select(b => b.Band).Distinct().OrderBy(x => x).ToList();
            g.Channels = g.Aps.Select(b => b.Channel).Distinct().OrderBy(x => x).ToList();
            var gens = g.Aps.Where(b => b.Gen != null).ToList();
            g.Std = gens.Count > 0 ? gens.OrderByDescending(b => b.Gen).ThenByDescending(b => b.Band == "6 GHz").First().Std : "";
            outp.Add(g);
        }
        return outp.OrderBy(g => !g.Connected).ThenBy(g => -(g.Signal ?? -200)).ToList();
    }

    // ------------------------------------------------------------------ link / station info
    public static WifiLink ParseIwLink(string output)
    {
        var d = new WifiLink();
        foreach (var line in output.Split('\n'))
        {
            var s = line.Trim();
            var m = Regex.Match(s, @"^Connected to ([0-9a-f:]{17})");
            if (m.Success) { d.Connected = true; d.Bssid = m.Groups[1].Value; }
            else if (s.StartsWith("SSID:")) d.Ssid = Unescape(s[5..].Trim());
            else if (s.StartsWith("freq:")) { d.Freq = N.ParseD(s.Split(' ', StringSplitOptions.RemoveEmptyEntries)[1]) ?? 0; d.Channel = FreqToChannel(d.Freq); d.Band = BandOf(d.Freq); }
            else if (s.StartsWith("signal:")) d.Signal = (int?)(N.ParseD(s.Split(' ', StringSplitOptions.RemoveEmptyEntries)[1]));
            else if (s.StartsWith("tx bitrate:"))
            {
                d.TxRate = s.Split(':', 2)[1].Trim();
                var r = d.TxRate;
                d.Gen = r.Contains("EHT-MCS") ? 7 : r.Contains("HE-MCS") ? 6 : r.Contains("VHT-MCS") ? 5 : r.Contains("MCS") ? 4 : null;
            }
            else if (s.StartsWith("rx bitrate:")) d.RxRate = s.Split(':', 2)[1].Trim();
        }
        if (d.Connected) d.Std = StdName(d.Gen, d.Band, d.Freq);
        return d;
    }

    public static WifiLink Link(string iface)
    {
        if (!N.Have("iw")) return new WifiLink();
        var (_, o) = N.Sh(new[] { "iw", "dev", iface, "link" }, 4);
        lock (LinkOutput) LinkOutput[iface] = "$ iw dev " + iface + " link\n" + o;
        return ParseIwLink(o);
    }

    public static List<(string Label, string Value)> StationInfo(string iface)
    {
        var kv = new List<(string, string)>();
        var want = new Dictionary<string, string>
        {
            ["signal avg"] = "Signal avg", ["tx bitrate"] = "TX rate", ["rx bitrate"] = "RX rate", ["tx retries"] = "TX retries", ["tx failed"] = "TX failed",
            ["beacon loss"] = "Beacon loss", ["connected time"] = "Connected", ["expected throughput"] = "Expected thrpt", ["inactive time"] = "Inactive",
        };
        var (_, o) = N.Sh(new[] { "iw", "dev", iface, "station", "dump" }, 4);
        foreach (var line in o.Split('\n'))
            if (line.Contains(':'))
            {
                var p = line.Trim().Split(':', 2);
                if (want.TryGetValue(p[0], out var label)) kv.Add((label, p[1].Trim()));
            }
        (_, o) = N.Sh(new[] { "iw", "dev", iface, "info" }, 4);
        foreach (var line in o.Split('\n'))
        {
            var s = line.Trim();
            if (s.StartsWith("channel")) kv.Add(("Channel", s.Replace("channel ", "")));
            else if (s.StartsWith("txpower")) kv.Add(("TX power", s.Split(' ', 2)[1]));
        }
        (_, o) = N.Sh(new[] { "iw", "reg", "get" }, 4);
        var m = Regex.Match(o, @"country (\w\w)");
        if (m.Success) kv.Add(("Reg. country", m.Groups[1].Value));
        return kv;
    }

    // ------------------------------------------------------------------ connect
    public static HashSet<string> SavedNetworks()
    {
        if (!N.Have("nmcli")) return new();
        var (_, o) = N.Sh(new[] { "nmcli", "-t", "-f", "NAME,TYPE", "connection", "show" }, 5);
        return o.Split('\n').Where(l => l.Contains("802-11-wireless")).Select(l => NmSplit(l)[0]).ToHashSet();
    }

    static string? WaitIp(N.ThreadJob job, string iface, int secs = 25)
    {
        for (int i = 0; i < secs; i++)
        {
            if (job.Cancel) return null;
            var ip = N.Ipv4Cidr(iface);
            if (ip != "" && Link(iface).Connected) return ip;
            Thread.Sleep(1000);
        }
        return null;
    }

    public static bool Connect(N.ThreadJob job, string iface, string ssid, string? password = null, bool hidden = false)
    {
        job.Emit($"Connecting {iface} to '{ssid}'…", T.ACCENT);
        if (N.Have("nmcli"))
        {
            List<string> cmd;
            if (string.IsNullOrEmpty(password) && SavedNetworks().Contains(ssid))
                cmd = new() { "nmcli", "--wait", "30", "connection", "up", "id", ssid, "ifname", iface };
            else
            {
                N.Sh(new[] { "nmcli", "device", "wifi", "rescan", "ifname", iface }, 10);
                Thread.Sleep(2000);
                cmd = new() { "nmcli", "--wait", "30", "device", "wifi", "connect", ssid, "ifname", iface };
                if (!string.IsNullOrEmpty(password)) { cmd.Add("password"); cmd.Add(password); }
                if (hidden) { cmd.Add("hidden"); cmd.Add("yes"); }
            }
            var (rc, o) = N.Sh(cmd, 45);
            var msg = o.Trim() != "" ? o.Trim().Split('\n').Last() : "";
            if (rc != 0)
            {
                if (o.Contains("Secrets were required") || o.Contains("802-11-wireless-security")) msg = "wrong password (or WPA mode not supported)";
                job.Emit($"Failed: {(msg != "" ? msg : "rc " + rc)}", T.BAD);
                return false;
            }
            job.Emit(msg != "" ? msg : "Associated", T.DIM);
        }
        else if (N.Have("wpa_cli"))
        {
            string Wc(params string[] a) => N.Sh(new[] { "wpa_cli", "-i", iface }.Concat(a).ToList(), 8).Out.Trim();
            var nid = Wc("add_network").Split('\n').Last();
            if (!nid.All(char.IsDigit) || nid == "") { job.Emit("wpa_supplicant is not running on this interface", T.BAD); return false; }
            Wc("set_network", nid, "ssid", $"\"{ssid}\"");
            if (!string.IsNullOrEmpty(password)) Wc("set_network", nid, "psk", $"\"{password}\"");
            else Wc("set_network", nid, "key_mgmt", "NONE");
            if (hidden) Wc("set_network", nid, "scan_ssid", "1");
            Wc("select_network", nid);
            Wc("save_config");
            job.Emit("Configured via wpa_supplicant", T.DIM);
        }
        else { job.Emit("Neither NetworkManager nor wpa_supplicant found", T.BAD); return false; }
        var ipa = WaitIp(job, iface);
        if (ipa != null)
        {
            var lk = Link(iface);
            job.Emit($"Connected: {ipa}  ·  {lk.Signal?.ToString() ?? "?"} dBm  ch {lk.Channel?.ToString() ?? "?"}", T.GOOD);
            return true;
        }
        job.Emit("Associated but no IP address yet (DHCP?)", T.WARN);
        return false;
    }

    public static bool Disconnect(string iface)
    {
        if (N.Have("nmcli")) return N.Sh(new[] { "nmcli", "device", "disconnect", iface }, 15).Rc == 0;
        if (N.Have("wpa_cli")) return N.Sh(new[] { "wpa_cli", "-i", iface, "disconnect" }, 8).Rc == 0;
        return N.Sh(new[] { "iw", "dev", iface, "disconnect" }, 8).Rc == 0;
    }

    public static bool Forget(string ssid) => N.Have("nmcli") && N.Sh(new[] { "nmcli", "connection", "delete", "id", ssid }, 10).Rc == 0;
}
