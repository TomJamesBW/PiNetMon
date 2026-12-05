using System.Collections;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using PiNetMon.Core;
using PiNetMon.Native;

namespace PiNetMon.Tools;

/// <summary>
/// NetworkManager over our own private D-Bus connection. The temporary connection is volatile and
/// bound to this client, never a persistent keyfile or a shell argument (autowifi.py).
/// </summary>
sealed class NmBackend : IDisposable
{
    const string Nm = "org.freedesktop.NetworkManager";
    public readonly DBus Bus;
    readonly string iface;
    readonly string device;
    public string? Connection, Active;
    readonly string previousActive;
    readonly string? previousConnection;

    public NmBackend(string iface)
    {
        this.iface = iface;
        Bus = DBus.System();
        try
        {
            device = Bus.Call(Nm, "/org/freedesktop/NetworkManager", Nm, "GetDeviceByIpIface", "s", new object?[] { iface })[0]!.ToString()!;
            var d = Bus.GetAll(Nm, device, Nm + ".Device");
            if (Convert.ToUInt32(d["DeviceType"]) != 2 || !(bool)d["Managed"]!) throw new InvalidOperationException("Wi-Fi adapter must be managed by NetworkManager");
            previousActive = d.GetValueOrDefault("ActiveConnection")?.ToString() ?? "/";
            if (previousActive != "/")
                previousConnection = Bus.GetProp(Nm, previousActive, Nm + ".Connection.Active", "Connection")?.ToString();
        }
        catch { Bus.Dispose(); throw; }
    }

    public (List<Dictionary<string, object?>>, bool) Scan(AutoTestJob job)
    {
        long previous = Convert.ToInt64(Bus.GetProp(Nm, device, Nm + ".Device.Wireless", "LastScan"));
        bool requested = false;
        try
        {
            Bus.Call(Nm, device, Nm + ".Device.Wireless", "RequestScan", "a{sv}", new object?[] { new Dictionary<string, Variant>() });
            requested = true;
        }
        catch (DBusException) { }   // A busy scan may still provide useful cached visibility.
        var sw = Stopwatch.StartNew();
        bool fresh = false;
        while (requested && sw.Elapsed.TotalSeconds < 8)
        {
            if (job.Cancel) throw new Cancelled();
            if (Convert.ToInt64(Bus.GetProp(Nm, device, Nm + ".Device.Wireless", "LastScan")) > previous) { fresh = true; break; }
            Thread.Sleep(200);
        }
        var aps = new List<Dictionary<string, object?>>();
        foreach (var path in (List<object?>)Bus.Call(Nm, device, Nm + ".Device.Wireless", "GetAccessPoints")[0]!)
        {
            var data = Bus.GetAll(Nm, path!.ToString()!, Nm + ".AccessPoint");
            aps.Add(new()
            {
                ["path"] = path.ToString(),
                ["ssid"] = Encoding.UTF8.GetString(data.GetValueOrDefault("Ssid") as byte[] ?? Array.Empty<byte>()),
                ["bssid"] = data.GetValueOrDefault("HwAddress")?.ToString() ?? "",
                ["signal_percent"] = Convert.ToInt32(data.GetValueOrDefault("Strength") ?? 0),
                ["frequency_mhz"] = Convert.ToInt32(data.GetValueOrDefault("Frequency") ?? 0),
            });
        }
        return (aps, fresh);
    }

    public void Activate(string ssid, string? password, string security, bool hidden, string apPath = "/")
    {
        var settings = new Dictionary<string, Dictionary<string, Variant>>
        {
            ["connection"] = new()
            {
                ["id"] = Variant.S("PiNetMon AutoTest " + Guid.NewGuid().ToString("N")[..8]), ["uuid"] = Variant.S(Guid.NewGuid().ToString()),
                ["type"] = Variant.S("802-11-wireless"), ["interface-name"] = Variant.S(iface), ["autoconnect"] = Variant.B(false),
            },
            ["802-11-wireless"] = new() { ["ssid"] = Variant.Bytes(Encoding.UTF8.GetBytes(ssid)), ["mode"] = Variant.S("infrastructure"), ["hidden"] = Variant.B(hidden) },
            ["ipv4"] = new() { ["method"] = Variant.S("auto"), ["may-fail"] = Variant.B(false), ["dhcp-timeout"] = Variant.I(30), ["route-metric"] = Variant.X(6000), ["dns-priority"] = Variant.I(6000) },
            ["ipv6"] = new() { ["method"] = Variant.S("disabled") },
        };
        if (security != "open")
            settings["802-11-wireless-security"] = new() { ["key-mgmt"] = Variant.S(security), ["psk"] = Variant.S(password ?? ""), ["psk-flags"] = Variant.U(0) };
        try
        {
            var options = new Dictionary<string, Variant> { ["persist"] = Variant.S("volatile"), ["bind-activation"] = Variant.S("dbus-client") };
            var r = Bus.Call(Nm, "/org/freedesktop/NetworkManager", Nm, "AddAndActivateConnection2", "a{sa{sv}}ooa{sv}",
                new object?[] { settings, new ObjPath(device), new ObjPath(apPath), options }, 8000);
            Connection = r[0]!.ToString(); Active = r[1]!.ToString();
        }
        finally
        {
            // Do not keep a second credential copy on the backend object.
            if (settings.TryGetValue("802-11-wireless-security", out var sec)) sec.Remove("psk");
            settings.Clear();
        }
    }

    public (int State, int Reason, string Active) Status()
    {
        var d = Bus.GetAll(Nm, device, Nm + ".Device");
        int reason = d.GetValueOrDefault("StateReason") is object?[] sr && sr.Length > 1 ? Convert.ToInt32(sr[1]) : 0;
        return (Convert.ToInt32(d["State"]), reason, d.GetValueOrDefault("ActiveConnection")?.ToString() ?? "/");
    }

    public bool OnTarget() { var s = Status(); return s.Active == Active && s.State == 100; }

    /// <summary>Preserve a manual external connection change; otherwise restore the old one.</summary>
    public (bool, string) Cleanup()
    {
        bool restored = false;
        string message;
        try
        {
            var current = Status().Active;
            string? currentConnection = current != "/" ? Bus.GetProp(Nm, current, Nm + ".Connection.Active", "Connection")?.ToString() : null;
            bool external = current != "/" && current != Active && current != previousActive;
            if (Active != null && current == Active) Bus.Call(Nm, "/org/freedesktop/NetworkManager", Nm, "DeactivateConnection", "o", new object?[] { new ObjPath(Active) });
            if (previousConnection != null && currentConnection == previousConnection) { restored = true; message = "Previous Wi-Fi connection is active."; }
            else if (external) message = "Connection changed externally; that connection was left in place.";
            else if (previousConnection != null)
            {
                if (current == previousActive) restored = true;
                else
                {
                    var act = Bus.Call(Nm, "/org/freedesktop/NetworkManager", Nm, "ActivateConnection", "ooo",
                        new object?[] { new ObjPath(previousConnection), new ObjPath(device), new ObjPath("/") })[0]!.ToString();
                    var sw = Stopwatch.StartNew();
                    while (sw.Elapsed.TotalSeconds < 15)
                    {
                        var st = Status();
                        if (st.Active == act && st.State == 100) { restored = true; break; }
                        Thread.Sleep(200);
                    }
                }
                message = restored ? "Previous Wi-Fi connection restored." : "Previous Wi-Fi connection did not finish restoring; check Interfaces.";
            }
            else { restored = true; message = "Temporary connection removed; no previous active Wi-Fi connection."; }
            return (restored, message);
        }
        finally
        {
            // A volatile connection is removed on disconnect; remove it explicitly too when
            // activation failed before a usable active connection existed.
            if (Connection != null) try { Bus.Call(Nm, Connection, Nm + ".Settings.Connection", "Delete"); } catch { }
            Bus.Dispose();
        }
    }

    public void Dispose() => Bus.Dispose();
}

/// <summary>Temporary Wi-Fi association/authentication test with no credential serialisation.</summary>
public sealed class AutoWifiSession
{
    readonly AutoTestJob job;
    readonly string iface;
    readonly JsonObject profile;
    string? password;
    NmBackend? backend;

    public AutoWifiSession(AutoTestJob job, string iface, JsonObject profile, string? password)
    {
        this.job = job; this.iface = iface; this.profile = profile; this.password = password;
    }

    void Result(string name, string status, string value, string detail = "", JsonObject? metrics = null, string evidence = "")
    {
        AutoTest.Record(job, name, status, value, detail, evidence: evidence);
        if (metrics != null) lock (job.Report) ((JsonObject)((JsonArray)job.Report["checks"]!)[^1]!)["metrics"] = metrics;
    }

    public bool Connect()
    {
        try { return DoConnect(); }
        catch (Cancelled) { throw; }
        catch (Exception)
        {
            // D-Bus errors can include settings: never stringify them into logs.
            Result("Wi-Fi connection", "unknown", "Connection test unavailable",
                "Check the Wi-Fi radio, regulatory country and NetworkManager-managed adapter. D-Bus support is required; error details are withheld to protect credentials.");
            return false;
        }
        finally { password = null; }
    }

    bool DoConnect()
    {
        if (job.Cancel) throw new Cancelled();
        backend = new NmBackend(iface);
        var (aps, fresh) = backend.Scan(job);
        if (job.Cancel) throw new Cancelled();
        var ssid = N.S(profile, "wifi_ssid");
        var candidates = aps.Where(a => (string?)a["ssid"] == ssid).ToList();
        var ap = candidates.OrderByDescending(a => (int)a["signal_percent"]!).FirstOrDefault() ?? new();
        Result("Wi-Fi SSID visibility", candidates.Count > 0 && fresh ? "pass" : "unknown",
            candidates.Count > 0 && fresh ? "Visible" : candidates.Count > 0 ? "Listed in cached scan" : "Not observed",
            ssid + " · " + (fresh ? "fresh scan" : "scan freshness unverified"),
            new JsonObject { ["signal_percent"] = ap.GetValueOrDefault("signal_percent") as int?, ["frequency_mhz"] = ap.GetValueOrDefault("frequency_mhz") as int? });
        var sw = Stopwatch.StartNew();
        var security = N.S(profile, "wifi_security");
        backend.Activate(ssid, password, security, profile["wifi_hidden"]?.GetValue<bool>() ?? false, ap.GetValueOrDefault("path")?.ToString() ?? "/");
        password = null;
        double? authentication = null;
        var states = new List<Dictionary<string, object>>();
        while (sw.Elapsed.TotalSeconds < 45)
        {
            if (job.Cancel) throw new Cancelled();
            var st = backend.Status();
            bool current = st.Active == backend.Active;
            if (states.Count == 0 || (int)states[^1]["state"] != st.State || (int)states[^1]["reason"] != st.Reason)
                states.Add(new() { ["state"] = st.State, ["reason"] = st.Reason, ["test_connection"] = current, ["elapsed_seconds"] = Math.Round(sw.Elapsed.TotalSeconds, 3) });
            if (current && st.State is >= 70 and <= 100 && authentication == null)
            {
                authentication = sw.Elapsed.TotalSeconds;
                Result("Wi-Fi authentication", "pass", security == "open" ? "Open association (no password authentication)" : "Authenticated / associated",
                    "NetworkManager reached IP configuration on the requested temporary connection.", new JsonObject { ["authentication_seconds"] = Math.Round(authentication.Value, 3) });
            }
            if (current && st.State == 100)
            {
                var duration = sw.Elapsed.TotalSeconds;
                var details = WifiTool.Link(iface);
                var ip = N.Ipv4Cidr(iface);
                Result("Wi-Fi time to connect", "pass", $"{duration:0.00} s", "Activation includes association/authentication and IPv4 configuration.",
                    new JsonObject { ["connect_seconds"] = Math.Round(duration, 3), ["bssid"] = details.Bssid, ["signal_dbm"] = details.Signal, ["channel"] = details.Channel, ["ipv4"] = ip },
                    JsonSerializer.Serialize(states));
                lock (job.Report) ((JsonObject)((JsonArray)job.Report["checks"]!)[^1]!)["states"] = JsonSerializer.SerializeToNode(states);
                Result("Wi-Fi IPv4 configuration", "pass", ip != "" ? ip : "Address configured", "NetworkManager completed IPv4 activation on the test connection.");
                return true;
            }
            if (st.State == 120 && (st.Active == backend.Active || st.Active == "/")) break;
            Thread.Sleep(150);
        }
        if (authentication == null)
        {
            Result("Wi-Fi authentication", "fail", "Association/authentication did not complete",
                "A password problem, unsupported security, RF loss or AP policy may be responsible; this is not proof of a wrong password. Last NetworkManager state/reason: " +
                (states.Count > 0 ? $"{states[^1]["state"]}/{states[^1]["reason"]}" : "not observed"));
            Result("Wi-Fi IPv4 configuration", "skipped", "No authenticated association");
        }
        else
        {
            bool failed = states.Count > 0 && (int)states[^1]["state"] == 120 && (int)states[^1]["reason"] is 5 or 15 or 16 or 17;
            Result("Wi-Fi IPv4 configuration", failed ? "fail" : "unknown", "IPv4 configuration did not complete",
                states.Count > 0 ? "Authentication completed; NetworkManager addressing reason " + states[^1]["reason"] : "");
        }
        Result("Wi-Fi time to connect", "unknown", "Connection did not become IPv4-ready within the test window", "Authentication may succeed while addressing fails.",
            new JsonObject { ["elapsed_seconds"] = Math.Round(sw.Elapsed.TotalSeconds, 3) }, JsonSerializer.Serialize(states));
        lock (job.Report) ((JsonObject)((JsonArray)job.Report["checks"]!)[^1]!)["states"] = JsonSerializer.SerializeToNode(states);
        return false;
    }

    public bool? OnTarget()
    {
        try { return backend != null && backend.OnTarget(); }
        catch { return null; }
    }

    public void Cleanup()
    {
        password = null;
        if (backend == null) return;
        try
        {
            var (ok, message) = backend.Cleanup();
            Result("Wi-Fi recovery", ok ? "pass" : "warning", message);
        }
        catch
        {
            Result("Wi-Fi recovery", "warning", "Could not confirm previous connection restoration",
                "Temporary client connection closed; check Interfaces. Credential-bearing errors are not recorded.");
            backend.Dispose();
        }
    }
}
