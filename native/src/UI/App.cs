using System.Collections.Concurrent;
using System.Diagnostics;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Platform;
using PiNetMon.Screens;

namespace PiNetMon.UI;

public sealed record Status(string Iface = "?", bool Auto = true, bool Exists = false, bool Up = false, int? Speed = null,
    string Duplex = "", bool Wireless = false, string Ip = "", bool SupplyLow = false);

public sealed class App
{
    public const double HoldRecalSeconds = 6.0;
    public static readonly string Version = System.Reflection.Assembly.GetExecutingAssembly()
        .GetCustomAttributes(typeof(System.Reflection.AssemblyInformationalVersionAttribute), false)
        .OfType<System.Reflection.AssemblyInformationalVersionAttribute>().FirstOrDefault()?.InformationalVersion ?? "dev";

    public readonly Config Cfg;
    public readonly Canvas Canvas;
    public readonly Framebuffer? Display;
    public Touch? TouchInput;
    public Keys? KeyInput;
    public readonly Profile Profile;
    public int W => Canvas.Width;
    public int H => Canvas.Height;
    public readonly int HdrH = 36;
    public readonly Focus Focus;
    public readonly ConcurrentQueue<Ev> Events = new();
    public readonly List<Screen> Stack = new();
    public TextPopup? Popup;
    public List<(R, string)> OverflowRegions = new();
    (R Rect, string Value, int X, int Y)? overflowPress;
    public bool Dirty = true;
    bool animating;
    public bool Running = true;
    public string? PowerAction;
    public int ExitCode;
    public volatile Status Status = new();
    public volatile int StatusVersion;
    int seenStatus = -1;
    (double T, int Rx, int Ry)? hold;
    string? autoIface;
    public double LastInput = Now();
    public string? SmbPassword;   // Host SMB: kept in memory only
    public readonly List<N.JobBase> AutotestJobs = new();
    public System.Text.Json.Nodes.JsonObject? AutotestLastReport;
    public readonly Dictionary<string, (string Ssid, string Password)> AutotestWifiCredentials = new();   // RAM only
    public bool Headless;     // screenshot / test mode: no background status thread

    static readonly Stopwatch clock = Stopwatch.StartNew();
    public static double Now() => clock.Elapsed.TotalSeconds;

    public App(Config cfg, Canvas canvas, Framebuffer? display = null, bool headless = false)
    {
        Cfg = cfg; Canvas = canvas; Display = display; Headless = headless;
        Profile = Device.Current;
        Focus = new Focus(this);
        if (!headless) new Thread(StatusLoop) { IsBackground = true, Name = "status" }.Start();
    }

    // --- screen stack ------------------------------------------------------
    public void Push(Screen s)
    {
        s.EnsureBuilt();
        Stack.Add(s);
        s.OnEnter();
        Dirty = true;
    }

    public void Pop()
    {
        if (Stack.Count <= 1) return;
        var s = Stack[^1];
        Stack.RemoveAt(Stack.Count - 1);
        s.OnExit();
        Stack[^1].OnResume();
        Dirty = true;
    }

    public Screen Top => Stack[^1];

    public void Quit(int code = 0) { ExitCode = code; Running = false; }

    // --- status ------------------------------------------------------------
    /// <summary>The interface tools should use (resolves "auto").</summary>
    public string Iface => Cfg.Str("interface", "auto") == "auto" ? (autoIface ?? ResolveIface()) : Cfg.Str("interface");

    public string ResolveIface()
    {
        var want = Cfg.Str("interface", "auto");
        if (want == "auto") return autoIface = N.PickAuto();
        return want;
    }

    public void RefreshStatus()
    {
        var iface = ResolveIface();
        var li = N.Link(iface);
        bool low = false;
        if (Profile.SupplyMonitor)
        {
            var sup = Supply.Read();
            low = sup.TryGetValue("now", out var v) && v is bool b && b;
        }
        var st = new Status(iface, Cfg.Str("interface", "auto") == "auto", li.Exists, li.Carrier, li.Speed, li.Duplex,
            li.Wireless, li.Exists ? N.Ipv4Cidr(iface) : "", low);
        if (st != Status) { Status = st; StatusVersion++; }
    }

    void StatusLoop()
    {
        while (true)
        {
            try { RefreshStatus(); } catch { }
            Thread.Sleep(2000);
        }
    }

    public string SupplyWarning() => Status.SupplyLow ? "Low power" : "";

    public (Rgb Colour, string Text) StatusText(bool @short = false)
    {
        var st = Status;
        var iface = st.Iface;
        if (iface.Length > 8) iface = iface[..7] + "…";
        if (st.Auto) iface = "A:" + iface;
        if (!st.Exists) return (T.BAD, $"{iface} missing");
        if (!st.Up) return (T.BAD, $"{iface} no link");
        var ip = st.Ip.Split('/')[0];
        if (ip == "") ip = "no IP";
        var colour = st.Ip != "" ? T.GOOD : T.WARN;
        if (@short || st.Speed == null) return (colour, $"{iface} {ip}");
        var dup = st.Duplex switch { "full" => "/F", "half" => "/H", _ => "" };
        var sp = st.Speed >= 1000 ? $"{st.Speed / 1000}G" : $"{st.Speed}M";
        return (colour, $"{iface} {sp}{dup}  {ip}");
    }

    // --- input -------------------------------------------------------------
    public void Handle(Ev ev)
    {
        if (ev.Kind == "redraw") { Dirty = true; return; }
        if (ev.Kind == "quit") { Running = false; return; }
        LastInput = Now();
        if (ev.Kind == "key") { HandleKey(ev); Dirty = true; return; }
        Focus.Visible = false;
        if (Popup != null) { Popup.Touch(ev); Dirty = true; return; }
        if (ev.Kind == "down")
        {
            overflowPress = null;
            for (int i = OverflowRegions.Count - 1; i >= 0; i--)
                if (OverflowRegions[i].Item1.Collide(ev.X, ev.Y)) { overflowPress = (OverflowRegions[i].Item1, OverflowRegions[i].Item2, ev.X, ev.Y); break; }
        }
        else if (ev.Kind == "move" && overflowPress is { } op)
        {
            if (Math.Abs(ev.X - op.X) + Math.Abs(ev.Y - op.Y) > 12) overflowPress = null;
        }
        else if (ev.Kind == "up" && overflowPress is { } up && Stack.Count > 0)
        {
            overflowPress = null;
            if (up.Rect.Collide(ev.X, ev.Y) && Math.Abs(ev.X - up.X) + Math.Abs(ev.Y - up.Y) <= 12)
            {
                var screen = Top;
                var widget = screen.Captured;
                Action? action = TextPopup.Activation(widget, ev.X, ev.Y);
                if (screen.HdrTap) action = screen.OpenInterfaces;
                widget?.ResetPress();
                screen.Captured = null;
                screen.HdrTap = false;
                hold = null;
                Popup = new TextPopup(this, up.Value, action, screen);
                if (Popup.Open != null)
                {
                    if (widget is IPagedGrid) Popup.Open.Label = "Details";
                    else if (widget is Button b && b.Style == "field") Popup.Open.Label = "Edit";
                }
                Dirty = true;
                return;
            }
        }
        TrackHold(ev);
        if (Stack.Count > 0) Top.TouchEv(ev);
        Dirty = true;
    }

    void HandleKey(Ev ev)
    {
        var name = ev.Name;
        var top = Stack.Count > 0 ? Top : null;
        if (top is ScreensaverScreen) { WakeFromScreensaver(); return; }
        if (Popup == null && top != null && top.KeyInput(ev)) return;
        if (Focus.MOVE.ContainsKey(name)) Focus.Move(name);
        else if (Focus.PRESS.Contains(name)) Focus.Press();
        else if (Focus.BACK.Contains(name))
        {
            if (Popup != null) Popup.Dismiss();
            else if (top != null && top.Back && Stack.Count > 1) top.GoBack();
        }
        else if (Focus.SCROLL.TryGetValue(name, out var d)) Focus.ScrollBy(d);
    }

    void TrackHold(Ev ev)
    {
        if (!Profile.Calibrate || TouchInput == null) return;
        if (ev.Kind == "down") hold = (Now(), ev.RawX, ev.RawY);
        else if (ev.Kind == "move" && hold is { } h)
        {
            double span = TouchInput.RawSpan * 0.06;
            if (Math.Abs(ev.RawX - h.Rx) > span || Math.Abs(ev.RawY - h.Ry) > span) hold = null;
        }
        else if (ev.Kind == "up") hold = null;
    }

    void CheckIdle()
    {
        int mins = Cfg.Int("screensaver_minutes", 5);
        if (mins <= 0 || Stack.Count == 0) return;
        var top = Top;
        if (top is ScreensaverScreen or CalibrateScreen || top.KeepAwake) return;
        if (Now() - LastInput >= mins * 60) Push(new ScreensaverScreen(this));
    }

    public void WakeFromScreensaver()
    {
        if (Stack.Count > 0 && Top is ScreensaverScreen)
        {
            Stack.RemoveAt(Stack.Count - 1);
            LastInput = Now();
            Dirty = true;
        }
    }

    void CheckHold()
    {
        if (hold is { } h && Now() - h.T > HoldRecalSeconds)
        {
            hold = null;
            if (Top is not CalibrateScreen) Push(new CalibrateScreen(this));
        }
    }

    // --- drawing / loop ------------------------------------------------------
    public void Render()
    {
        OverflowRegions = new();
        Ui.CaptureOverflow(OverflowRegions);
        try { Canvas.SetClip(null); Top.Draw(); }
        finally { Ui.CaptureOverflow(null); Canvas.SetClip(null); }
        Popup?.Draw();
        Focus.Draw();
        Display?.Present(Canvas);
        Dirty = false;
    }

    public void Step()
    {
        int n = 0;
        var pending = new List<Ev>();
        while (Events.TryDequeue(out var e) && n++ < 200) pending.Add(e);
        for (int i = 0; i < pending.Count; i++)
        {
            // Coalesce consecutive moves.
            if (pending[i].Kind == "move" && i + 1 < pending.Count && pending[i + 1].Kind == "move") continue;
            try { Handle(pending[i]); } catch (Exception ex) { Console.Error.WriteLine($"netmon: input error: {ex}"); }
        }
        CheckHold();
        CheckIdle();
        try { animating = Top.Update(); } catch (Exception ex) { Console.Error.WriteLine($"netmon: update error: {ex}"); animating = false; }
        if (animating) Dirty = true;
        if (StatusVersion != seenStatus) { seenStatus = StatusVersion; Dirty = true; }
    }

    public int Run()
    {
        double last = 0;
        while (Running)
        {
            var fps = Top.Fps;
            double frame = fps is int f && animating ? 1.0 / f : 1.0 / 25;
            Step();
            double now = Now();
            if (Dirty && now >= last + frame - 0.0005)
            {
                try { Render(); } catch (Exception ex) { Console.Error.WriteLine($"netmon: draw error: {ex}"); Dirty = false; }
                last = Now();
            }
            if (Events.IsEmpty)
            {
                double wait = fps is not null && animating ? Math.Max(0, last + frame - Now() - 0.002) : 0.03;
                Thread.Sleep(TimeSpan.FromSeconds(Math.Min(0.05, wait)));
            }
        }
        for (int i = Stack.Count - 1; i >= 0; i--) try { Stack[i].OnExit(); } catch { }
        return ExitCode;
    }
}
