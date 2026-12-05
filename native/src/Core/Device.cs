namespace PiNetMon.Core;

/// <summary>Hardware profile chosen at install time (install.sh --device), as in device.py.</summary>
public sealed record Profile(string Name, string Label, (int W, int H)? Panel = null, int? DesignHeight = null,
    bool Rotate = true, bool Calibrate = true, bool Keyboard = false, bool SupplyMonitor = false, string? PowerOffHint = null)
{
    public double UiScale((int W, int H) size) =>
        DesignHeight is int d ? Math.Max(1.0, Math.Min(size.W, size.H) / (double)d) : 1.0;
}

public static class Device
{
    public const string DeviceFile = "/etc/netmon/device";

    public static readonly Dictionary<string, Profile> Profiles = new()
    {
        ["standard"] = new("standard", "3.5-inch SPI touchscreen"),
        // Waveshare PocketTerm35: Pi 4B, 640x480 HDMI IPS panel, Goodix GT911 capacitive
        // touch, RP2040 USB keyboard with D-pad, UPS battery board with charge LEDs only.
        ["pocketterm35"] = new("pocketterm35", "Waveshare PocketTerm35", (640, 480), 360,
            Rotate: false, Calibrate: false, Keyboard: true, SupplyMonitor: true,
            PowerOffHint: "Double-press the power button to switch off."),
    };

    static Profile? current;

    public static string ReadName(string? path = null)
    {
        var name = (Environment.GetEnvironmentVariable("NETMON_DEVICE") ?? "").Trim().ToLowerInvariant();
        if (name == "")
            try { name = File.ReadAllText(path ?? DeviceFile).Trim().ToLowerInvariant(); } catch { name = ""; }
        return Profiles.ContainsKey(name) ? name : "standard";
    }

    public static Profile Current => current ??= Profiles[ReadName()];

    public static Profile SetCurrent(string name)
    {
        if (!Profiles.TryGetValue(name, out var p))
            throw new ArgumentException($"unknown device profile '{name}'; choose from {string.Join(", ", Profiles.Keys)}");
        return current = p;
    }
}

/// <summary>Under-voltage watch (supply.py): the Pi's own flag, used as the PocketTerm35 low-power warning.</summary>
public static class Supply
{
    const double Hold = 20, VcEvery = 10;
    static double lastLow, vcAt = -100;
    static bool seen;
    static (bool Now, bool Since)? vcValue;
    static readonly System.Diagnostics.Stopwatch Clock = System.Diagnostics.Stopwatch.StartNew();

    static bool? HwmonAlarm()
    {
        try
        {
            foreach (var d in Directory.GetDirectories("/sys/class/hwmon", "hwmon*").OrderBy(x => x))
            {
                try
                {
                    if (File.ReadAllText(System.IO.Path.Combine(d, "name")).Trim() != "rpi_volt") continue;
                    return File.ReadAllText(System.IO.Path.Combine(d, "in1_lcrit_alarm")).Trim() == "1";
                }
                catch { }
            }
        }
        catch { }
        return null;
    }

    public static (bool Now, bool Since)? ParseThrottled(string text)
    {
        try
        {
            var v = Convert.ToInt64(text.Trim().Split('=').Last(), 16);
            return ((v & 1) != 0, (v & 0x10000) != 0);
        }
        catch { return null; }
    }

    public static Dictionary<string, object> Read()
    {
        double t = Clock.Elapsed.TotalSeconds;
        bool? low = HwmonAlarm();
        string source = "rpi_volt";
        bool since = false;
        if (low == null)
        {
            if (t - vcAt >= VcEvery)
            {
                vcAt = t;
                var (rc, outp) = N.Sh(new[] { "vcgencmd", "get_throttled" }, 3);
                vcValue = rc == 0 ? ParseThrottled(outp) : null;
            }
            if (vcValue == null) return new();
            low = vcValue.Value.Now; since = vcValue.Value.Since; source = "vcgencmd";
        }
        if (low == true) { lastLow = t; seen = true; }
        if (since) seen = true;
        return new() { ["now"] = low == true || (lastLow > 0 && t - lastLow < Hold), ["seen"] = seen, ["source"] = source };
    }
}

public static class Storage
{
    /// <summary>Serialises report maintenance and capture mount/eject operations.</summary>
    public static readonly object UsbIoLock = new();
    public static readonly HashSet<string> EjectedPaths = new();
}
