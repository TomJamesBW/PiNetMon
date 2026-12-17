using PiNetMon.Gfx;
using PiNetMon.Native;

namespace PiNetMon.Platform;

/// <summary>
/// Linux framebuffer output (/dev/fbN, e.g. the SPI LCD). Converts the ARGB32 canvas to
/// the panel's pixel format (RGB565 or 32bpp), handles rotation, and only writes rows
/// that changed since the last frame, which matters on a 16 MHz SPI link.
/// </summary>
public sealed unsafe class Framebuffer : IDisposable
{
    const uint FBIOGET_VSCREENINFO = 0x4600;
    const uint KDSETMODE = 0x4B3A;
    const uint FBIOPUT_CON2FBMAP = 0x4610;   // struct fb_con2fbmap { u32 console; u32 framebuffer; }
    const uint VT_ACTIVATE = 0x5606;
    static readonly string[] LcdHints = { "ili", "fbtft", "fb_", "mipi", "piscreen", "hx8357", "st77", "waveshare", "tft", "ssd", "pitft" };

    public readonly string Device;
    public readonly int PhysW, PhysH, Bpp, Stride;
    public readonly int Rotation;          // 0/90/180/270, logical -> physical
    public int Width => Rotation % 180 == 0 ? PhysW : PhysH;
    public int Height => Rotation % 180 == 0 ? PhysH : PhysW;

    readonly int fd;
    readonly byte* mem;
    readonly void* mapBase;
    readonly nint length;
    readonly int rOff, gOff, bOff, rLen, gLen, bLen, tOff, tLen;
    uint[]? last;
    int ttyFd = -1;

    public Framebuffer(string preferred, string rotation)
    {
        Device = Resolve(preferred) ?? throw new IOException("No framebuffer found (is the LCD overlay loaded?)");
        fd = Libc.open(Device, Libc.O_RDWR);
        if (fd < 0) throw new IOException($"Cannot open {Device} (run as root?)");
        uint* v = stackalloc uint[40];
        if (Libc.ioctl(fd, FBIOGET_VSCREENINFO, v) < 0) throw new IOException("FBIOGET_VSCREENINFO failed");
        PhysW = (int)v[0]; PhysH = (int)v[1]; Bpp = (int)v[6];
        rOff = (int)v[8]; rLen = (int)v[9]; gOff = (int)v[11]; gLen = (int)v[12];
        bOff = (int)v[14]; bLen = (int)v[15]; tOff = (int)v[17]; tLen = (int)v[18];
        if (rLen == 0) (rLen, gLen, bLen) = Bpp == 16 ? (5, 6, 5) : (8, 8, 8);
        var sys = "/sys/class/graphics/" + Path.GetFileName(Device);
        Stride = int.TryParse(ReadSys(sys + "/stride"), out var st) && st > 0 ? st : (int)v[2] * Bpp / 8;
        int xo = (int)v[4], yo = (int)v[5];
        length = (nint)Stride * Math.Max((int)v[3], PhysH + yo);
        var p = Libc.mmap(null, length, Libc.PROT_READ | Libc.PROT_WRITE, Libc.MAP_SHARED, fd, 0);
        if (p == (void*)-1) throw new IOException("mmap failed");
        mapBase = p;
        mem = (byte*)p + yo * Stride + xo * (Bpp / 8);
        Rotation = ResolveRotation(rotation, PhysW, PhysH);
        DetachFbcon();
        ConsoleGraphics(true);
    }

    /// <summary>In-memory panel for --selftest: same conversion and diffing, no device.</summary>
    public Framebuffer(int physW, int physH, int bpp, string rotation)
    {
        Device = "memory"; fd = -1;
        PhysW = physW; PhysH = physH; Bpp = bpp; Stride = physW * bpp / 8;
        (rLen, gLen, bLen) = bpp == 16 ? (5, 6, 5) : (8, 8, 8);
        (rOff, gOff, bOff) = bpp == 16 ? (11, 5, 0) : (16, 8, 0);
        length = (nint)Stride * physH;
        mapBase = System.Runtime.InteropServices.NativeMemory.AllocZeroed((nuint)length);
        mem = (byte*)mapBase;
        Rotation = ResolveRotation(rotation, PhysW, PhysH);
    }

    /// <summary>Panel memory as it stands (in-memory panel only, for --selftest).</summary>
    public byte[] Contents() => new ReadOnlySpan<byte>(mem, (int)length).ToArray();
    public long RowsWritten;

    public string Describe() => $"{Device} {PhysW}x{PhysH} {Bpp}bpp rot {Rotation}";

    static string ReadSys(string p) { try { return File.ReadAllText(p).Trim('\0', '\n', ' '); } catch { return ""; } }

    static (string Dev, string Name, int W, int H) Info(string sysDir)
    {
        var size = ReadSys(sysDir + "/virtual_size").Split(',');
        int w = size.Length == 2 && int.TryParse(size[0], out var a) ? a : 0, h = size.Length == 2 && int.TryParse(size[1], out var b) ? b : 0;
        return ("/dev/" + Path.GetFileName(sysDir), ReadSys(sysDir + "/name"), w, h);
    }

    /// <summary>display.find_framebuffer: the device's own panel first, then an SPI LCD, then a small screen.</summary>
    public static string? Find(bool lcdOnly, (int W, int H)? panel)
    {
        var fbs = Directory.Exists("/sys/class/graphics")
            ? Directory.GetDirectories("/sys/class/graphics", "fb*").OrderBy(d => d, StringComparer.Ordinal).Select(Info).ToList() : new();
        if (panel is { } p)
        {
            // A known built-in panel (PocketTerm35: the KMS framebuffer): match its resolution, then any DRM framebuffer.
            foreach (var f in fbs) if ((f.W, f.H) == (p.W, p.H) || (f.W, f.H) == (p.H, p.W)) return f.Dev;
            foreach (var f in fbs) if (f.Name.ToLowerInvariant().Contains("drm")) return f.Dev;
            if (lcdOnly) return null;
        }
        foreach (var f in fbs)
        {
            string real = "";
            try { real = new DirectoryInfo("/sys/class/graphics/" + Path.GetFileName(f.Dev) + "/device").ResolveLinkTarget(true)?.FullName ?? ""; } catch { }
            if (LcdHints.Any(f.Name.ToLowerInvariant().Contains) || real.Contains("/spi")) return f.Dev;
        }
        if (lcdOnly) return null;
        foreach (var f in fbs)
            if (Math.Max(f.W, f.H) is > 0 and <= 480 || (Math.Max(f.W, f.H) is > 0 and <= 960 && Math.Min(f.W, f.H) <= 320)) return f.Dev;
        return fbs.Count > 0 ? fbs[0].Dev : null;
    }

    /// <summary>display.wait_framebuffer: wait for the panel instead of choosing early HDMI while its driver loads.</summary>
    public static string? Wait(string preferred, double timeout, bool lcdOnly, (int W, int H)? panel)
    {
        bool automatic = string.IsNullOrEmpty(preferred) || preferred == "auto";
        var deadline = DateTime.UtcNow.AddSeconds(Math.Max(0, timeout));
        while (true)
        {
            var dev = automatic ? Find(true, panel) : preferred;
            if (dev != null && File.Exists(dev)) return dev;
            if (DateTime.UtcNow >= deadline)
            {
                if (automatic && !lcdOnly) { dev = Find(false, panel); return dev != null && File.Exists(dev) ? dev : null; }
                return null;
            }
            Thread.Sleep(200);
        }
    }

    static string? Resolve(string preferred) => Wait(preferred, 10, false, PiNetMon.Core.Device.Current.Panel);

    /// <summary>As display.resolve_rotation: portrait/landscape choose from either native orientation; angles are kept.</summary>
    public static int ResolveRotation(string rotation, int w, int h)
    {
        if (rotation == "landscape") return w < h ? 90 : 0;
        if (rotation is "" or "portrait") return w > h ? 90 : 0;
        return int.TryParse(rotation, out var a) && a % 90 == 0 ? ((a % 360) + 360) % 360 : 0;
    }

    /// <summary>Detach the framebuffer console driver so fbcon never repaints the panel (console.py).</summary>
    static void DetachFbcon() => HoldConsole();

    /// <summary>console.ConsoleGuard.hold: detach fbcon; true when a binding changed.</summary>
    public static bool HoldConsole()
    {
        bool changed = false;
        try
        {
            foreach (var entry in Directory.GetDirectories("/sys/class/vtconsole", "vtcon*"))
            {
                var name = ReadSys(entry + "/name").ToLowerInvariant();
                if (!name.Contains("frame buffer") && !name.Contains("framebuffer")) continue;
                if (ReadSys(entry + "/bind") != "1") continue;
                Directory.CreateDirectory("/run/netmon");
                File.AppendAllText("/run/netmon/console-bindings", Path.GetFileName(entry) + "\n");
                File.WriteAllText(entry + "/bind", "0\n");
                changed = true;
            }
        }
        catch { }
        return changed;
    }

    /// <summary>console.ConsoleGuard.restore: rebind only what PiNetMon detached; keep failures for retry.</summary>
    public static bool RestoreConsoleBindings()
    {
        const string state = "/run/netmon/console-bindings";
        if (!File.Exists(state)) return true;
        var remaining = new List<string>();
        foreach (var name in File.ReadAllLines(state).Where(n => System.Text.RegularExpressions.Regex.IsMatch(n, "^vtcon[0-9]+$")).Distinct().OrderBy(n => n))
        {
            var entry = "/sys/class/vtconsole/" + name;
            try
            {
                var driver = File.ReadAllText(entry + "/name").ToLowerInvariant();
                if (!driver.Contains("frame buffer") && !driver.Contains("framebuffer")) { remaining.Add(name); continue; }
                File.WriteAllText(entry + "/bind", "1\n");
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { remaining.Add(name); }
        }
        if (remaining.Count > 0) File.WriteAllText(state, string.Join("\n", remaining) + "\n"); else File.Delete(state);
        // Recover the graphics-mode fallback too.
        foreach (var tty in new[] { "/dev/tty0", "/dev/tty1" })
        {
            int t = Libc.open(tty, Libc.O_RDWR);
            if (t < 0) continue;
            Libc.ioctl(t, KDSETMODE, (nint)0);
            var esc = System.Text.Encoding.ASCII.GetBytes("\x1b[?25h");
            fixed (byte* e = esc) Libc.write(t, e, esc.Length);
            Libc.close(t);
        }
        return remaining.Count == 0;
    }

    /// <summary>
    /// console.open_text_console (netmon --console-open, netmon-shell.service): give the panel back to the
    /// text console, show tty1 on the panel's framebuffer (fbcon otherwise picks fb0, often HDMI) and switch to it.
    /// </summary>
    public static bool OpenTextConsole(string preferred, int tty = 1)
    {
        bool ok = RestoreConsoleBindings();
        string? fb = null;
        try
        {
            var panel = PiNetMon.Core.Device.Current.Panel;
            fb = string.IsNullOrEmpty(preferred) || preferred == "auto" ? Find(true, panel) ?? Find(false, panel) : preferred;
        }
        catch (Exception e) { Console.WriteLine("netmon: could not find the panel framebuffer: " + e.Message); }
        var m = System.Text.RegularExpressions.Regex.Match(fb ?? "", "^/dev/fb([0-9]+)$");
        if (m.Success)
        {
            int f = Libc.open(fb!, Libc.O_RDWR);
            if (f >= 0)
            {
                uint* map = stackalloc uint[2];
                map[0] = (uint)tty;
                map[1] = uint.Parse(m.Groups[1].Value);
                if (Libc.ioctl(f, FBIOPUT_CON2FBMAP, (nint)map) != 0) Console.WriteLine($"netmon: cannot move tty{tty} to {fb}");
                Libc.close(f);
            }
        }
        int t = Libc.open("/dev/tty0", Libc.O_RDWR);
        if (t >= 0) { Libc.ioctl(t, VT_ACTIVATE, (nint)tty); Libc.close(t); }
        return ok;
    }

    void ConsoleGraphics(bool on)
    {
        // Stop the text console (and its cursor) drawing over the panel.
        foreach (var tty in new[] { "/dev/tty0", "/dev/tty1" })
        {
            int t = Libc.open(tty, Libc.O_RDWR);
            if (t < 0) continue;
            var esc = System.Text.Encoding.ASCII.GetBytes(on ? "\x1b[?25l" : "\x1b[?25h");
            fixed (byte* e = esc) Libc.write(t, e, esc.Length);
            Libc.ioctl(t, KDSETMODE, (nint)(on ? 1 : 0));
            if (on) ttyFd = t; else Libc.close(t);
            return;
        }
    }

    /// <summary>
    /// Show a frame. The canvas is converted into a panel-format copy first, then only the panel
    /// rows that changed are written. Comparing in panel space matters when the display is rotated:
    /// a few changed canvas rows become a few panel columns, which touch every panel row, so a
    /// canvas-space diff rewrote the whole SPI panel each frame (the screensaver ran at ~3 fps).
    /// </summary>
    public void Present(Canvas c)
    {
        int rowBytes = PhysW * (Bpp / 8);
        last ??= new uint[c.PixelWidth * c.PixelHeight];
        if (phys == null) { phys = new byte[rowBytes * PhysH]; shown = new byte[rowBytes * PhysH]; }
        bool full = !lastValid;
        fixed (byte* p = phys)
            if (!Write(c, p, rowBytes, full ? null : last, last)) return;   // nothing changed
        var cur = phys.AsSpan();
        var old = shown!.AsSpan();
        int y = 0;
        while (y < PhysH)
        {
            if (!full && cur.Slice(y * rowBytes, rowBytes).SequenceEqual(old.Slice(y * rowBytes, rowBytes))) { y++; continue; }
            // Copy a run of changed rows at once (gaps of a few unchanged rows are included).
            int start = y, end = y + 1, quiet = 0;
            while (end < PhysH && quiet < SpanGap)
            {
                bool same = !full && cur.Slice(end * rowBytes, rowBytes).SequenceEqual(old.Slice(end * rowBytes, rowBytes));
                quiet = same ? quiet + 1 : 0;
                end++;
            }
            end -= quiet;
            for (int r = start; r < end; r++)
                cur.Slice(r * rowBytes, rowBytes).CopyTo(new Span<byte>(mem + r * Stride, rowBytes));
            RowsWritten += end - start;
            cur.Slice(start * rowBytes, (end - start) * rowBytes).CopyTo(old.Slice(start * rowBytes));
            y = end;
        }
        lastValid = true;
    }

    const int SpanGap = 16;   // as display.FBDisplay.SPAN_GAP
    byte[]? phys, shown;

    /// <summary>Full raw framebuffer image for the dependency-free final shutdown hook (display.frame_bytes).</summary>
    public byte[] FrameBytes(Canvas c)
    {
        int bppB = Bpp / 8;
        long baseOff = (byte*)mem - (byte*)mapBase;
        var data = new byte[baseOff + (long)Stride * (PhysH - 1) + PhysW * bppB];
        fixed (byte* d = data) Write(c, d + baseOff, Stride, null, null);
        return data;
    }

    /// <summary>Convert the canvas into panel format at dst (rows dstStride apart). Canvas rows equal
    /// to prev are skipped; returns whether anything was converted.</summary>
    bool Write(Canvas c, byte* dstBase, int dstStride, uint[]? prev, uint[]? store)
    {
        int w = c.PixelWidth, h = c.PixelHeight;
        if (w != Width || h != Height) throw new ArgumentException("frame dimensions do not match the display");
        byte* src = c.Pixels;
        int sstride = c.Stride;
        int bppB = Bpp / 8;
        bool any = false;
        for (int y = 0; y < h; y++)
        {
            uint* row = (uint*)(src + y * sstride);
            if (prev != null)
                fixed (uint* p = prev) if (RowEqual(row, p + y * w, w)) continue;
            any = true;
            if (store != null) new ReadOnlySpan<uint>(row, w).CopyTo(store.AsSpan(y * w, w));
            for (int x = 0; x < w; x++)
            {
                uint px = row[x];
                int px_, py_;
                switch (Rotation)
                {
                    // Counter-clockwise, as pygame.transform.rotate in the Python build.
                    case 90: px_ = y; py_ = PhysH - 1 - x; break;
                    case 180: px_ = PhysW - 1 - x; py_ = PhysH - 1 - y; break;
                    case 270: px_ = PhysW - 1 - y; py_ = x; break;
                    default: px_ = x; py_ = y; break;
                }
                byte* dst = dstBase + py_ * dstStride + px_ * bppB;
                uint r = (px >> 16) & 255, g = (px >> 8) & 255, b = px & 255;
                uint v = ((r >> (8 - rLen)) << rOff) | ((g >> (8 - gLen)) << gOff) | ((b >> (8 - bLen)) << bOff);
                if (Bpp == 16) *(ushort*)dst = (ushort)v;
                else
                {
                    if (tLen > 0) v |= ((1u << tLen) - 1) << tOff;
                    else v |= ~((((1u << rLen) - 1) << rOff) | (((1u << gLen) - 1) << gOff) | (((1u << bLen) - 1) << bOff));
                    *(uint*)dst = v;
                }
            }
        }
        return any;
    }

    bool lastValid;
    public bool RestoreConsole;
    public void Invalidate() => lastValid = false;

    static bool RowEqual(uint* a, uint* b, int n) =>
        new ReadOnlySpan<uint>(a, n).SequenceEqual(new ReadOnlySpan<uint>(b, n));

    public void Dispose()
    {
        // Keep the last frame (and graphics mode) through restarts, like the Python app.
        if (RestoreConsole) ConsoleGraphics(false);
        if (ttyFd >= 0) { Libc.close(ttyFd); ttyFd = -1; }
        if (fd < 0) { System.Runtime.InteropServices.NativeMemory.Free(mapBase); return; }
        Libc.munmap(mapBase, length);
        Libc.close(fd);
    }
}
