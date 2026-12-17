using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Native;
using PiNetMon.Platform;
using PiNetMon.Screens;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon;

public static class Cli
{
    const string Usage = @"usage: pinetmon [options]

  --device NAME        hardware profile: standard or pocketterm35
                       (default: the one chosen at install time, /etc/netmon/device)
  --config PATH        config file (default /etc/netmon/config.json)
  --calibrate          force touch calibration on start
  --splash             draw the boot screen and exit (netmon-splash.service)
  --wait SECONDS       with --splash: how long to wait for the panel (default 10)
  --console-watch      keep the text console off the panel (netmon-console.service)
  --console-restore    give the panel back to the text console
  --console-open       show the tty1 login on the panel (netmon-shell.service)
  --info               list framebuffers, touch, keyboards and D-Bus, then exit
  --selftest           check that commands finish and stop cleanly, then exit
  --screenshots DIR    render every screen to PNGs (no hardware needed) and exit
  --version            print the version and exit";

    public static int Run(string[] args)
    {
        string? device = null, config = null, shots = null;
        bool calibrate = false, info = false, splash = false, watch = false, restore = false, openConsole = false;
        double wait = 10;
        for (int i = 0; i < args.Length; i++)
        {
            string Next() => i + 1 < args.Length ? args[++i] : throw new ArgumentException($"{args[i]} needs a value");
            switch (args[i])
            {
                case "--device": device = Next(); break;
                case "--config": config = Next(); break;
                case "--calibrate": calibrate = true; break;
                case "--info": info = true; break;
                case "--splash": splash = true; break;
                case "--wait": wait = double.Parse(Next(), System.Globalization.CultureInfo.InvariantCulture); break;
                case "--console-watch": watch = true; break;
                case "--console-restore": restore = true; break;
                case "--console-open": openConsole = true; break;
                case "--screenshots": shots = Next(); break;
                case "--dbus-selftest": return DbusSelfTest();
                case "--selftest": return SelfTest();
                case "--version": Console.WriteLine($"PiNetMon {App.Version} (native)"); return 0;
                case "-h": case "--help": Console.WriteLine(Usage); return 0;
                default: Console.Error.WriteLine($"pinetmon: unknown option {args[i]}\n{Usage}"); return 2;
            }
        }
        var path = Environment.GetEnvironmentVariable("PATH") ?? "/usr/bin:/bin";
        if (!path.Contains("/usr/sbin")) Environment.SetEnvironmentVariable("PATH", path + ":/usr/sbin:/sbin");
        if (shots != null) return Screenshots.Render(shots);
        var profile = device != null ? Device.SetCurrent(device) : Device.Current;
        if (info) return Info(profile);
        if (restore) return Framebuffer.RestoreConsoleBindings() ? 0 : 1;
        if (openConsole) return Framebuffer.OpenTextConsole(Cfg(new Config(config), "framebuffer", "auto")) ? 0 : 1;
        if (watch) return ConsoleWatch();
        if (splash) return BootSplash(profile, config, wait);
        return RunDevice(profile, config, calibrate);
    }

    /// <summary>Command runner checks: a finished command must report done, Stop must end a running one.</summary>
    static int SelfTest()
    {
        int failures = 0;
        void Check(string name, bool ok, string detail)
        {
            Console.WriteLine($"{(ok ? "ok  " : "FAIL")} {name}{(detail != "" ? " - " + detail : "")}");
            if (!ok) failures++;
        }
        bool WaitDone(N.JobBase j, double seconds)
        {
            var until = DateTime.UtcNow.AddSeconds(seconds);
            while (j.Running && DateTime.UtcNow < until) Thread.Sleep(20);
            return !j.Running;
        }
        var quick = new N.Job(new[] { "sh", "-c", "echo out; echo err >&2; exit 3" });
        bool done = WaitDone(quick, 5);
        Check("finished command reports done", done, "");
        if (done)
        {
            Check("exit code kept", quick.Rc == 3, $"rc={quick.Rc}");
            var lines = quick.Lines.All().Select(l => l.Text).ToList();
            Check("stdout and stderr captured", lines.Contains("out") && lines.Contains("err"), string.Join(",", lines));
        }
        var silent = new N.Job(new[] { "true" });
        Check("command with no output reports done", WaitDone(silent, 5), "");
        var slow = new N.Job(new[] { "sleep", "30" });
        Thread.Sleep(300);
        slow.Stop();
        Check("Stop ends a running command", WaitDone(slow, 5), "");
        var trap = new N.Job(new[] { "sh", "-c", "trap '' INT; sleep 30" });
        Thread.Sleep(300);
        trap.Stop();
        Check("Stop ends a command that ignores Ctrl+C", WaitDone(trap, 6), "");
        var diag = new DiagJob(j =>
        {
            var sw = System.Diagnostics.Stopwatch.StartNew();
            var (rc, o) = j.Command(new[] { "sh", "-c", "echo hello" }, 8);
            j.Emit($"rc={rc} out={o.Trim()} seconds={sw.Elapsed.TotalSeconds:0.0}");
        });
        WaitDone(diag, 10);
        var last = diag.Lines.All().LastOrDefault().Text ?? "";
        Check("DiagJob.Command returns promptly", last.StartsWith("rc=0 out=hello") && double.Parse(last.Split("seconds=")[1], System.Globalization.CultureInfo.InvariantCulture) < 2, last);
        if (N.Have("traceroute"))
        {
            // Screen level: Traceroute finishes and its button returns to Start.
            using var canvas = new Canvas(480, 320, 1);
            var app = new App(Config.InMemory(), canvas, headless: true);
            var trace = new TraceScreen(app);
            trace.Preset("127.0.0.1");
            trace.Go();
            var until = DateTime.UtcNow.AddSeconds(20);
            while (trace.IsRunning && DateTime.UtcNow < until) { trace.Update(); Thread.Sleep(50); }
            trace.Update();
            Check("Traceroute finishes and offers Start again", !trace.IsRunning && trace.GoButtonLabel.Contains("Start"), trace.GoButtonLabel);
        }
        SpeedStopChecks(Check);
        UpdateScreenChecks(Check);
        CableChecks(Check);
        PanelChecks(Check);
        var (src, so) = N.Sh(new[] { "sh", "-c", "echo sh-ok" }, 5);
        Check("N.Sh", src == 0 && so.Trim() == "sh-ok", $"rc={src}");
        var swc = System.Diagnostics.Stopwatch.StartNew();
        var (brc, bo) = N.Sh(new[] { "sh", "-c", "sleep 30 & echo bg-ok" }, 2);
        Check("N.Sh not held open by a background child", brc == 0 && bo.Contains("bg-ok") && swc.Elapsed.TotalSeconds < 5, $"rc={brc} {swc.Elapsed.TotalSeconds:0.0}s");
        swc.Restart();
        var wide = TcpPortScan.ParsePorts("1-2000000000");
        Check("port range is clamped before expanding", wide.Count == 65535 && swc.Elapsed.TotalSeconds < 2, $"{wide.Count} ports {swc.Elapsed.TotalSeconds:0.00}s");
        bool overflow = false;
        try { IpConfig.ParseMask("99999999999"); } catch (FormatException) { overflow = true; }
        Check("oversized prefix is a FormatException", overflow, "");
        Console.WriteLine(failures == 0 ? "All checks passed" : $"{failures} check(s) failed");
        return failures == 0 ? 0 : 1;
    }

    /// <summary>Screensaver on a rotated SPI panel: only the rows the ball crosses are written, and
    /// the panel always matches a full redraw.</summary>
    static void PanelChecks(Action<string, bool, string> check)
    {
        foreach (var (name, rotation) in new[] { ("landscape", "landscape"), ("portrait", "portrait") })
        {
            using var fb = new Framebuffer(320, 480, 16, rotation);
            using var canvas = new Canvas(fb.Width, fb.Height, 1);
            var app = new App(Config.InMemory(), canvas, headless: true);
            var saver = new ScreensaverScreen(app);
            saver.EnsureBuilt();
            app.Stack.Add(saver);
            int frames = 60;
            saver.Update(); app.Dirty = true; app.Render(); fb.Present(canvas);   // first, full frame
            long before = fb.RowsWritten;
            var t0 = App.Now();
            for (int i = 0; i < frames; i++)
            {
                Thread.Sleep(5);
                saver.Update(); app.Dirty = true; app.Render(); fb.Present(canvas);
            }
            double perFrame = (fb.RowsWritten - before) / (double)frames;
            check($"screensaver ({name}): rows written per frame", perFrame < fb.PhysH * 0.35, $"{perFrame:0} of {fb.PhysH} panel rows");
            check($"screensaver ({name}): panel matches a full redraw", fb.Contents().AsSpan().SequenceEqual(fb.FrameBytes(canvas)), "");
        }
    }

    /// <summary>Cable verdicts (same cases as the Python tests) and a retried invalid reading.</summary>
    static void CableChecks(Action<string, bool, string> check)
    {
        PairResult P(string l, string s, double? d = null) => new(l, s, d, 0, 0);
        var good = CableTest.Verdict(new() { P("A", "Open", 2.5), P("B", "Open", 2.4), P("C", "Open", 2.6), P("D", "Open", 2.5) })!;
        check("cable: four equal opens = good cable", good.Kind == "pass" && good.Headline == "All 4 pairs reach the far end" && good.Detail.Contains("2.6 m"), good.Headline);
        var brk = CableTest.Verdict(new() { P("A", "Open", 25.0), P("B", "Open", 11.2), P("C", "Open", 24.6), P("D", "Open", 25.1) })!;
        check("cable: one short open = break", brk.Kind == "fail" && brk.Headline == "Pair B break at 11.2 m", brk.Headline);
        var near = CableTest.Verdict(new() { P("A", "Open", 2.0), P("B", "Open", 2.5), P("C", "Open", 2.4), P("D", "Open", 2.5) })!;
        check("cable: short runs allow half a metre", near.Kind == "pass", near.Headline);
        var term = CableTest.Verdict(new() { P("A", "OK"), P("B", "OK"), P("C", "OK"), P("D", "OK") })!;
        check("cable: all OK = terminated", term.Kind == "pass" && term.Headline.Contains("terminated"), term.Headline);
        var mixed = CableTest.Verdict(new() { P("A", "OK"), P("B", "OK"), P("C", "Open", 3.1), P("D", "OK") })!;
        check("cable: open beside terminated = break", mixed.Headline == "Pair C break at 3.1 m", mixed.Headline);
        var sh = CableTest.Verdict(new() { P("A", "Open", 5.0), P("B", "Short", 1.5), P("C", "Open", 5.0), P("D", "Cross-short", 1.6) })!;
        check("cable: short reported first", sh.Headline == "Pair B short at 1.5 m (+1 more)", sh.Headline);
        // 244 ticks ≈ 2.5 m at 69% NVP; first reading invalid (0x0008), second good.
        var job = new CableJob("eth0", 69, () => new FakeMdio(0x2222, new[] { 244, 240, 248, 244 }, 0x0008, 0));
        var until = DateTime.UtcNow.AddSeconds(15);
        while (job.Running && DateTime.UtcNow < until) Thread.Sleep(50);
        var lines = job.Lines.All().Select(l => l.Text).ToList();
        check("cable: invalid reading retried", lines.Any(l => l.StartsWith("Attempt 1 of 3")) && job.Verdict?.Kind == "pass", job.Verdict?.Headline ?? job.Reason);
        var bad = new CableJob("eth0", 69, () => new FakeMdio(0x2222, new[] { 244, 240, 248, 244 }, 0x0008));
        until = DateTime.UtcNow.AddSeconds(15);
        while (bad.Running && DateTime.UtcNow < until) Thread.Sleep(50);
        check("cable: always invalid gives a reason", bad.Pairs.Count == 0 && bad.Reason.Contains("unplug the far end"), bad.Reason);
    }

    /// <summary>Device → Update with a stand-in updater: the check finishes, then Install runs it.</summary>
    static void UpdateScreenChecks(Action<string, bool, string> check)
    {
        if (Directory.Exists("/run/systemd/system")) return;   // on a unit this would start a real install
        var dir = Directory.CreateTempSubdirectory("pinetmon-selftest").FullName;
        var updater = Path.Combine(dir, "netmon-update");
        File.WriteAllText(updater, "#!/bin/sh\n" +
            "if [ \"$1\" = --check ]; then echo '    Installed: 2.0.0   Package: 2.0.1'; echo 'Check only: an update is available.'; exit 0; fi\n" +
            "echo 'PiNetMon updated to 2.0.1.'\n");
        File.SetUnixFileMode(updater, (UnixFileMode)0b111_101_101);
        var oldPath = Environment.GetEnvironmentVariable("PATH");
        Environment.SetEnvironmentVariable("PATH", dir + ":" + oldPath);
        try
        {
            using var canvas = new Canvas(480, 320, 1);
            var app = new App(Config.InMemory(), canvas, headless: true);
            var screen = new UpdateScreen(app);
            screen.EnsureBuilt();
            screen.OnEnter();
            var until = DateTime.UtcNow.AddSeconds(10);
            while (screen.State == "checking" && DateTime.UtcNow < until) { screen.Update(); Thread.Sleep(50); }
            check("Update check finishes and offers Install", screen.State == "available" && screen.InstallEnabled, screen.State);
            screen.TapInstall(); screen.TapInstall();   // tap twice to confirm
            until = DateTime.UtcNow.AddSeconds(10);
            while (screen.State != "done" && DateTime.UtcNow < until) { screen.Update(); Thread.Sleep(100); }
            check("Install runs the updater to the end", screen.State == "done", screen.State);
        }
        catch (Exception e) { check("Update screen", false, e.Message); }
        finally
        {
            Environment.SetEnvironmentVariable("PATH", oldPath);
            try { Directory.Delete(dir, true); } catch { }
        }
    }

    /// <summary>Stop must end the built-in speed test promptly in every phase, even mid-transfer.</summary>
    static void SpeedStopChecks(Action<string, bool, string> check)
    {
        // Local stand-in for speed.cloudflare.com that stalls: latency replies hang, downloads
        // trickle forever and uploads are read slowly.
        var listener = new System.Net.HttpListener();
        int port = 0;
        for (int p = 18080; p < 18100 && port == 0; p++)
        {
            try { listener = new System.Net.HttpListener(); listener.Prefixes.Add($"http://127.0.0.1:{p}/"); listener.Start(); port = p; }
            catch (System.Net.HttpListenerException) { }
        }
        if (port == 0) { check("speed test stop (local server)", false, "no free port"); return; }
        string stallPhase = "ping";
        var server = new Thread(() =>
        {
            while (listener.IsListening)
            {
                System.Net.HttpListenerContext ctx;
                try { ctx = listener.GetContext(); } catch { return; }
                ThreadPool.QueueUserWorkItem(_ =>
                {
                    try
                    {
                        var path = ctx.Request.Url!.PathAndQuery;
                        var o = ctx.Response;
                        if (path.StartsWith("/cdn-cgi/trace")) { var b = System.Text.Encoding.ASCII.GetBytes("ip=127.0.0.1\ncolo=TST\nloc=GB\n"); o.OutputStream.Write(b); }
                        else if (path.StartsWith("/meta")) o.StatusCode = 404;
                        else if (path == "/__down?bytes=0") { if (stallPhase == "ping") Thread.Sleep(60000); }
                        else if (path.StartsWith("/__down")) { o.SendChunked = true; var chunk = new byte[1024]; for (int i = 0; i < 6000; i++) { o.OutputStream.Write(chunk); o.OutputStream.Flush(); Thread.Sleep(10); } }
                        else if (path.StartsWith("/__up")) { var buf = new byte[1024]; while (ctx.Request.InputStream.Read(buf) > 0) Thread.Sleep(10); }
                        o.Close();
                    }
                    catch { }
                });
            }
        }) { IsBackground = true };
        server.Start();
        Environment.SetEnvironmentVariable("PINETMON_SPEED_HOST", $"http://127.0.0.1:{port}");
        try
        {
            foreach (var phase in new[] { "ping", "down", "up" })
            {
                stallPhase = phase;
                var task = new CloudflareTask(null, duration: 30, streams: 2);
                task.Start();
                var until = DateTime.UtcNow.AddSeconds(15);
                while (task.Phase != phase && !task.Done && DateTime.UtcNow < until) Thread.Sleep(20);
                if (phase == "up")   // upload starts after a 30 s download: stop that one first
                {
                    check("speed test reached download", task.Phase == "down", task.Phase);
                    break;
                }
                Thread.Sleep(700);
                var sw = System.Diagnostics.Stopwatch.StartNew();
                task.Stop();
                while (!task.Done && sw.Elapsed.TotalSeconds < 10) Thread.Sleep(20);
                check($"speed test Stop during {phase}", task.Done && sw.Elapsed.TotalSeconds < 2,
                    $"{sw.Elapsed.TotalSeconds:0.00} s, phase {task.Phase}, error {task.Error ?? "none"}");
                check($"stopped {phase} test shows as stopped, not failed", task.Phase == "cancelled" && task.Error == null, task.Phase);
            }
            // Upload: a 1-second download, then stop during the upload.
            stallPhase = "up";
            var up = new CloudflareTask(null, duration: 1, streams: 2);
            up.Start();
            var deadline = DateTime.UtcNow.AddSeconds(20);
            while (up.Phase != "up" && !up.Done && DateTime.UtcNow < deadline) Thread.Sleep(20);
            Thread.Sleep(300);
            var t = System.Diagnostics.Stopwatch.StartNew();
            up.Stop();
            while (!up.Done && t.Elapsed.TotalSeconds < 10) Thread.Sleep(20);
            check("speed test Stop during up", up.Done && t.Elapsed.TotalSeconds < 2, $"{t.Elapsed.TotalSeconds:0.00} s, phase {up.Phase}, error {up.Error ?? "none"}");
        }
        finally
        {
            Environment.SetEnvironmentVariable("PINETMON_SPEED_HOST", null);
            listener.Close();
        }
    }

    static int DbusSelfTest()
    {
        using var bus = DBus.System();
        const string D = "org.freedesktop.DBus", P = "/org/freedesktop/DBus";
        var props = bus.GetAll(D, P, D);
        Console.WriteLine("GetAll: " + string.Join(", ", props.Select(kv => kv.Key + "=" + (kv.Value is System.Collections.IEnumerable e && kv.Value is not string ? "[" + string.Join(",", e.Cast<object>()) + "]" : kv.Value))));
        var cred = (System.Collections.IDictionary)bus.Call(D, P, D, "GetConnectionCredentials", "s", new object?[] { bus.UniqueName })[0]!;
        Console.WriteLine("Credentials: " + string.Join(", ", DBus.Unwrap(cred).Select(kv => kv.Key + "=" + kv.Value)));
        bus.Call(D, P, D, "UpdateActivationEnvironment", "a{ss}", new object?[] { new Dictionary<string, string> { ["PINETMON_TEST"] = "1" } });
        var nested = new Dictionary<string, Dictionary<string, Variant>> { ["a"] = new() { ["x"] = Variant.Bytes(new byte[] { 1, 2 }), ["y"] = Variant.X(6000), ["z"] = Variant.B(true) } };
        try { bus.Call(D, P, D, "NoSuchMethod", "a{sa{sv}}ooa{sv}", new object?[] { nested, new ObjPath("/"), new ObjPath("/"), new Dictionary<string, Variant>() }); }
        catch (DBusException e) { Console.WriteLine("Nested marshal accepted by daemon, error as expected: " + e.Short); }
        Console.WriteLine("OK");
        return 0;
    }

    /// <summary>netmon.console --watch: keep fbcon detached through startup and shutdown.</summary>
    static int ConsoleWatch()
    {
        bool running = true;
        using var t = PosixSignalRegistration.Create(PosixSignal.SIGTERM, c => { c.Cancel = true; running = false; });
        using var i = PosixSignalRegistration.Create(PosixSignal.SIGINT, c => { c.Cancel = true; running = false; });
        while (running) { Framebuffer.HoldConsole(); Thread.Sleep(250); }
        return 0;   // fbcon stays detached: shutdown still needs the final frame visible
    }

    /// <summary>netmon.splash: branded boot frame; no network or touch needed. Never fails the boot.</summary>
    static int BootSplash(Profile profile, string? configPath, double wait)
    {
        var cfg = new Config(configPath);
        var dev = Framebuffer.Wait(Cfg(cfg, "framebuffer", "auto"), Math.Min(15, Math.Max(0, wait)), true, profile.Panel);
        if (dev == null) { Console.WriteLine("netmon-splash: display framebuffer not available; continuing boot"); return 0; }
        try
        {
            using var fb = new Framebuffer(dev, profile.Rotate ? Cfg(cfg, "rotation", "portrait") : "0");
            using var canvas = new Canvas(fb.Width, fb.Height, profile.UiScale((fb.Width, fb.Height)));
            Splash.Render(canvas, "boot", cfg.Str("device_name"));
            fb.Present(canvas);
            PreparePowerFrames(fb, canvas);
            Console.WriteLine("netmon-splash: " + fb.Describe());
        }
        catch (Exception e) when (e is IOException or ArgumentException) { Console.WriteLine("netmon-splash: could not draw boot screen: " + e.Message); }
        return 0;   // frame and graphics mode stay for the app's handover
    }

    /// <summary>Raw restart/shutdown frames for the final systemd hook, which has only dd.</summary>
    public static void PreparePowerFrames(Framebuffer fb, Canvas canvas, string directory = "/run/netmon")
    {
        try
        {
            Directory.CreateDirectory(directory);
            var marker = Path.Combine(directory, "framebuffer");
            if (File.Exists(marker)) File.Delete(marker);
            foreach (var (file, state) in new[] { ("restart.fb", "restart"), ("shutdown.fb", "safe") })
            {
                Splash.Render(canvas, state);
                var path = Path.Combine(directory, file);
                File.WriteAllBytes(path + ".tmp", fb.FrameBytes(canvas));
                File.Move(path + ".tmp", path, true);
            }
            File.WriteAllText(marker + ".tmp", fb.Device + "\n");
            File.Move(marker + ".tmp", marker, true);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Console.WriteLine("netmon: power screen preparation unavailable: " + e.Message); }
    }

    static int Info(Profile profile)
    {
        Console.WriteLine($"device profile: {profile.Name} ({profile.Label})");
        if (Directory.Exists("/sys/class/graphics"))
            foreach (var d in Directory.GetDirectories("/sys/class/graphics", "fb*").OrderBy(x => x))
            {
                string Rd(string f) { try { return File.ReadAllText(Path.Combine(d, f)).Trim(); } catch { return "?"; } }
                Console.WriteLine($"framebuffer: /dev/{Path.GetFileName(d)} {Rd("name")} {Rd("virtual_size")} {Rd("bits_per_pixel")}bpp");
            }
        var q = new System.Collections.Concurrent.ConcurrentQueue<Ev>();
        var touch = Touch.Open("auto", 1, 1, null, q);
        Console.WriteLine("touch device: " + (touch?.Describe() ?? "none found"));
        if (profile.Keyboard)
        {
            var boards = Keys.Find();
            Console.WriteLine("keyboard: " + (boards.Count > 0 ? string.Join(", ", boards) : "none found"));
        }
        try
        {
            using var bus = DBus.System();
            var names = (List<object?>)bus.Call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames")[0]!;
            Console.WriteLine($"d-bus: connected as {bus.UniqueName} · NetworkManager {(names.Contains("org.freedesktop.NetworkManager") ? "yes" : "no")} · BlueZ {(names.Contains("org.bluez") ? "yes" : "no")}");
        }
        catch (Exception e) { Console.WriteLine("d-bus: unavailable (" + e.Message + ")"); }
        var bt = Bt.ListAdapters();
        Console.WriteLine("bluetooth: " + (bt.Count > 0 ? string.Join(", ", bt.Select(a => $"{a.Label} {a.Address}")) : "none"));
        return 0;
    }

    static int RunDevice(Profile profile, string? configPath, bool forceCalibrate)
    {
        var cfg = new Config(configPath);
        // Devices without rotation always use the panel's native landscape orientation.
        var rotation = profile.Rotate ? Cfg(cfg, "rotation", "portrait") : "0";
        Framebuffer fb;
        try { fb = new Framebuffer(Cfg(cfg, "framebuffer", "auto"), rotation); }
        catch (IOException e) { Console.Error.WriteLine("netmon: " + e.Message); return 2; }
        Console.WriteLine("netmon: display " + fb.Describe());
        double scale = profile.UiScale((fb.Width, fb.Height));
        var canvas = new Canvas(fb.Width, fb.Height, scale);
        Console.WriteLine($"netmon: device {profile.Name}, interface scale {scale:0.00} ({canvas.Width}x{canvas.Height} design units)");

        PreparePowerFrames(fb, canvas);
        Splash.Render(canvas, "boot", cfg.Str("device_name"));
        fb.Present(canvas);

        var app = new App(cfg, canvas, fb);
        double[]? cal = cfg.Get("calibration") is JsonArray ja && ja.Count == 6 ? ja.Select(v => v!.GetValue<double>()).ToArray() : null;
        app.TouchInput = Touch.Open(Cfg(cfg, "touch_device", "auto"), canvas.Width, canvas.Height, cal, app.Events);
        if (app.TouchInput != null)
        {
            app.TouchInput.Scale = scale;
            Console.WriteLine("netmon: touch " + app.TouchInput.Describe());
        }
        else Console.Error.WriteLine("netmon: no touch device found");
        if (profile.Keyboard)
        {
            app.KeyInput = new Keys(app.Events);
            Console.WriteLine("netmon: keyboard " + app.KeyInput.Describe());
        }

        void Stop() { app.PowerAction ??= "stopping"; app.Running = false; }
        using var sigterm = PosixSignalRegistration.Create(PosixSignal.SIGTERM, c => { c.Cancel = true; Stop(); });
        using var sigint = PosixSignalRegistration.Create(PosixSignal.SIGINT, c => { c.Cancel = true; Stop(); });

        app.Push(new MenuScreen(app));
        // Capacitive panels report screen coordinates directly; --calibrate stays available as a repair tool.
        if (app.TouchInput != null && (forceCalibrate || (profile.Calibrate && cal == null))) app.Push(new CalibrateScreen(app));
        Reports.UsbReaderWatcher? watcher = null;
        if (cfg.Bool("usb_report_reader", true)) { watcher = new Reports.UsbReaderWatcher(); watcher.Start(); }
        int code;
        try { code = app.Run(); }
        finally
        {
            watcher?.Stop();
            if (!AutoTestUi.FinishJobs(app)) Console.WriteLine("netmon: AutoTest cleanup exceeded exit grace period");
            if (app.PowerAction != null && app.PowerAction != "shell")   // leaving for the console is not a shutdown
            {
                Splash.Render(canvas, app.PowerAction == "reboot" ? "restart" : "stopping", cfg.Str("device_name"));
                fb.Invalidate();
                fb.Present(canvas);
            }
            fb.Dispose();   // keeps the last frame through application restarts and rotations
        }
        return code;
    }

    static string Cfg(Config cfg, string key, string dflt)
    {
        var n = cfg.Get(key);
        return n == null ? dflt : n.ToString();
    }
}

/// <summary>Offscreen render of every screen, with demo data where hardware would normally supply it.</summary>
static class Screenshots
{
    static readonly (string Name, string Device, int W, int H)[] Targets =
    {
        ("landscape", "standard", 480, 320),
        ("portrait", "standard", 320, 480),
        ("pocketterm35", "pocketterm35", 640, 480),
    };

    public static int Render(string dir)
    {
        foreach (var (name, dev, w, h) in Targets)
        {
            var outDir = Path.Combine(dir, name);
            Directory.CreateDirectory(outDir);
            var profile = Device.SetCurrent(dev);
            using var canvas = new Canvas(w, h, profile.UiScale((w, h)));
            var cfg = Config.InMemory();
            cfg.Set("device_name", "PiNetMon-Lab");
            cfg.Set("autotest_site", "Head office");
            cfg.Set("autotest_outlet", "Desk 2.14");
            cfg.Set("survey_name", "Warehouse ground floor");
            cfg.Set("survey_grid", "4x6");
            var app = new App(cfg, canvas, headless: true) { Status = new Status("eth0", true, true, true, 1000, "full", false, "192.168.10.37/24") };
            int n = 0;
            void Shot(string file, Screen s, Action? prepare = null, int updates = 1, bool enter = false)
            {
                try
                {
                    app.Stack.Clear();
                    s.EnsureBuilt();
                    app.Stack.Add(s);
                    if (enter) s.OnEnter();
                    prepare?.Invoke();
                    for (int i = 0; i < updates; i++) s.Update();
                    app.Dirty = true;
                    app.Render();
                    canvas.SavePng(Path.Combine(outDir, $"{++n:00}-{file}.png"));
                }
                catch (Exception e) { Console.Error.WriteLine($"{name}/{file}: {e.GetType().Name}: {e.Message}"); }
            }

            var menu = new MenuScreen(app);
            for (int t = 0; t < MenuScreen.BuildPages().Length; t++) { int k = t; Shot($"menu-{k + 1}", menu, () => menu.SelectTab(k)); }
            var ping = new PingScreen(app);
            Shot("ping", ping, () => ping.LoadDemo(IcmpPing.Demo("1.1.1.1", "1.1.1.1", DemoRtts())));
            Shot("autotest", new AutoTestScreen(app));
            Shot("autotest-results", AutoTestResultsScreen.FromReport(app, DemoReport()), null, 3, enter: true);
            Shot("autotest-profile", new ProfileScreen(app, AutoTest.BuiltinProfiles()[1]));
            var state = new WifiState { Bss = DemoBss(), Version = 1 };
            Shot("wifi-channels-2g", new ChannelScreen(app, state));
            var ch5 = new ChannelScreen(app, state);
            Shot("wifi-channels-5g", ch5, () => ch5.Widgets.OfType<Button>().First(b => b.Label == "2.4 GHz").OnTap!());
            Shot("heatmap-setup", new HeatmapSetupScreen(app, "wlan0"));
            Shot("heatmap-survey", new SurveyScreen(app, DemoSurvey(), "wlan0"));
            var bt = new BluetoothScreen(app) { Scanner = new BtScanner { Devices = DemoBt() } };
            Shot("bluetooth", bt);
            Shot("bluetooth-radar", new BtRadarScreen(app, bt), null, 2);
            var first = bt.Scanner.Devices.Keys.First();
            Shot("bluetooth-find", new BtFindScreen(app, bt, first), null, 2);
            Shot("bluetooth-detail", new BtDeviceScreen(app, bt, bt.Scanner.Devices.Keys.Skip(1).First()));
            var cableGood = new CableScreen(app);
            Shot("cable-good", cableGood, () => { var j = cableGood.StartSimulated(() => new FakeMdio(0x2222, new[] { 244, 240, 248, 244 })); while (j.Running) Thread.Sleep(20); }, 2);
            var cableBreak = new CableScreen(app);
            Shot("cable-break", cableBreak, () => { var j = cableBreak.StartSimulated(() => new FakeMdio(0x2222, new[] { 2440, 1090, 2400, 2445 })); while (j.Running) Thread.Sleep(20); }, 2);
            Shot("interfaces", new InterfaceScreen(app));
            Shot("ip-settings", new IpConfigScreen(app));
            Shot("settings", new SettingsScreen(app));
            Shot("system", new SystemScreen(app));
            Shot("usb-prep", new UsbPrepScreen(app));
            Shot("update", new UpdateScreen(app));
            Shot("port-spoof", new PortSpoofScreen(app));
            Shot("keyboard", new KeyboardScreen(app, "Site name", "Head office", _ => { }));
            Splash.Render(canvas, "boot", "PiNetMon-Lab");
            canvas.SavePng(Path.Combine(outDir, $"{++n:00}-splash.png"));
            Console.WriteLine($"{name}: {n} screens");
        }
        return 0;
    }

    static List<double?> DemoRtts()
    {
        var rnd = new Random(7);
        var wan = Enumerable.Range(0, 70).Select(i => (double?)(9.5 + rnd.NextDouble() * 3 + (i % 17 == 9 ? 14 : 0))).ToList();
        wan[51] = null;
        return wan;
    }

    static JsonObject DemoReport()
    {
        var r = Reports.NewReport("Head office", "Desk 2.14", "PiNetMon-Lab", new JsonObject { ["name"] = "eth0", ["label"] = "Onboard Ethernet", ["kind"] = "ethernet" }, "Office network", "", "TJ");
        var checks = new (string, string, string, string)[]
        {
            ("Link", "pass", "1000 Mb/s · full", "eth0"),
            ("IPv4 address", "pass", "192.168.10.37/24", "Current configuration; AutoTest does not renew or replace the lease."),
            ("Default gateway", "pass", "192.168.10.1", "eth0"),
            ("Switch / port", "pass", "core-sw-02 / Gi1/0/14", "Observed LLDP/CDP information; absence is inconclusive."),
            ("Advertised VLAN", "pass", "20", "Advertised native/PVID information."),
            ("DHCP offers", "pass", "192.168.10.1", "DISCOVER only, random test MAC; existing lease unchanged."),
            ("Gateway reachability", "pass", "2/2 replies · 0.0% loss", "ICMP silence does not prove an outage."),
            ("DNS · example.com", "pass", "93.184.215.14", "11.4 ms · resolver 192.168.10.1 · bound to eth0"),
            ("TCP service", "pass", "example.com:443 connected", "93.184.215.14 · bound to eth0"),
            ("HTTPS / TLS", "pass", "HTTP 200", "Certificate verified."),
            ("Ping stability", "warning", "4/5 replies · 20.0% loss", "ICMP silence does not prove an outage."),
            ("Interface health", "pass", "No increase", "Selected NIC only; driver counters do not certify cabling."),
        };
        var arr = (JsonArray)r["checks"]!;
        foreach (var (nm, st, v, d) in checks) arr.Add(new JsonObject { ["name"] = nm, ["status"] = st, ["value"] = v, ["detail"] = d });
        r["status"] = "warning";
        return r;
    }

    static List<Bss> DemoBss()
    {
        var o = new List<Bss>();
        void A(string ssid, int ch, double sig, int width = 20, string band = "2.4 GHz") =>
            o.Add(new Bss { Ssid = ssid, Channel = ch, Signal = sig, Width = width, Band = band, Bssid = $"aa:bb:cc:{o.Count:x2}:10:01", Security = "WPA2", Std = "Wi-Fi 6" });
        A("BerryWorld-Corp", 1, -48); A("BerryWorld-Guest", 1, -55); A("Warehouse-Scan", 6, -61); A("BTHub-7F21", 6, -78);
        A("SKY8A12C", 11, -70); A("PrinterDirect", 11, -84); A("BerryWorld-Corp", 11, -66, 40);
        A("BerryWorld-Corp", 36, -52, 80, "5 GHz"); A("BerryWorld-Guest", 36, -57, 80, "5 GHz"); A("Warehouse-Scan", 52, -69, 40, "5 GHz");
        A("BTHub-7F21", 100, -80, 80, "5 GHz"); A("BerryWorld-Corp", 116, -63, 40, "5 GHz");
        return o;
    }

    static JsonObject DemoSurvey()
    {
        var s = Heatmap.NewSurvey("Warehouse ground floor", "PiNetMon-Lab", "wlan0", 3, (4, 6), "snake");
        var sig = new double[] { -48, -52, -58, -63, -70, -76, -55, -57, -61, -66, -72 };
        var walk = Heatmap.WalkCells(4, 6, "snake");
        for (int i = 0; i < sig.Length; i++)
        {
            var p = new JsonObject
            {
                ["at"] = Reports.UtcNow(), ["scans"] = 3,
                ["readings"] = new JsonArray(new JsonObject { ["bssid"] = "aa:bb:cc:00:10:01", ["ssid"] = "BerryWorld-Corp", ["signal"] = sig[i], ["channel"] = 36 }),
            };
            Heatmap.AddPoint(s, p, walk[i]);
        }
        return s;
    }

    static Dictionary<string, BtDevice> DemoBt()
    {
        var d = new Dictionary<string, BtDevice>();
        double now = BtDevice.Now();
        void A(string addr, string? name, int rssi, Dictionary<string, object?> extra)
        {
            var p = new Dictionary<string, object?> { ["Address"] = addr, ["AddressType"] = "random", ["RSSI"] = rssi };
            if (name != null) p["Name"] = name;
            foreach (var kv in extra) p[kv.Key] = kv.Value;
            var dev = new BtDevice(p);
            dev.RssiHist.Clear();
            for (int i = 40; i >= 0; i--) dev.RssiHist.Add((now - i * 0.5, rssi + (int)(3 * Math.Sin(i / 3.0))));
            d[addr] = dev;
        }
        byte[] Ib(int major, int minor) { var b = new byte[23]; b[0] = 2; b[1] = 0x15; for (int i = 2; i < 18; i++) b[i] = (byte)(i * 13); b[18] = (byte)(major >> 8); b[19] = (byte)major; b[20] = (byte)(minor >> 8); b[21] = (byte)minor; b[22] = unchecked((byte)-59); return b; }
        A("DC:A6:32:11:22:33", "Meeting Room Beacon", -58, new() { ["ManufacturerData"] = new Dictionary<int, byte[]> { [0x004C] = Ib(1, 7) } });
        A("F4:12:FA:9C:01:7E", "TJ's AirPods Pro", -49, new() { ["ManufacturerData"] = new Dictionary<int, byte[]> { [0x004C] = new byte[] { 0x07, 0x19, 0x01 } } });
        A("C8:3D:1E:44:55:66", null, -71, new() { ["ServiceData"] = new Dictionary<string, byte[]> { ["0000feed-0000-1000-8000-00805f9b34fb"] = new byte[] { 1, 2, 3 } } });
        A("E1:22:B4:0A:9F:12", "Zebra TC52", -66, new() { ["Class"] = 0x5a020c });
        A("D0:03:4B:77:88:99", "Polycom Trio", -80, new() { ["Appearance"] = 0x0040 });
        A("7A:1B:2C:3D:4E:5F", null, -88, new());
        return d;
    }
}
