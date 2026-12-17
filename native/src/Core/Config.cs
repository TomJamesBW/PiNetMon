using System.Text.Json;
using System.Text.Json.Nodes;

namespace PiNetMon.Core;

/// <summary>JSON config at /etc/netmon/config.json (falls back to ~/.config). Same keys and file as the Python build.</summary>
public sealed class Config
{
    public const string DefaultPath = "/etc/netmon/config.json";
    public string Path;
    public JsonObject Data;
    readonly object gate = new();

    static readonly string Defaults = """
    {
      "autotest_site": "", "autotest_outlet": "", "autotest_technician": "", "autotest_notes": "",
      "autotest_interface": "auto", "autotest_profile": "quick", "autotest_profiles": [],
      "autotest_storage": {"kind": "local"}, "usb_report_reader": true,
      "device_name": "", "interface": "auto", "framebuffer": "auto", "fb_vsync": true,
      "rotation": "landscape", "touch_device": "auto", "calibration": null,
      "ping_target": "1.1.1.1", "ping_presets": ["gateway", "1.1.1.1", "8.8.8.8", "google.com"],
      "cable_nvp": 69, "mtu_target": "1.1.1.1", "ntp_target": "", "nat_target": "", "m365_tenant": "",
      "meraki_target": "", "proxy_target": "", "egress_target": "", "snmp_target": "", "snmp_community": "public", "snmp_find": "",
      "duplicate_target": "", "connectivity_target": "example.com", "trace_target": "1.1.1.1",
      "dns_name": "google.com", "dns_extra_servers": ["1.1.1.1", "8.8.8.8", "9.9.9.9"],
      "iperf_server": "", "iperf_port": 5201, "iperf_duration": 10,
      "speed_engine": "auto", "speed_duration": 10, "port_listen_seconds": 65, "wifi_country": "GB",
      "portscan_target": "gateway", "portscan_custom": "", "portspoof_custom": "", "netscan_target": "auto", "ip_static": {},
      "dhcp_server": "", "capture_filter": "", "capture_max_mb": 1024, "capture_drive": "",
      "wol_targets": [], "screensaver_minutes": 5, "bt_adapter": "auto",
      "survey_name": "", "survey_grid": "", "survey_order": "snake", "survey_samples": 3,
      "survey_storage": {"kind": "local"}
    }
    """;

    public Config(string? path = null)
    {
        Path = path ?? Environment.GetEnvironmentVariable("NETMON_CONFIG") ?? DefaultPath;
        Data = JsonNode.Parse(Defaults)!.AsObject();
        var home = System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".config/netmon/config.json");
        foreach (var p in new[] { Path, home })
        {
            try
            {
                if (!File.Exists(p)) continue;
                var loaded = JsonNode.Parse(File.ReadAllText(p))?.AsObject();
                if (loaded != null)
                    foreach (var kv in loaded.ToList()) Data[kv.Key] = kv.Value?.DeepClone();
                Path = p;
                break;
            }
            catch (Exception e) { Console.Error.WriteLine($"netmon: config error in {p}: {e.Message}"); break; }
        }
    }

    public static Config InMemory()
    {
        var c = new Config("/nonexistent/netmon-preview.json") { ReadOnly = true };
        return c;
    }

    public bool ReadOnly;

    public JsonNode? Get(string key) { lock (gate) return Data[key]; }

    public string Str(string key, string dflt = "")
    {
        var n = Get(key);
        if (n is JsonValue v)
        {
            if (v.TryGetValue<string>(out var s)) return s;
            return v.ToJsonString().Trim('"');
        }
        return dflt;
    }

    public int Int(string key, int dflt = 0)
    {
        var n = Get(key);
        if (n is JsonValue v)
        {
            if (v.TryGetValue<int>(out var i)) return i;
            if (v.TryGetValue<double>(out var d)) return (int)d;
            if (v.TryGetValue<string>(out var s) && int.TryParse(s, out i)) return i;
        }
        return dflt;
    }

    public double Dbl(string key, double dflt = 0)
    {
        var n = Get(key);
        if (n is JsonValue v)
        {
            if (v.TryGetValue<double>(out var d)) return d;
            if (v.TryGetValue<string>(out var s) && double.TryParse(s, out d)) return d;
        }
        return dflt;
    }

    public bool Bool(string key, bool dflt = false)
    {
        var n = Get(key);
        if (n is JsonValue v)
        {
            if (v.TryGetValue<bool>(out var b)) return b;
            if (v.TryGetValue<int>(out var i)) return i != 0;
        }
        return dflt;
    }

    public List<string> Strings(string key)
    {
        if (Get(key) is JsonArray a)
            return a.Select(x => x is JsonValue v && v.TryGetValue<string>(out var s) ? s : x?.ToJsonString() ?? "").ToList();
        return new();
    }

    public JsonObject Obj(string key)
    {
        lock (gate)
        {
            if (Data[key] is JsonObject o) return o;
            var n = new JsonObject();
            Data[key] = n;
            return n;
        }
    }

    public JsonArray Arr(string key)
    {
        lock (gate)
        {
            if (Data[key] is JsonArray a) return a;
            var n = new JsonArray();
            Data[key] = n;
            return n;
        }
    }

    public void Set(string key, JsonNode? value, bool save = true)
    {
        lock (gate) Data[key] = value;
        if (save) Save();
    }

    public void Set(string key, string value, bool save = true) => Set(key, JsonValue.Create(value), save);
    public void Set(string key, int value, bool save = true) => Set(key, JsonValue.Create(value), save);
    public void Set(string key, double value, bool save = true) => Set(key, JsonValue.Create(value), save);
    public void Set(string key, bool value, bool save = true) => Set(key, JsonValue.Create(value), save);
    public void SetList(string key, IEnumerable<string> values, bool save = true) =>
        Set(key, new JsonArray(values.Select(v => (JsonNode?)JsonValue.Create(v)).ToArray()), save);

    public bool Save()
    {
        if (ReadOnly) return true;
        lock (gate)
        {
            var home = System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".config/netmon/config.json");
            foreach (var p in new[] { Path, home })
            {
                string? tmp = null;
                try
                {
                    var dir = System.IO.Path.GetDirectoryName(p) ?? ".";
                    Directory.CreateDirectory(dir);
                    tmp = System.IO.Path.Combine(dir, $".netmon-{Guid.NewGuid():N}.json");
                    using (var fs = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write))
                    {
                        var bytes = JsonSerializer.SerializeToUtf8Bytes(Data, new JsonSerializerOptions { WriteIndented = true });
                        fs.Write(bytes);
                        fs.Flush(true);
                    }
                    File.Move(tmp, p, true);
                    tmp = null;
                    Path = p;
                    return true;
                }
                catch (Exception) { continue; }
                finally { if (tmp != null) try { File.Delete(tmp); } catch { } }
            }
        }
        return false;
    }
}
