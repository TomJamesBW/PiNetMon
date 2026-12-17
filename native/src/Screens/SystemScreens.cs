using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Platform;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class KeyboardScreen : Screen
{
    static readonly Dictionary<string, string[]> Layers = new()
    {
        ["abc"] = new[] { "1234567890", "qwertyuiop", "asdfghjkl.", "zxcvbnm-:/" },
        ["ABC"] = new[] { "1234567890", "QWERTYUIOP", "ASDFGHJKL.", "ZXCVBNM-:/" },
        ["sym"] = new[] { "!@#$%^&*()", "_=+[]{};'\"", "\\|,<>?~`£€", "1234567890" },
    };
    public override bool Back => false;
    string value;
    readonly Action<string> onDone;
    readonly bool allowEmpty, secret;
    string layer = "abc";
    R field;
    readonly List<(Button B, int Row, int Col)> keys = new();
    readonly Dictionary<string, Button> mod = new();
    bool physical;

    public KeyboardScreen(App app, string title, string value, Action<string> onDone, bool allowEmpty = false, bool secret = false) : base(app)
    {
        Title = title; this.value = value ?? ""; this.onDone = onDone; this.allowEmpty = allowEmpty; this.secret = secret;
    }

    protected override void Build()
    {
        physical = App.Profile.Keyboard;
        if (physical) { BuildPhysical(); return; }
        int m = 3;
        int y = Hdr + m;
        field = new R(m, y, W - 2 * m, 40);
        y += 40 + m;
        int kh = (H - y - m) / 5 - m;
        var rows = Layers["abc"];
        for (int r = 0; r < rows.Length; r++)
        {
            var row = rows[r];
            double kw = (W - m * (row.Length + 1)) / (double)row.Length;
            for (int i = 0; i < row.Length; i++)
            {
                var b = new Button(new R((int)(m + i * (kw + m)), y, (int)kw, kh), "", null, "key", fontSize: 18);
                b.OnTap = () => Key(b.Label);
                keys.Add((Add(b), r, i));
            }
            y += kh + m;
        }
        var bottom = new (string Label, Action Fn, double Wt, string St)[]
        {
            ("Cancel", Cancel, 1.25, "danger"), ("⇧", Shift, 0.8, "key"), ("#+=", Sym, 0.95, "key"),
            ("space", () => Key(" "), 1.5, "key"), ("Clr", Clear, 0.85, "key"), ("⌫", Bksp, 0.9, "key"), ("OK", Ok, 1.35, "primary"),
        };
        double total = bottom.Sum(b => b.Wt);
        int avail = W - m * (bottom.Length + 1);
        int x = m;
        foreach (var (label, fn, wt, st) in bottom)
        {
            int w = (int)(avail * wt / total);
            mod[label] = Add(new Button(new R(x, y, w, kh), label, fn, st, fontSize: 15));
            x += w + m;
        }
        ApplyLayer();
    }

    void BuildPhysical()
    {
        int m = 8;
        int y = Hdr + m;
        field = new R(m, y, W - 2 * m, 48);
        int bh = 40, bw = (W - 4 * m) / 3;
        y = H - m - bh;
        mod["Cancel"] = Add(new Button(new R(m, y, bw, bh), "Cancel", Cancel, "danger", fontSize: 15));
        mod["Clr"] = Add(new Button(new R(2 * m + bw, y, bw, bh), "Clear", Clear, "key", fontSize: 15));
        mod["OK"] = Add(new Button(new R(W - m - bw, y, bw, bh), "OK", Ok, "primary", fontSize: 15));
        FocusKey = ("w", mod["OK"]);
    }

    public override bool KeyInput(Ev ev)
    {
        if (!physical) return false;
        switch (ev.Name)
        {
            case "enter": case "pause": Ok(); return true;
            case "esc": case "sysrq": Cancel(); return true;
            case "backspace": Bksp(); return true;
            case "delete": Clear(); return true;
        }
        if (ev.Char != "") { Key(ev.Char); return true; }
        return false;
    }

    void ApplyLayer()
    {
        if (keys.Count == 0) return;
        var rows = Layers[layer];
        foreach (var (b, r, i) in keys) b.Label = rows[r][i].ToString();
        mod["⇧"].Style = layer == "ABC" ? "active" : "key";
        mod["#+="].Label = layer == "sym" ? "abc" : "#+=";
        mod["#+="].Style = layer == "sym" ? "active" : "key";
    }

    void Shift() { layer = layer == "ABC" ? "abc" : "ABC"; ApplyLayer(); }
    void Sym() { layer = layer == "sym" ? "abc" : "sym"; ApplyLayer(); }
    void Key(string c) { if (value.Length < 80) value += c; }
    void Bksp() { if (value.Length > 0) value = value[..^1]; }
    void Clear() => value = "";
    void Cancel() { if (secret) value = ""; App.Pop(); }

    void Ok()
    {
        var v = allowEmpty || secret ? value : value.Trim();
        if (secret) value = "";
        App.Pop();
        if (v != "" || allowEmpty) onDone(v);
    }

    public override void DrawBody()
    {
        var c = Ui.C;
        var r = field;
        c.Rect(T.LOG_BG, r, 0, 8);
        c.Rect(T.CAT, r, 2, 8);
        var f = T.Font(20, mono: true);
        var txt = secret ? new string('•', value.Length) : value.Trim() != value ? value.Replace(" ", "␣") : value;
        while (txt.Length > 0 && f.Size(txt + "_").W > r.W - 16) txt = txt[1..];
        c.Blit(f, txt + "_", T.FG, r.X + 8, r.CenterY, Anchor.MidLeft);
        if (physical)
        {
            int y = r.Bottom + 14;
            foreach (var (line, colour) in new[] { ("Type on the keyboard.", T.FG), ("Start or Enter saves · Select or Esc cancels", T.DIM), ("Backspace deletes · Del clears", T.DIM) })
            {
                Ui.Text(line, r.X + 4, y, 13, colour, maxW: r.W - 8);
                y += 22;
            }
            if (secret) Ui.Text("Hidden as you type; never saved in profiles or reports.", r.X + 4, y + 6, 12, T.FAINT, maxW: r.W - 8);
        }
    }
}

/// <summary>Tap 5 crosshairs; solves an affine raw→screen transform (handles swap/flip/rotation).</summary>
public sealed class CalibrateScreen : Screen
{
    public override bool Back => false;
    (int X, int Y)[] targets = Array.Empty<(int, int)>();
    int idx;
    readonly List<(int, int)> samples = new();
    readonly List<(double, double)> points = new();
    string state = "collect", msg = "";
    double doneAt;

    public CalibrateScreen(App app) : base(app) { Title = "Touch calibration"; }

    protected override void Build()
    {
        int p = 28;
        // Targets are in panel pixels: calibration maps raw readings to the panel.
        targets = new[] { (p, p), (W - p, p), (W - p, H - p), (p, H - p), (W / 2, H / 2) };
    }

    public override void TouchEv(Ev ev)
    {
        if (state == "collect")
        {
            if (ev.Kind is "down" or "move") samples.Add((ev.RawX, ev.RawY));
            else if (ev.Kind == "up" && samples.Count > 0)
            {
                var s = samples.Count > 6 ? samples.Skip(2).Take(samples.Count - 4).ToList() : samples.ToList();
                double Med(IEnumerable<int> v) { var a = v.OrderBy(x => x).ToList(); return a.Count % 2 == 1 ? a[a.Count / 2] : (a[a.Count / 2 - 1] + a[a.Count / 2]) / 2.0; }
                points.Add((Med(s.Select(a => a.Item1)), Med(s.Select(a => a.Item2))));
                samples.Clear();
                idx++;
                if (idx == targets.Length) Solve();
            }
            return;
        }
        if (ev.Kind == "up" && App.Now() - doneAt > 0.6) App.Pop();
    }

    /// <summary>Least squares for [x y 1]·c = target (3x3 normal equations).</summary>
    static double[] Lstsq(List<(double X, double Y)> pts, double[] target)
    {
        var a = new double[3, 3]; var b = new double[3];
        for (int i = 0; i < pts.Count; i++)
        {
            double[] row = { pts[i].X, pts[i].Y, 1 };
            for (int r = 0; r < 3; r++) { b[r] += row[r] * target[i]; for (int c = 0; c < 3; c++) a[r, c] += row[r] * row[c]; }
        }
        // Gaussian elimination with partial pivoting.
        for (int col = 0; col < 3; col++)
        {
            int piv = col;
            for (int r = col + 1; r < 3; r++) if (Math.Abs(a[r, col]) > Math.Abs(a[piv, col])) piv = r;
            for (int c = 0; c < 3; c++) (a[col, c], a[piv, c]) = (a[piv, c], a[col, c]);
            (b[col], b[piv]) = (b[piv], b[col]);
            for (int r = 0; r < 3; r++)
            {
                if (r == col || a[col, col] == 0) continue;
                double f = a[r, col] / a[col, col];
                for (int c = 0; c < 3; c++) a[r, c] -= f * a[col, c];
                b[r] -= f * b[col];
            }
        }
        return new[] { b[0] / a[0, 0], b[1] / a[1, 1], b[2] / a[2, 2] };
    }

    void Solve()
    {
        double sc = App.Canvas.Scale;
        var X = targets.Select(t => t.X * sc).ToArray();
        var Y = targets.Select(t => t.Y * sc).ToArray();
        var cx = Lstsq(points, X); var cy = Lstsq(points, Y);
        double err = 0;
        for (int i = 0; i < points.Count; i++)
        {
            var (px, py) = points[i];
            err = Math.Max(err, Math.Sqrt(Math.Pow(cx[0] * px + cx[1] * py + cx[2] - X[i], 2) + Math.Pow(cy[0] * px + cy[1] * py + cy[2] - Y[i], 2)));
        }
        if (!double.IsFinite(err) || err > 30)
        {
            msg = $"Inconsistent taps (error {err:0}px) - try again";
            idx = 0; points.Clear();
            return;
        }
        var coeffs = cx.Concat(cy).ToArray();
        Cfg.Set("calibration", new System.Text.Json.Nodes.JsonArray(coeffs.Select(v => (System.Text.Json.Nodes.JsonNode?)v).ToArray()));
        App.TouchInput?.SetCalibration(coeffs);
        state = "done";
        doneAt = App.Now();
        msg = $"Saved (max error {err:0.0}px)";
    }

    public override bool Update() => true;

    public override void Draw()
    {
        var c = Ui.C;
        c.Fill(T.BG);
        if (state == "collect")
        {
            var (tx, ty) = targets[idx];
            c.Circle(T.ACCENT, tx, ty, 14, 2);
            c.Line(T.WHITE, tx - 20, ty, tx + 20, ty, 1);
            c.Line(T.WHITE, tx, ty - 20, tx, ty + 20, 1);
            int cy = H / 2 + (idx == 4 ? 40 : 0);
            Ui.Text("Touch calibration", W / 2, cy - 44, 18, T.FG, true, anchor: Anchor.Center);
            Ui.Text($"Tap the crosshair precisely ({idx + 1}/5)", W / 2, cy - 20, 14, T.DIM, anchor: Anchor.Center);
            Ui.Text("A stylus works best", W / 2, cy, 12, T.DIM, anchor: Anchor.Center);
            if (msg != "") Ui.Text(msg, W / 2, cy + 22, 13, T.WARN, anchor: Anchor.Center);
        }
        else
        {
            Ui.Text("Calibration complete", W / 2, H / 2 - 30, 20, T.GOOD, true, anchor: Anchor.Center);
            Ui.Text(msg, W / 2, H / 2, 13, T.DIM, anchor: Anchor.Center);
            Ui.Text("Tap anywhere to continue", W / 2, H / 2 + 24, 14, T.FG, anchor: Anchor.Center);
            Ui.Text(App.Profile.Calibrate ? "Hold the screen 6s at any time to recalibrate" : "Touch now uses this calibration", W / 2, H - 20, 11, T.DIM, anchor: Anchor.Center);
        }
    }
}

/// <summary>Bouncing ball. Any touch wakes; that touch is not passed to the screen underneath.</summary>
public sealed class ScreensaverScreen : Screen
{
    static readonly Rgb[] Colours = { Rgb.Of(0, 168, 232), Rgb.Of(72, 204, 122), Rgb.Of(242, 182, 52), Rgb.Of(236, 84, 84), Rgb.Of(170, 120, 255), Rgb.Of(255, 140, 200), Rgb.Of(90, 220, 220) };
    public override bool Back => false;
    public override int? Fps => 30;
    const int Trail = 6;
    double r, floor, x, y, vx, vy, last, seg = 10;
    int ci;
    readonly List<(double, double)> trail = new();
    bool waking;

    public ScreensaverScreen(App app) : base(app) { }

    protected override void Build()
    {
        var rnd = new Random();
        r = Portrait ? 13 : 14;
        floor = H - 20;
        x = r + rnd.NextDouble() * (W - 2 * r);
        y = r + rnd.NextDouble() * (floor - 2 * r);
        double ang = 0.35 + rnd.NextDouble() * 0.85 + new[] { 0, Math.PI / 2, Math.PI, 1.5 * Math.PI }[rnd.Next(4)];
        vx = 150 * Math.Cos(ang); vy = 150 * Math.Sin(ang);
        last = App.Now();
    }

    public override void TouchEv(Ev ev)
    {
        if (ev.Kind == "down") waking = true;
        else if (ev.Kind == "up" && waking) App.WakeFromScreensaver();
    }

    public override bool Update()
    {
        double now = App.Now(), dt = Math.Min(0.1, now - last);
        last = now;
        x += vx * dt; y += vy * dt;
        bool b = false;
        if (x < r) { x = r; vx = Math.Abs(vx); b = true; } else if (x > W - r) { x = W - r; vx = -Math.Abs(vx); b = true; }
        if (y < r) { y = r; vy = Math.Abs(vy); b = true; } else if (y > floor - r) { y = floor - r; vy = -Math.Abs(vy); b = true; }
        if (b) ci = (ci + 1) % Colours.Length;
        if (trail.Count == 0 || Math.Sqrt(Math.Pow(x - trail[^1].Item1, 2) + Math.Pow(y - trail[^1].Item2, 2)) >= seg)
        {
            trail.Add((x, y));
            if (trail.Count > Trail) trail.RemoveAt(0);
        }
        return true;
    }

    public override void Draw()
    {
        var c = Ui.C;
        c.Fill(T.BLACK);
        var col = Colours[ci];
        int n = trail.Count + 1;
        for (int i = 0; i < trail.Count; i++)
        {
            double k = (i + 1.0) / n;
            c.Circle(new Rgb(col.R * k * .35, col.G * k * .35, col.B * k * .35), trail[i].Item1, trail[i].Item2, Math.Max(2, r * k * 0.8));
        }
        c.Circle(col, x, y, r);
        c.Circle(col.Lighten(90), x - r * 0.35, y - r * 0.35, Math.Max(2, r / 4));
        var st = App.Status;
        var ip = st.Ip.Split('/')[0];
        if (ip == "") ip = "no IP";
        var wake = App.Profile.Keyboard ? "press a key to wake" : "touch to wake";
        c.Blit(T.Font(11), $"{DateTime.Now:HH:mm}  ·  {st.Iface} {ip}  ·  {wake}", Rgb.Of(70, 76, 90), W / 2, H - 4, Anchor.MidBottom);
    }
}

/// <summary>Reboot, shut down, or (action "shell") leave PiNetMon for the text console.</summary>
public sealed class PowerScreen : Screen
{
    public const string ShellUnit = "netmon-shell.service";
    public override bool Back => false;
    readonly string action;
    volatile string? error;
    Button? bBack;

    public PowerScreen(App app, string action) : base(app) { this.action = action; }

    protected override void Build()
    {
        bBack = Add(new Button(new R(20, H - 75, W - 40, 38), "Return to Settings", ReturnToSettings, "chip", fontSize: 15)) ;
        bBack.Visible = false;
    }

    public override void OnEnter()
    {
        App.PowerAction = action;
        App.Render();   // paint before asking systemd to stop the application
        new N.ThreadJob(_ =>
        {
            // The shell unit conflicts with netmon.service: systemd stops this app, shows the tty1 login
            // on the panel, and starts PiNetMon again when the user types exit.
            var (rc, o) = action == "shell"
                ? N.Sh(new[] { "systemctl", "--no-block", "start", ShellUnit }, 8)
                : N.Sh(new[] { "systemctl", "--no-block", action == "reboot" ? "reboot" : "poweroff" }, 8);
            if (rc != 0 && action == "shell" && o.Contains("not found")) o = $"{ShellUnit} is not installed - run update or install.sh again.";
            if (rc != 0) error = o.Trim() != "" ? o.Trim() : $"systemctl exited {rc}";
        });
    }

    public override bool Update()
    {
        if (error != null && !bBack!.Visible) { App.PowerAction = null; bBack.Visible = true; return true; }
        return false;
    }

    void ReturnToSettings() { App.PowerAction = null; App.Pop(); }

    public override void Draw()
    {
        if (action == "shell") DrawShellNotice();
        else Splash.Render(Ui.C, action == "reboot" ? "restart" : "stopping");
        if (error != null)
        {
            Ui.C.Rect(T.BG, new R(12, H - 126, W - 24, 110));
            Ui.Text(action == "shell" ? "Console request failed" : "Power request failed", W / 2, H - 113, 14, T.BAD, true, anchor: Anchor.Center);
            Ui.Text(error, 20, H - 96, 11, T.DIM, maxW: W - 40);
            bBack!.Draw();
        }
    }

    /// <summary>Shown while systemd swaps PiNetMon for the login prompt.</summary>
    void DrawShellNotice()
    {
        Ui.C.Rect(T.BG, new R(0, 0, W, H));
        int cy = H / 2 - 40;
        Ui.Text("Opening the console", W / 2, cy, 20, T.FG, true, anchor: Anchor.Center);
        Ui.Text("Log in at the prompt.", W / 2, cy + 34, 14, T.DIM, anchor: Anchor.Center);
        Ui.Text("Type  exit  to come back to PiNetMon.", W / 2, cy + 56, 14, T.DIM, anchor: Anchor.Center, maxW: W - 24);
        Ui.Text("No login within 2 minutes returns automatically.", W / 2, cy + 86, 11, T.FAINT, anchor: Anchor.Center, maxW: W - 24);
    }
}

/// <summary>Rotate screen: tap the arrow that points up as the unit is held, confirm, restart.</summary>
public sealed class RotateScreen : Screen
{
    static readonly Dictionary<string, int> Edges = new() { ["up"] = 0, ["left"] = 90, ["down"] = 180, ["right"] = 270 };

    sealed class ArrowButton : Widget
    {
        public readonly string Edge; readonly Action<string> onTap;
        public bool Pressed, Selected;
        public ArrowButton(R r, string edge, Action<string> tap) : base(r) { Edge = edge; onTap = tap; }
        public override void Draw()
        {
            var c = Ui.C;
            var r = Rect;
            Rgb bg, fg;
            if (Selected) { bg = T.CAT; fg = T.INK_ON_ACCENT; } else if (Pressed) { bg = T.PANEL2; fg = T.FG; } else { bg = T.PANEL; fg = T.FG; }
            c.Card(r, 10, bg, Selected ? T.CAT : T.EDGE);
            double k = Math.Min(r.W, r.H) * 0.32;
            (double, double)[] pts = { (0, -1.0), (0.85, -0.05), (0.32, -0.05), (0.32, 0.95), (-0.32, 0.95), (-0.32, -0.05), (-0.85, -0.05) };
            Func<double, double, (double, double)> turn = Edge switch
            {
                "down" => (x, y) => (-x, -y), "left" => (x, y) => (y, -x), "right" => (x, y) => (-y, x), _ => (x, y) => (x, y),
            };
            c.Polygon(fg, pts.Select(p => { var (x, y) = turn(p.Item1, p.Item2); return (r.CenterX + k * x, r.CenterY + k * y); }).ToList());
        }
        public override bool Touch(TK kind, int x, int y)
        {
            if (kind == TK.Down) { if (Rect.Collide(x, y)) { Pressed = true; return true; } return false; }
            if (!Pressed) return false;
            if (kind == TK.Up) { Pressed = false; if (Rect.Inflate(16, 16).Collide(x, y)) onTap(Edge); }
            return true;
        }
    }

    readonly Dictionary<string, ArrowButton> arrows = new();
    R panel;
    Button bCancel = null!, bOk = null!;
    int current, target;
    string? choice;

    public RotateScreen(App app) : base(app) { Title = "Rotate screen"; }

    public static int CurrentRotation(App app)
    {
        if (app.Display != null) return app.Display.Rotation;
        return int.TryParse(app.Cfg.Str("rotation"), out var r) ? ((r % 360) + 360) % 360 : 0;
    }

    public static double[]? RotateCalibration(double[]? cal, (int W, int H) size, int turn)
    {
        if (cal == null) return null;
        var (a, b, c, d, e, f) = (cal[0], cal[1], cal[2], cal[3], cal[4], cal[5]);
        var (W, H) = size;
        turn = ((turn % 360) + 360) % 360;
        return turn switch
        {
            0 => cal.ToArray(),
            90 => new[] { -d, -e, H - f, a, b, c },
            180 => new[] { -a, -b, W - c, -d, -e, H - f },
            270 => new[] { d, e, f, -a, -b, W - c },
            _ => throw new ArgumentException("turn must be a multiple of 90"),
        };
    }

    protected override void Build()
    {
        int m = 6, a = 64, top = Hdr + m;
        int midY = top + (H - top) / 2;
        arrows["up"] = Add(new ArrowButton(new R(W / 2 - a / 2, top, a, a), "up", Pick));
        arrows["down"] = Add(new ArrowButton(new R(W / 2 - a / 2, H - m - a, a, a), "down", Pick));
        arrows["left"] = Add(new ArrowButton(new R(m, midY - a / 2, a, a), "left", Pick));
        arrows["right"] = Add(new ArrowButton(new R(W - m - a, midY - a / 2, a, a), "right", Pick));
        int il = m + a + m, ir = W - m - a - m;
        panel = new R(il, top + a + m, ir - il, H - m - a - m - (top + a + m));
        int bw = (panel.W - 3 * m) / 2, by = panel.Bottom - 40 - m;
        bCancel = Add(new Button(new R(panel.X + m, by, bw, 40), "Cancel", Cancel, "normal", fontSize: 15));
        bOk = Add(new Button(new R(panel.X + 2 * m + bw, by, bw, 40), "Rotate", Confirm, "primary", fontSize: 15));
        current = CurrentRotation(App);
        Refresh();
    }

    void Pick(string edge) { choice = edge; Refresh(); }
    void Cancel() { if (choice == null) App.Pop(); else { choice = null; Refresh(); } }

    void Refresh()
    {
        foreach (var (e, b) in arrows) b.Selected = e == choice;
        bOk.Visible = choice is not (null or "up");
        bCancel.Visible = choice != null;
        target = choice != null ? (current + Edges[choice]) % 360 : current;
    }

    void Confirm()
    {
        if (choice is null or "up") return;
        int turn = ((target - current) % 360 + 360) % 360;
        var cal = Cfg.Get("calibration") is System.Text.Json.Nodes.JsonArray ja ? ja.Select(v => (double)v!).ToArray() : null;
        double sc = App.Canvas.Scale;
        var nc = RotateCalibration(cal, ((int)(W * sc), (int)(H * sc)), turn);
        Cfg.Set("calibration", nc == null ? null : new System.Text.Json.Nodes.JsonArray(nc.Select(v => (System.Text.Json.Nodes.JsonNode?)v).ToArray()), save: false);
        Cfg.Set("rotation", target);
        App.Quit(3);   // the service restarts the app in the new orientation
    }

    public override void DrawBody()
    {
        var r = panel;
        Ui.C.Card(r, 10, T.PANEL);
        int cx = r.CenterX, y = r.Y + 10, w = r.W - 16;
        if (choice == null)
        {
            string[] lines = { "Hold the unit the way", "you want to use it,", "then tap the arrow", "pointing up." };
            for (int i = 0; i < lines.Length; i++) Ui.Text(lines[i], cx, y + 20 * i, 15, T.FG, true, anchor: Anchor.MidTop, maxW: w);
            Ui.Text($"Now: {current}°", cx, r.Bottom - 26, 13, T.DIM, anchor: Anchor.MidTop, maxW: w);
        }
        else if (choice == "up")
        {
            Ui.Text("That's already the top.", cx, y + 10, 15, T.FG, true, anchor: Anchor.MidTop, maxW: w);
            Ui.Text("Nothing to change.", cx, y + 32, 13, T.DIM, anchor: Anchor.MidTop, maxW: w);
        }
        else
        {
            bool portraitNow = H > W, quarter = ((target - current) % 180 + 180) % 180 == 90;
            var label = portraitNow == quarter ? "Landscape" : "Portrait";
            Ui.Text("Make this the top?", cx, y, 16, T.FG, true, anchor: Anchor.MidTop, maxW: w);
            Ui.Text($"{label} · {target}°", cx, y + 23, 14, T.ACCENT, true, anchor: Anchor.MidTop, maxW: w);
            Ui.Text("The app will restart", cx, y + 45, 13, T.DIM, anchor: Anchor.MidTop, maxW: w);
        }
    }
}

/// <summary>Branded boot / restart / shutdown frames (splash.py).</summary>
public static class Splash
{
    public static void Render(Canvas c, string state = "boot", string deviceName = "")
    {
        int w = c.Width, h = c.Height;
        bool portrait = h > w;
        c.SetClip(null);
        c.Fill(T.BG);
        int cx = w / 2, cy = (int)(h * (portrait ? 0.36 : 0.29));
        var gold = Rgb.Of(214, 178, 96);
        Rgb[] pairs = { T.ORANGE, T.GREEN, T.BLUE, T.BROWN };
        int gap = 6, seg = (w - 48 - 3 * gap) / 4;
        for (int i = 0; i < 4; i++) c.Wire(new R(24 + i * (seg + gap), h - 18, seg, 7), pairs[i], 2);
        if (state == "boot")
        {
            double k = portrait ? 2.4 : 2.1;
            (double, double) P(double a, double b) => (cx + a * k, cy + b * k);
            var outline = new List<(double, double)> { P(-24, -16), P(24, -16), P(24, 12), P(10, 12), P(10, 20), P(-10, 20), P(-10, 12), P(-24, 12) };
            c.Polygon(T.PANEL, outline);
            c.Lines(T.FG, true, outline, Math.Max(2, Math.Round(2.2 * k / 2)));
            for (int i = 0; i < 8; i++)
            {
                double x = -15.75 + i * 4.5;
                var (x1, y1) = P(x, -16); var (x2, y2) = P(x, -6);
                c.Line(gold, x1, y1, x2, y2, Math.Max(2, Math.Round(k)));
            }
        }
        else if (state == "restart")
        {
            double r = 36, a = 0.75;
            c.Arc(T.BLUE, cx, cy, r, -(a + 5.2), -(a + 0.25), 8);
            double px = cx + r * Math.Cos(a), py = cy - r * Math.Sin(a);
            double dx = Math.Sin(a), dy = Math.Cos(a), nx = Math.Cos(a), ny = -Math.Sin(a), kk = 13, bb = 4;
            c.Polygon(T.BLUE, new List<(double, double)> { (px + dx * kk, py + dy * kk), (px - dx * bb + nx * kk, py - dy * bb + ny * kk), (px - dx * bb - nx * kk, py - dy * bb - ny * kk) });
        }
        else if (state == "safe")
        {
            c.Circle(T.GOOD, cx, cy, 42);
            c.Lines(T.BG, false, new List<(double, double)> { (cx - 20, cy + 1), (cx - 5, cy + 16), (cx + 22, cy - 15) }, 8);
        }
        else
        {
            c.Arc(T.WARN, cx, cy + 4, 34, -(Math.PI + 0.85), 0.85, 8);
            c.Line(T.WARN, cx, cy - 40, cx, cy - 2, 8);
            c.Circle(T.WARN, cx, cy - 40, 4); c.Circle(T.WARN, cx, cy - 2, 4);
        }
        int titleY = (int)(h * (portrait ? 0.62 : 0.60));
        bool switchOff = Device.Current.PowerOffHint != null;
        var heading = state switch { "boot" => "PiNetMon", "restart" => "Restarting", "stopping" => "Shutting down", _ => switchOff ? "Safe to switch off" : "Safe to unplug" };
        var f = T.FontPx(42, "bold");
        if (f.Size(heading).W > w - 40) f = T.FontPx(34, "bold");
        c.Blit(f, heading, T.FG, cx, titleY - 6, Anchor.Center);
        var subtitle = state switch { "boot" => "Network field toolkit", "restart" => "Back in a moment", "stopping" => "Keep the power connected", _ => "PiNetMon has shut down" };
        var name = string.Join(' ', (deviceName ?? "").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        if (name.Length > 80) name = name[..80];
        if (state == "boot" && name != "") subtitle = name;
        var sf = T.FontPx(17);
        var tone = state == "safe" ? T.GOOD : state == "stopping" ? T.WARN : name != "" && state == "boot" ? T.FG : T.DIM;
        c.Blit(sf, c.Ellipsize(sf, subtitle, w - 44), tone, cx, titleY + 33, Anchor.Center);
        string stopping = switchOff ? "Wait for “Safe to switch off” before using the power button." : "Wait for “Safe to unplug” before removing power.";
        string safe = switchOff ? Device.Current.PowerOffHint! : "You can remove power now.";
        var message = state switch { "boot" => "Starting up…", "restart" => "Keep the power connected.", "stopping" => stopping, _ => safe };
        Ui.Text(message, cx, h - 52, 12, state != "boot" ? T.FG : T.DIM, anchor: Anchor.Center, maxW: w - 30);
        Ui.Text($"v{App.Version}", w - 24, h - 30, 10, T.FAINT, anchor: Anchor.MidRight);
    }
}
