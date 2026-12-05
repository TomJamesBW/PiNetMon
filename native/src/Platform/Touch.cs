using System.Collections.Concurrent;
using PiNetMon.Native;

namespace PiNetMon.Platform;

/// <summary>Input event: "down"/"move"/"up" (touch, with raw panel coordinates), "key", "redraw", "quit".</summary>
public readonly record struct Ev(string Kind, int X = 0, int Y = 0, int RawX = 0, int RawY = 0, string Name = "", string Char = "");

/// <summary>
/// Resistive touch (ADS7846 / XPT2046) read straight from /dev/input/eventN — no evdev
/// library needed. Uses the affine calibration already saved by the Python app.
/// </summary>
public sealed unsafe class Touch
{
    const ushort EV_SYN = 0, EV_KEY = 1, EV_ABS = 3, ABS_X = 0, ABS_Y = 1, ABS_PRESSURE = 24, BTN_TOUCH = 330;
    const uint EVIOCGRAB = 0x40044590;
    static readonly string[] Names = { "ads7846", "xpt2046", "touch", "tsc", "stmpe", "goodix", "ft5" };

    public readonly string Path;
    readonly ConcurrentQueue<Ev> events;
    readonly int w, h;
    double[]? cal;
    public double Scale = 1;   // calibration is in panel pixels; the UI works in design pixels
    public void SetCalibration(double[]? c) => cal = c;
    public int RawSpan => Math.Max(maxX - minX, maxY - minY);
    public string Describe() => Path;
    int minX = 0, maxX = 4095, minY = 0, maxY = 4095;

    Touch(string path, int width, int height, double[]? calibration, ConcurrentQueue<Ev> q)
    {
        Path = path; w = width; h = height; cal = calibration; events = q;
        new Thread(Loop) { IsBackground = true, Name = "touch" }.Start();
    }

    public static Touch? Open(string preferred, int width, int height, double[]? calibration, ConcurrentQueue<Ev> q)
    {
        var path = preferred != "auto" && File.Exists(preferred) ? preferred : Find();
        return path == null ? null : new Touch(path, width, height, calibration, q);
    }

    static string? Find()
    {
        string? best = null; int bestScore = 0;
        if (!Directory.Exists("/sys/class/input")) return null;
        foreach (var d in Directory.GetDirectories("/sys/class/input", "event*"))
        {
            string name = "", abs = "";
            try { name = File.ReadAllText(d + "/device/name").Trim().ToLowerInvariant(); } catch { }
            try { abs = File.ReadAllText(d + "/device/capabilities/abs").Trim(); } catch { }
            // Lowest word of the ABS bitmap must contain ABS_X and ABS_Y (bits 0 and 1).
            var last = abs.Split(' ', StringSplitOptions.RemoveEmptyEntries).LastOrDefault() ?? "0";
            if ((Convert.ToUInt64(last, 16) & 3) != 3) continue;
            int score = 1 + (Names.Any(name.Contains) ? 2 : 0);
            if (score > bestScore) { bestScore = score; best = "/dev/input/" + System.IO.Path.GetFileName(d); }
        }
        return best;
    }

    (int X, int Y) Map(double rx, double ry)
    {
        double x, y;
        if (cal != null) { x = (cal[0] * rx + cal[1] * ry + cal[2]) / Scale; y = (cal[3] * rx + cal[4] * ry + cal[5]) / Scale; }
        else { x = (rx - minX) / Math.Max(1, maxX - minX) * w; y = (ry - minY) / Math.Max(1, maxY - minY) * h; }
        return ((int)Math.Clamp(x, 0, w - 1), (int)Math.Clamp(y, 0, h - 1));
    }

    static uint AbsIoctl(int axis) => 0x80184540u + (uint)axis;   // EVIOCGABS(axis)

    void Loop()
    {
        int* info = stackalloc int[6];
        while (true)
        {
            int fd = Libc.open(Path, Libc.O_RDONLY);
            if (fd < 0) { Thread.Sleep(1000); continue; }
            if (Libc.ioctl(fd, AbsIoctl(ABS_X), info) == 0 && info[2] > info[1]) { minX = info[1]; maxX = info[2]; }
            if (Libc.ioctl(fd, AbsIoctl(ABS_Y), info) == 0 && info[2] > info[1]) { minY = info[1]; maxY = info[2]; }
            Libc.ioctl(fd, EVIOCGRAB, (nint)1);   // keep touches away from the console
            try { ReadEvents(fd); } catch { }
            Libc.close(fd);
            Thread.Sleep(500);
        }
    }

    void ReadEvents(int fd)
    {
        // struct input_event: two longs of time, then u16 type, u16 code, s32 value.
        int size = IntPtr.Size * 2 + 8;
        byte* buf = stackalloc byte[size * 64];
        int rx = -1, ry = -1;
        bool pressed = false, was = false, sawBtn = false;
        var hx = new List<int>(3); var hy = new List<int>(3);
        (int X, int Y) lastPos = (0, 0);
        int mx = 0, my = 0;
        while (true)
        {
            nint n = Libc.read(fd, buf, size * 64);
            if (n <= 0) return;
            for (nint off = 0; off + size <= n; off += size)
            {
                byte* e = buf + off + IntPtr.Size * 2;
                ushort type = *(ushort*)e, code = *(ushort*)(e + 2);
                int value = *(int*)(e + 4);
                if (type == EV_ABS)
                {
                    if (code == ABS_X) rx = value;
                    else if (code == ABS_Y) ry = value;
                    else if (code == ABS_PRESSURE && !sawBtn) pressed = value > 0;
                }
                else if (type == EV_KEY && code == BTN_TOUCH) { sawBtn = true; pressed = value != 0; }
                else if (type == EV_SYN && code == 0)
                {
                    if (pressed && rx >= 0 && ry >= 0)
                    {
                        // Median of the last three samples tames resistive-panel jitter.
                        hx.Add(rx); hy.Add(ry);
                        if (hx.Count > 3) { hx.RemoveAt(0); hy.RemoveAt(0); }
                        mx = Median(hx); my = Median(hy);
                        lastPos = Map(mx, my);
                        events.Enqueue(new Ev(was ? "move" : "down", lastPos.X, lastPos.Y, mx, my));
                        was = true;
                    }
                    else if (!pressed && was)
                    {
                        events.Enqueue(new Ev("up", lastPos.X, lastPos.Y, mx, my));
                        was = false; hx.Clear(); hy.Clear();
                    }
                }
            }
        }
    }

    static int Median(List<int> v) { var s = v.OrderBy(a => a).ToList(); return s[s.Count / 2]; }
}
