using System.Collections;
using System.Text;
using PiNetMon.Core;
using PiNetMon.Native;

namespace PiNetMon.Tools;

public sealed class BtClass
{
    public string Kind = "le";
    public List<string> Tags = new();
    public Dictionary<string, object?>? Beacon;
    public string Vendor = "", DevType = "";
    public bool Tracker;
}

public sealed record BtAdapter(string Path, string Hci, string Address, string Name, bool Powered, string Bus)
{
    public string Label => (Bus switch { "usb" => "USB", "onboard" => "Onboard", _ => "Adapter" }) + " " + Hci;
}

/// <summary>Bluetooth discovery via BlueZ over our own D-Bus client, plus advert/beacon decoding (bluetooth.py).</summary>
public static class Bt
{
    const string BaseUuid = "-0000-1000-8000-00805f9b34fb";

    static readonly Dictionary<int, string> Companies = new()
    {
        [0x0000] = "Ericsson", [0x0001] = "Nokia", [0x0002] = "Intel", [0x0003] = "IBM", [0x0006] = "Microsoft", [0x000A] = "Qualcomm (CSR)",
        [0x000D] = "Texas Instruments", [0x000F] = "Broadcom", [0x001D] = "Qualcomm", [0x0030] = "STMicroelectronics", [0x0046] = "MediaTek",
        [0x004C] = "Apple", [0x0059] = "Nordic Semiconductor", [0x005D] = "Realtek", [0x0075] = "Samsung", [0x0087] = "Garmin", [0x009E] = "Bose",
        [0x00C4] = "LG Electronics", [0x00E0] = "Google", [0x0118] = "Radius Networks", [0x012D] = "Sony", [0x0131] = "Cypress", [0x0157] = "Huami",
        [0x0171] = "Amazon", [0x02E5] = "Espressif", [0x038F] = "Xiaomi", [0x0499] = "Ruuvi",
    };

    static readonly Dictionary<int, string> Uuid16Names = new()
    {
        [0x1800] = "Generic Access", [0x1801] = "Generic Attribute", [0x180A] = "Device Information", [0x180D] = "Heart Rate", [0x180F] = "Battery",
        [0x1809] = "Health Thermometer", [0x1812] = "HID", [0x1816] = "Cycling Speed/Cadence", [0x1818] = "Cycling Power", [0x1819] = "Location/Navigation",
        [0x181A] = "Environmental Sensing", [0x181C] = "User Data", [0x1101] = "Serial Port", [0x1105] = "OBEX Push", [0x1106] = "OBEX File Transfer",
        [0x1108] = "Headset", [0x110A] = "Audio Source", [0x110B] = "Audio Sink", [0x110C] = "A/V Remote Target", [0x110E] = "A/V Remote Control",
        [0x1112] = "Headset AG", [0x1115] = "PANU", [0x1116] = "NAP", [0x111E] = "Handsfree", [0x111F] = "Handsfree AG", [0x112F] = "Phonebook Access",
        [0x1132] = "Message Access", [0x1200] = "PnP Information", [0x1203] = "Generic Audio", [0xFEAA] = "Eddystone", [0xFD6F] = "Exposure Notification",
        [0xFE2C] = "Google Fast Pair", [0xFEED] = "Tile", [0xFD5A] = "Samsung SmartTag", [0xFE9F] = "Google", [0xFCD2] = "BTHome", [0xFE95] = "Xiaomi",
        [0xFD44] = "Apple (Find My accessory)", [0xFE03] = "Amazon",
    };

    static readonly Dictionary<int, string> TrackerUuids = new() { [0xFEED] = "Tile tracker", [0xFD5A] = "Samsung SmartTag", [0xFD44] = "Find My accessory" };
    static readonly Dictionary<int, string> AppleTypes = new()
    {
        [0x02] = "iBeacon", [0x05] = "AirDrop", [0x07] = "AirPods/Beats", [0x09] = "AirPlay target", [0x0A] = "AirPlay source", [0x0C] = "Handoff",
        [0x0D] = "Hotspot", [0x0E] = "Hotspot", [0x0F] = "Nearby action", [0x10] = "Nearby info", [0x12] = "Find My",
    };
    static readonly Dictionary<int, string> MajorClass = new()
    {
        [0] = "Miscellaneous", [1] = "Computer", [2] = "Phone", [3] = "Network AP", [4] = "Audio/Video", [5] = "Peripheral", [6] = "Imaging",
        [7] = "Wearable", [8] = "Toy", [9] = "Health", [31] = "Uncategorised",
    };
    static readonly Dictionary<int, string> Appearance = new()
    {
        [0] = "Unknown", [1] = "Phone", [2] = "Computer", [3] = "Watch", [4] = "Clock", [5] = "Display", [6] = "Remote control", [7] = "Eyeglasses",
        [8] = "Tag", [9] = "Keyring", [10] = "Media player", [11] = "Barcode scanner", [12] = "Thermometer", [13] = "Heart rate sensor",
        [14] = "Blood pressure", [15] = "HID device", [16] = "Glucose meter", [17] = "Running sensor", [18] = "Cycling sensor", [21] = "Control device",
        [22] = "Network device", [23] = "Sensor", [31] = "Pulse oximeter", [32] = "Weight scale", [33] = "Personal mobility", [37] = "Audio sink",
        [38] = "Audio source", [41] = "Wearable audio", [42] = "Hearing aid",
    };
    static readonly string[] UrlSchemes = { "http://www.", "https://www.", "http://", "https://" };
    static readonly string[] UrlExp = { ".com/", ".org/", ".edu/", ".net/", ".info/", ".biz/", ".gov/", ".com", ".org", ".edu", ".net", ".info", ".biz", ".gov" };

    public static int? Uuid16(string u)
    {
        u = u.ToLowerInvariant();
        return u.EndsWith(BaseUuid) && u.StartsWith("0000") ? Convert.ToInt32(u[4..8], 16) : null;
    }

    public static string UuidName(string u) => Uuid16(u) is int n ? $"0x{n:X4} {Uuid16Names.GetValueOrDefault(n, "")}".Trim() : u;
    public static string Company(int cid) => Companies.GetValueOrDefault(cid, $"Company 0x{cid:X4}");
    static string Hexs(byte[] b, int n = 24) { var h = Convert.ToHexString(b).ToLowerInvariant(); return h.Length <= n * 2 ? h : h[..(n * 2)] + "…"; }

    /// <summary>Log-distance path-loss estimate in metres (very approximate indoors).</summary>
    public static double? Distance(double? rssi, double? txAt1m, double n = 2.0) =>
        rssi == null || txAt1m == null ? null : Math.Round(Math.Pow(10, (txAt1m.Value - rssi.Value) / (10 * n)), 1, MidpointRounding.ToEven);

    // ------------------------------------------------------------------ beacon decoders
    static string Hex(byte[] d, int a, int b) => Convert.ToHexString(d, a, b - a).ToLowerInvariant();

    public static Dictionary<string, object?>? DecodeIBeacon(byte[] d)
    {
        if (d.Length >= 23 && d[0] == 0x02 && d[1] == 0x15)
        {
            var u = Hex(d, 2, 18);
            return new() { ["type"] = "iBeacon", ["uuid"] = $"{u[..8]}-{u[8..12]}-{u[12..16]}-{u[16..20]}-{u[20..]}", ["major"] = d[18] << 8 | d[19], ["minor"] = d[20] << 8 | d[21], ["power"] = (int)(sbyte)d[22] };
        }
        return null;
    }

    public static Dictionary<string, object?>? DecodeAltBeacon(byte[] d) =>
        d.Length >= 24 && d[0] == 0xBE && d[1] == 0xAC ? new() { ["type"] = "AltBeacon", ["id"] = Hex(d, 2, 22), ["power"] = (int)(sbyte)d[22] } : null;

    public static Dictionary<string, object?>? DecodeEddystone(byte[] d)
    {
        if (d.Length == 0) return null;
        int ft = d[0];
        if (ft == 0x00 && d.Length >= 18) return new() { ["type"] = "Eddystone-UID", ["namespace"] = Hex(d, 2, 12), ["instance"] = Hex(d, 12, 18), ["power"] = (sbyte)d[1] - 41 };
        if (ft == 0x10 && d.Length >= 3)
        {
            var url = new StringBuilder(d[2] < UrlSchemes.Length ? UrlSchemes[d[2]] : "?");
            foreach (var c in d[3..]) url.Append(c < UrlExp.Length ? UrlExp[c] : ((char)c).ToString());
            return new() { ["type"] = "Eddystone-URL", ["url"] = url.ToString(), ["power"] = (sbyte)d[1] - 41 };
        }
        if (ft == 0x20 && d.Length >= 14 && d[1] == 0)
        {
            int mv = d[2] << 8 | d[3];
            short temp = (short)(d[4] << 8 | d[5]);
            uint cnt = (uint)(d[6] << 24 | d[7] << 16 | d[8] << 8 | d[9]), secs = (uint)(d[10] << 24 | d[11] << 16 | d[12] << 8 | d[13]);
            return new() { ["type"] = "Eddystone-TLM", ["battery_mv"] = mv, ["temp_c"] = temp == -32768 ? null : Math.Round(temp / 256.0, 1), ["adv_count"] = (long)cnt, ["uptime_s"] = (long)(secs / 10) };
        }
        if (ft == 0x40 && d.Length >= 10) return new() { ["type"] = "Eddystone-EID", ["eid"] = Hex(d, 2, 10) };
        return new() { ["type"] = $"Eddystone frame 0x{ft:x2}" };
    }

    // ------------------------------------------------------------------ props helpers
    public static string Str(Dictionary<string, object?> p, string k) => p.TryGetValue(k, out var v) && v != null ? v.ToString()! : "";
    public static long? Num(Dictionary<string, object?> p, string k) => p.TryGetValue(k, out var v) && v != null && v is not string && v is IConvertible ? Convert.ToInt64(v) : null;
    public static bool Flag(Dictionary<string, object?> p, string k) => p.TryGetValue(k, out var v) && v is bool b && b;

    public static Dictionary<int, byte[]> Mfr(Dictionary<string, object?> p) =>
        p.TryGetValue("ManufacturerData", out var v) && v is IDictionary d ? d.Entries().ToDictionary(e => Convert.ToInt32(e.Key), e => e.Value as byte[] ?? Array.Empty<byte>()) : new();

    public static Dictionary<string, byte[]> Svc(Dictionary<string, object?> p) =>
        p.TryGetValue("ServiceData", out var v) && v is IDictionary d ? d.Entries().ToDictionary(e => e.Key.ToString()!, e => e.Value as byte[] ?? Array.Empty<byte>()) : new();

    public static List<string> Uuids(Dictionary<string, object?> p) =>
        p.TryGetValue("UUIDs", out var v) && v is IEnumerable e && v is not string ? e.Cast<object?>().Select(x => x?.ToString() ?? "").ToList() : new();

    public static BtClass Classify(Dictionary<string, object?> p)
    {
        var md = Mfr(p); var sd = Svc(p); var uuids = Uuids(p);
        var c = new BtClass();
        foreach (var (cid, data) in md)
        {
            c.Vendor = Company(cid);
            var b = (cid == 0x004C ? DecodeIBeacon(data) : null) ?? DecodeAltBeacon(data);
            if (b != null) c.Beacon = b;
            if (cid == 0x004C && data.Length > 0)
            {
                if (AppleTypes.TryGetValue(data[0], out var t) && t != "iBeacon") c.Tags.Add("Apple " + t);
                if (data[0] == 0x12) c.Tags.Add("tracker");
            }
            if (cid == 0x0006 && data.Length > 0 && data[0] == 1) c.Tags.Add("Windows device");
            if (cid == 0x0006 && data.Length > 0 && data[0] == 3) c.Tags.Add("Swift Pair");
        }
        foreach (var (u, data) in sd)
        {
            var n = Uuid16(u);
            if (n == 0xFEAA && DecodeEddystone(data) is { } e) c.Beacon = e;
            if (n is int k && TrackerUuids.TryGetValue(k, out var tn)) { c.Tags.Add(tn); c.Tags.Add("tracker"); }
            if (n == 0xFD6F) c.Tags.Add("Exposure Notification");
        }
        foreach (var u in uuids)
            if (Uuid16(u) is int k && TrackerUuids.TryGetValue(k, out var tn) && !c.Tags.Contains(tn)) { c.Tags.Add(tn); c.Tags.Add("tracker"); }
        if (c.Beacon != null) c.Tags.Insert(0, (string)c.Beacon["type"]!);
        bool hasClass = p.ContainsKey("Class");
        c.Kind = hasClass && (md.Count > 0 || sd.Count > 0) ? "dual" : hasClass ? "classic" : "le";
        if (c.Vendor == "" && Str(p, "AddressType") == "public") c.Vendor = N.OuiVendor(Str(p, "Address"));
        if (Num(p, "Class") is long cls) { int major = (int)(cls >> 8) & 0x1F; c.DevType = MajorClass.GetValueOrDefault(major, $"class {major}"); }
        else if (Num(p, "Appearance") is long ap) c.DevType = Appearance.GetValueOrDefault((int)(ap >> 6), $"appearance {ap}");
        else c.DevType = Str(p, "Icon").Replace("-", " ");
        c.Tags = c.Tags.Distinct().ToList();
        c.Tracker = c.Tags.Contains("tracker");
        return c;
    }

    public static double? TxAt1m(Dictionary<string, object?> p, BtClass c)
    {
        if (c.Beacon != null && c.Beacon.TryGetValue("power", out var pw) && pw != null) return Convert.ToDouble(pw);
        return Num(p, "TxPower") is long tx ? tx - 41 : null;
    }

    /// <summary>Full (label, value) list for the detail screen.</summary>
    public static List<(string, string)> Details(Dictionary<string, object?> p, BtClass c)
    {
        var kv = new List<(string, string)>();
        void Add(string k, object? v) => kv.Add((k, v?.ToString() ?? "None"));
        var addr = Str(p, "Address");
        Add("Address", $"{(addr != "" ? addr : "None")} ({(p.ContainsKey("AddressType") ? Str(p, "AddressType") : "?")})");
        if (Str(p, "AddressType") == "random" && addr.Length >= 2)
        {
            int top = Convert.ToInt32(addr[..2], 16) >> 6;
            Add("Random type", top switch { 3 => "static", 1 => "resolvable private (rotates)", 0 => "non-resolvable private", _ => "?" });
        }
        var name = Str(p, "Name"); var alias = Str(p, "Alias");
        if (name != "") Add("Name", name);
        if (alias != "" && alias != name && alias.Replace("-", ":") != addr) Add("Alias", alias);
        Add("Radio", c.Kind switch { "le" => "Bluetooth Low Energy", "classic" => "Classic (BR/EDR)", _ => "Dual mode" });
        if (c.Vendor != "") Add("Vendor", c.Vendor);
        if (c.DevType != "") Add("Device type", c.DevType);
        if (Num(p, "Class") is long cls) Add("Class", $"0x{cls:x6}");
        if (Num(p, "Appearance") is long ap) Add("Appearance", $"0x{ap:x4}");
        if (Num(p, "TxPower") is long tx) Add("TX power", $"{tx} dBm");
        foreach (var k in new[] { "Paired", "Bonded", "Trusted", "Connected", "Blocked" }) if (Flag(p, k)) Add(k, "yes");
        var b = c.Beacon;
        if (b != null)
        {
            var type = (string)b["type"]!;
            kv.Add(("", "")); kv.Add(("── " + type, ""));
            foreach (var (k, v) in b)
            {
                if (k is "type" or "tlm" || type == "Eddystone-TLM") continue;
                var label = k == "uuid" ? "UUID" : char.ToUpper(k[0]) + k[1..].Replace("_", " ");
                Add(label, k == "power" ? $"{v} dBm @1m" : v);
            }
            var t = b.GetValueOrDefault("tlm") as Dictionary<string, object?> ?? (type == "Eddystone-TLM" ? b : null);
            if (t != null)
            {
                Add("Battery", $"{t["battery_mv"]} mV");
                Add("Temperature", t["temp_c"] != null ? $"{t["temp_c"]} °C" : "n/a");
                Add("Adverts sent", t["adv_count"]);
                long up = Convert.ToInt64(t["uptime_s"]);
                Add("Uptime", $"{up / 86400}d {up % 86400 / 3600}h");
            }
        }
        var uuids = Uuids(p);
        if (uuids.Count > 0) { kv.Add(("", "")); kv.Add(($"── Services ({uuids.Count})", "")); foreach (var u in uuids) Add("", UuidName(u)); }
        foreach (var (cid, data) in Mfr(p))
        {
            kv.Add(("", "")); kv.Add(("── Manufacturer data", ""));
            Add("Company", $"{Company(cid)} (0x{cid:X4})");
            if (cid == 0x004C && data.Length > 0) Add("Apple type", AppleTypes.GetValueOrDefault(data[0], $"0x{data[0]:x2}"));
            Add("Data", Hexs(data));
        }
        foreach (var (u, data) in Svc(p))
        {
            kv.Add(("", "")); kv.Add(("── Service data", ""));
            Add("Service", UuidName(u));
            Add("Data", Hexs(data));
        }
        return kv;
    }

    // ------------------------------------------------------------------ adapters
    /// <summary>'usb' for dongles, 'onboard' for UART/SDIO-attached radios (Pi 3B: serial0), else 'other'.</summary>
    public static string ClassifyAdapter(string devpath, string driver = "")
    {
        if (devpath.Contains("/usb")) return "usb";
        if (devpath.Contains("serial") || devpath.Contains("uart") || devpath.Contains("mmc") || driver.StartsWith("hci_uart")) return "onboard";
        return "other";
    }

    static string RealPath(string p)
    {
        try { var fi = new FileInfo(p); return fi.ResolveLinkTarget(true)?.FullName ?? Path.GetFullPath(p); }
        catch { return ""; }
    }

    public static string AdapterBus(string hci, string sysroot = "/sys/class/bluetooth")
    {
        var b = Path.Combine(sysroot, hci);
        var dev = Path.Exists(b + "/device") ? RealPath(b + "/device") : "";
        var drv = Path.Exists(b + "/device/driver") ? Path.GetFileName(RealPath(b + "/device/driver")) : "";
        return ClassifyAdapter(dev, drv);
    }

    public static (BtAdapter?, string) ChooseAdapter(List<BtAdapter> adapters, string pref = "auto")
    {
        if (adapters.Count == 0) return (null, "no adapter");
        string note = "";
        if (pref != "" && pref != "auto")
        {
            var a = adapters.FirstOrDefault(x => x.Address.Equals(pref, StringComparison.OrdinalIgnoreCase));
            if (a != null) return (a, "");
            note = $"{pref} not present, using auto";
        }
        var usb = adapters.Where(a => a.Bus == "usb").ToList();
        return ((usb.Count > 0 ? usb : adapters)[0], note);
    }

    /// <summary>Recursively turn D-Bus values into plain .NET values.</summary>
    public static object? Plain(object? v) => v switch
    {
        Variant var => Plain(var.Value),
        ObjPath op => op.Value,
        byte[] b => b,
        IDictionary d => d.Entries().ToDictionary(e => e.Key is ushort or uint or short or int or byte ? (object)Convert.ToInt32(e.Key) : e.Key.ToString()!, e => Plain(e.Value)),
        List<object?> l => l.Select(Plain).ToList(),
        short or ushort or byte or uint => Convert.ToInt32(v),
        _ => v,
    };

    public static Dictionary<string, Dictionary<string, Dictionary<string, object?>>> ManagedObjects(DBus bus)
    {
        var objs = (IDictionary)bus.Call("org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")[0]!;
        var o = new Dictionary<string, Dictionary<string, Dictionary<string, object?>>>();
        foreach (DictionaryEntry e in objs)
        {
            var ifs = new Dictionary<string, Dictionary<string, object?>>();
            foreach (DictionaryEntry i in (IDictionary)e.Value!)
                ifs[i.Key.ToString()!] = ((IDictionary)i.Value!).Entries().ToDictionary(x => x.Key.ToString()!, x => Plain(x.Value));
            o[e.Key.ToString()!] = ifs;
        }
        return o;
    }

    public static List<BtAdapter> AdaptersFrom(Dictionary<string, Dictionary<string, Dictionary<string, object?>>> objs)
    {
        var o = new List<BtAdapter>();
        foreach (var (path, ifs) in objs)
        {
            if (!ifs.TryGetValue("org.bluez.Adapter1", out var a)) continue;
            var hci = path.Split('/')[^1];
            o.Add(new BtAdapter(path, hci, a.TryGetValue("Address", out var ad) ? ad?.ToString() ?? "?" : "?", a.TryGetValue("Name", out var nm) ? nm?.ToString() ?? hci : hci,
                a.TryGetValue("Powered", out var pw) && pw is bool pb && pb, AdapterBus(hci)));
        }
        return o.OrderBy(a => a.Hci, StringComparer.Ordinal).ToList();
    }

    /// <summary>Adapters known to BlueZ.</summary>
    public static List<BtAdapter> ListAdapters()
    {
        try { using var bus = DBus.System(); return AdaptersFrom(ManagedObjects(bus)); }
        catch { return new(); }
    }

    public static string DevicePath(string adapterPath, string address) => $"{adapterPath}/dev_{address.ToUpperInvariant().Replace(':', '_')}";
}

public sealed class BtDevice
{
    public Dictionary<string, object?> Props;
    public double First, Last;
    public List<(double T, int V)> RssiHist = new();
    public int Updates = 1;
    public BtClass Cls;

    public BtDevice(Dictionary<string, object?> props)
    {
        Props = props;
        First = Last = Now();
        if (Bt.Num(props, "RSSI") is long r) RssiHist.Add((First, (int)r));
        Cls = Bt.Classify(props);
    }

    public static double Now() => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;

    static string Sig(Dictionary<string, object?> p) =>
        string.Join(";", Bt.Mfr(p).Select(k => k.Key + "=" + Convert.ToHexString(k.Value))) + "|" + string.Join(";", Bt.Svc(p).Select(k => k.Key + "=" + Convert.ToHexString(k.Value)));

    public bool Update(Dictionary<string, object?> props)
    {
        var old = Props;
        Props = props;
        var rssi = Bt.Num(props, "RSSI");
        bool changed = rssi != Bt.Num(old, "RSSI") || Sig(props) != Sig(old);
        if (changed)
        {
            Last = Now();
            Updates++;
            if (rssi != null) { RssiHist.Add((Last, (int)rssi)); if (RssiHist.Count > 300) RssiHist.RemoveRange(0, RssiHist.Count - 300); }
            var prev = Cls.Beacon;
            Cls = Bt.Classify(props);
            MergeEddystone(prev);
        }
        return changed;
    }

    /// <summary>Eddystone beacons rotate UID/URL and TLM frames; BlueZ only keeps the latest one.</summary>
    void MergeEddystone(Dictionary<string, object?>? prev)
    {
        var cur = Cls.Beacon;
        if (prev == null || cur == null || !((string)prev["type"]!).StartsWith("Eddystone")) return;
        var ct = (string)cur["type"]!;
        if (ct == "Eddystone-TLM" && (string)prev["type"]! != "Eddystone-TLM")
        {
            var merged = new Dictionary<string, object?>(prev) { ["tlm"] = cur };
            Cls.Beacon = merged;
            Cls.Tags = new[] { (string)merged["type"]! }.Concat(Cls.Tags.Where(t => t != ct)).ToList();
        }
        else if (ct != "Eddystone-TLM" && prev.TryGetValue("tlm", out var tlm)) cur["tlm"] = tlm;
    }

    public int? Rssi => Bt.Num(Props, "RSSI") is long r ? (int)r : null;

    public string Name
    {
        get
        {
            var n = Bt.Str(Props, "Name");
            if (n != "") return n;
            var a = Bt.Str(Props, "Alias");
            return a != "" && !a.Replace("-", ":").Equals(Bt.Str(Props, "Address"), StringComparison.OrdinalIgnoreCase) ? a : "";
        }
    }

    public string Address => Bt.Str(Props, "Address") is { Length: > 0 } a ? a : "?";
}

public sealed class BtScanner
{
    const string Bluez = "org.bluez";
    readonly string transport, pref;
    public List<BtAdapter> Adapters = new();
    public string Note = "";
    public Dictionary<string, BtDevice> Devices = new();
    public readonly object Gate = new();
    public string? Error;
    public BtAdapter? Adapter;
    public volatile bool Cancel;
    public volatile int Version;
    public double Started = BtDevice.Now();
    public volatile string Status = "starting";
    public volatile string? Focus;   // address polled several times a second by the Find screen
    Thread? thread;

    public BtScanner(string transport = "auto", string adapterPref = "auto") { this.transport = transport; pref = adapterPref; }

    public bool IsAlive => thread?.IsAlive ?? false;
    public void Start() { thread = new Thread(Run) { IsBackground = true, Name = "bt-scan" }; thread.Start(); }
    public void Stop() => Cancel = true;
    public void Join(int ms) => thread?.Join(ms);

    public List<BtDevice> Snapshot() { lock (Gate) return Devices.Values.ToList(); }
    public BtDevice? Get(string addr) { lock (Gate) return Devices.GetValueOrDefault(addr); }
    public void Clear() { lock (Gate) Devices = new(); Started = BtDevice.Now(); Version++; }

    void Ingest(Dictionary<string, object?> p)
    {
        var addr = Bt.Str(p, "Address");
        if (addr == "") return;
        lock (Gate)
        {
            if (Devices.TryGetValue(addr, out var d)) { if (d.Update(p)) Version++; }
            else if (Bt.Num(p, "RSSI") != null) { Devices[addr] = new BtDevice(p); Version++; }   // seen during this scan, not just cached
        }
    }

    void Fail(string msg) { Error = msg; Status = "error"; Version++; }

    void Run()
    {
        DBus bus;
        Dictionary<string, Dictionary<string, Dictionary<string, object?>>> objs;
        try { bus = DBus.System(); }
        catch (Exception e) { Fail("D-Bus unavailable: " + e.Message); return; }
        try
        {
            try { objs = Bt.ManagedObjects(bus); }
            catch (DBusException e) { Fail("BlueZ not running: " + e.Short + " (sudo systemctl enable --now bluetooth)"); return; }
            Adapters = Bt.AdaptersFrom(objs);
            var (chosen, note) = Bt.ChooseAdapter(Adapters, pref);
            Note = note;
            if (chosen == null) { Fail("No Bluetooth adapter found (check 'rfkill list' / hciuart / dongle)"); return; }
            var apath = chosen.Path;
            Adapter = chosen;
            Version++;
            try
            {
                if (bus.GetProp(Bluez, apath, "org.bluez.Adapter1", "Powered") is not true)
                {
                    N.Sh(new[] { "rfkill", "unblock", "bluetooth" }, 5);
                    bus.SetProp(Bluez, apath, "org.bluez.Adapter1", "Powered", Variant.B(true));
                    Thread.Sleep(1000);
                }
            }
            catch (DBusException e) { Fail("Cannot power on adapter: " + e.Message.Split(':')[^1].Trim()); return; }
            try
            {
                bus.Call(Bluez, apath, "org.bluez.Adapter1", "SetDiscoveryFilter", "a{sv}",
                    new object?[] { new Dictionary<string, Variant> { ["Transport"] = Variant.S(transport), ["DuplicateData"] = Variant.B(true) } });
            }
            catch (DBusException) { }
            try { bus.Call(Bluez, apath, "org.bluez.Adapter1", "StartDiscovery"); }
            catch (DBusException e) when (!e.Name.Contains("InProgress")) { Fail("Discovery failed: " + e.Short); return; }
            catch (DBusException) { }
            Status = "scanning";
            Version++;
            double nextFull = 0;
            try
            {
                while (!Cancel)
                {
                    var focus = Focus;
                    if (BtDevice.Now() >= nextFull)
                    {
                        nextFull = BtDevice.Now() + 1;
                        foreach (var (path, ifs) in Bt.ManagedObjects(bus))
                        {
                            if (!path.StartsWith(apath + "/")) continue;
                            if (ifs.TryGetValue("org.bluez.Device1", out var d)) Ingest(d);
                        }
                    }
                    else if (focus != null && Get(focus) != null)
                    {
                        // Find mode: read just the target between full sweeps, for a livelier meter.
                        try
                        {
                            var all = bus.GetAll(Bluez, Bt.DevicePath(apath, focus), "org.bluez.Device1");
                            Ingest(all.ToDictionary(k => k.Key, k => Bt.Plain(k.Value)));
                        }
                        catch (DBusException) { }   // device object can vanish briefly; the full sweep recovers
                    }
                    for (int i = 0; i < (focus != null ? 2 : 10) && !Cancel; i++) Thread.Sleep(100);
                }
            }
            catch (DBusException e) { Fail("D-Bus error: " + e.Name); }
            catch (IOException e) { Fail("D-Bus error: " + e.Message); }
            finally
            {
                try { bus.Call(Bluez, apath, "org.bluez.Adapter1", "StopDiscovery"); } catch { }
                if (Status == "scanning") Status = "stopped";
                Version++;
            }
        }
        finally { bus.Dispose(); }
    }
}
