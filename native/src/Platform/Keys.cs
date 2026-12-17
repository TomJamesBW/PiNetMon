using System.Collections.Concurrent;
using PiNetMon.Native;

namespace PiNetMon.Platform;

/// <summary>
/// Physical keyboard input (PocketTerm35 built-in keyboard and D-pad) read from evdev.
/// Stock RP2040 firmware: D-pad = arrows, A/B/X/Y and L/R = letters, Start = Pause, Select = SysRq.
/// Events are queued as Ev("key", Name: "up"/"enter"/"pause"/"a"…, Char: typed character).
/// </summary>
public sealed unsafe class Keys
{
    const ushort EV_KEY = 1;
    const uint EVIOCGRAB = 0x40044590;
    static readonly Dictionary<int, string> Named = new()
    {
        [1] = "esc", [14] = "backspace", [15] = "tab", [28] = "enter", [96] = "enter", [57] = "space",
        [99] = "sysrq", [210] = "sysrq", [102] = "home", [103] = "up", [104] = "pageup", [105] = "left",
        [106] = "right", [107] = "end", [108] = "down", [109] = "pagedown", [110] = "insert", [111] = "delete", [119] = "pause",
    };
    static readonly Dictionary<int, char> Chars = new();
    static readonly Dictionary<char, char> Shifted = new()
    {
        ['1'] = '!', ['2'] = '@', ['3'] = '#', ['4'] = '$', ['5'] = '%', ['6'] = '^', ['7'] = '&', ['8'] = '*', ['9'] = '(', ['0'] = ')',
        ['-'] = '_', ['='] = '+', ['['] = '{', [']'] = '}', [';'] = ':', ['\''] = '"', ['`'] = '~', ['\\'] = '|', [','] = '<', ['.'] = '>', ['/'] = '?',
    };
    static readonly HashSet<int> Modifiers = new() { 29, 97, 56, 100, 125, 126, 464 };

    static Keys()
    {
        void Row(int start, string chars) { for (int i = 0; i < chars.Length; i++) Chars[start + i] = chars[i]; }
        Row(2, "1234567890-=");
        Row(16, "qwertyuiop[]");
        Row(30, "asdfghjkl;'`");
        Row(43, "\\zxcvbnm,./");
    }

    readonly ConcurrentQueue<Ev> q;
    readonly HashSet<string> open = new();
    int shift;
    bool caps;
    public readonly List<string> Devices = new();

    public Keys(ConcurrentQueue<Ev> queue)
    {
        q = queue;
        foreach (var d in Find()) StartDevice(d);
        new Thread(Rescan) { IsBackground = true, Name = "keys-rescan" }.Start();
    }

    public string Describe() { lock (Devices) return Devices.Count > 0 ? string.Join(", ", Devices) : "none"; }

    /// <summary>sysfs bitmaps use the kernel's long, which is 64-bit under a 32-bit Pi OS on a Pi 4.</summary>
    static readonly int KernelWordBits = KernelArch() is "aarch64" or "arm64" or "x86_64" ? 64 : IntPtr.Size * 8;

    static string KernelArch()
    {
        try { return File.ReadAllText("/proc/sys/kernel/arch").Trim(); } catch { return ""; }
    }

    static bool Bit(string bitmap, int bit)
    {
        var words = bitmap.Split(' ', StringSplitOptions.RemoveEmptyEntries).Reverse().ToArray();
        int wordBits = KernelWordBits;
        int wi = bit / wordBits;
        if (wi >= words.Length) return false;
        try { return ((Convert.ToUInt64(words[wi], 16) >> (bit % wordBits)) & 1) == 1; } catch { return false; }
    }

    /// <summary>True when any keyboard is plugged in (Settings › Console needs one).</summary>
    public static bool Present() => Find().Count > 0;

    /// <summary>Every input device that can type letters and Enter and has arrows; the PocketTerm one first.</summary>
    public static List<string> Find()
    {
        var found = new List<(int, string)>();
        if (!Directory.Exists("/sys/class/input")) return new();
        foreach (var d in Directory.GetDirectories("/sys/class/input", "event*"))
        {
            string keys = "", name = "";
            try { keys = File.ReadAllText(d + "/device/capabilities/key").Trim(); } catch { }
            try { name = File.ReadAllText(d + "/device/name").Trim().ToLowerInvariant(); } catch { }
            if (Bit(keys, 30) && Bit(keys, 28) && Bit(keys, 103))
                found.Add((name.Contains("pico keyboard") ? 2 : 1, "/dev/input/" + Path.GetFileName(d)));
        }
        return found.OrderByDescending(f => f.Item1).Select(f => f.Item2).ToList();
    }

    void StartDevice(string path)
    {
        lock (open) if (!open.Add(path)) return;
        lock (Devices) Devices.Add(path);
        new Thread(() => Loop(path)) { IsBackground = true, Name = "keys" }.Start();
    }

    void Rescan()
    {
        while (true)
        {
            Thread.Sleep(3000);
            try { foreach (var d in Find()) StartDevice(d); } catch { }
        }
    }

    void Loop(string path)
    {
        int fd = Libc.open(path, Libc.O_RDONLY);
        if (fd >= 0)
        {
            Libc.ioctl(fd, EVIOCGRAB, (nint)1);   // typing reaches PiNetMon only, never a login prompt
            int size = IntPtr.Size * 2 + 8;
            byte* buf = stackalloc byte[size * 32];
            while (true)
            {
                nint n = Libc.read(fd, buf, size * 32);
                if (n <= 0) break;
                for (nint off = 0; off + size <= n; off += size)
                {
                    byte* e = buf + off + IntPtr.Size * 2;
                    if (*(ushort*)e != EV_KEY) continue;
                    Feed(*(ushort*)(e + 2), *(int*)(e + 4));
                }
            }
            Libc.close(fd);
        }
        lock (open) open.Remove(path);
        lock (Devices) Devices.Remove(path);
    }

    /// <summary>One key transition: value 1 = press, 2 = auto-repeat, 0 = release.</summary>
    public void Feed(int code, int value)
    {
        if (code is 42 or 54) { shift = value != 0 ? shift | (code == 42 ? 1 : 2) : shift & ~(code == 42 ? 1 : 2); return; }
        if (code == 58) { if (value == 1) caps = !caps; return; }
        if (value == 0 || Modifiers.Contains(code)) return;
        var ev = Map(code, shift != 0, caps);
        if (ev is Ev k) q.Enqueue(k);
    }

    public static Ev? Map(int code, bool shift, bool caps)
    {
        if (Chars.TryGetValue(code, out var ch))
        {
            if (char.IsLetter(ch)) return new Ev("key", Name: ch.ToString(), Char: (shift != caps ? char.ToUpperInvariant(ch) : ch).ToString());
            return new Ev("key", Name: ch.ToString(), Char: (shift && Shifted.TryGetValue(ch, out var s) ? s : ch).ToString());
        }
        if (code == 57) return new Ev("key", Name: "space", Char: " ");
        if (Named.TryGetValue(code, out var name)) return new Ev("key", Name: name, Char: "");
        return null;
    }
}
