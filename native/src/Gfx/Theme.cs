namespace PiNetMon.Gfx;

public readonly record struct Rgb(double R, double G, double B, double A = 1)
{
    public static Rgb Of(int r, int g, int b, double a = 1) => new(r / 255.0, g / 255.0, b / 255.0, a);
    public static Rgb Hex(uint hex, double a = 1) =>
        new(((hex >> 16) & 255) / 255.0, ((hex >> 8) & 255) / 255.0, (hex & 255) / 255.0, a);
    public Rgb WithAlpha(double a) => this with { A = a };
    public Rgb Mix(Rgb other, double t) =>
        new(R + (other.R - R) * t, G + (other.G - G) * t, B + (other.B - B) * t, 1);
    public Rgb Lighten(int n = 40) => new(Math.Min(1, R + n / 255.0), Math.Min(1, G + n / 255.0), Math.Min(1, B + n / 255.0), A);
    public int R8 => (int)Math.Round(R * 255);
    public int G8 => (int)Math.Round(G * 255);
    public int B8 => (int)Math.Round(B * 255);
    public string Css => $"#{R8:x2}{G8:x2}{B8:x2}";
}

/// <summary>Integer rectangle with pygame.Rect semantics, so layouts port line for line.</summary>
public struct R : IEquatable<R>
{
    public int X, Y, W, H;
    public R(int x, int y, int w, int h) { X = x; Y = y; W = w; H = h; }
    public R(double x, double y, double w, double h) { X = (int)x; Y = (int)y; W = (int)w; H = (int)h; }
    public int Right => X + W;
    public int Bottom => Y + H;
    public int Left => X;
    public int Top => Y;
    public int CenterX => X + W / 2;
    public int CenterY => Y + H / 2;
    public (int, int) Center => (CenterX, CenterY);
    public bool Collide(double x, double y) => x >= X && x < X + W && y >= Y && y < Y + H;
    public bool Collide(R o) => X < o.Right && o.X < Right && Y < o.Bottom && o.Y < Bottom;
    /// <summary>pygame inflate: grows by dx/dy in total, keeping the centre.</summary>
    public R Inflate(int dx, int dy) => new(X - dx / 2, Y - dy / 2, W + dx, H + dy);
    public R Move(int dx, int dy) => new(X + dx, Y + dy, W, H);
    public R Clip(R o)
    {
        int x = Math.Max(X, o.X), y = Math.Max(Y, o.Y);
        int r = Math.Min(Right, o.Right), b = Math.Min(Bottom, o.Bottom);
        return r <= x || b <= y ? new R(x, y, 0, 0) : new R(x, y, r - x, b - y);
    }
    public R Union(R o)
    {
        int x = Math.Min(X, o.X), y = Math.Min(Y, o.Y);
        return new R(x, y, Math.Max(Right, o.Right) - x, Math.Max(Bottom, o.Bottom) - y);
    }
    public bool Equals(R o) => X == o.X && Y == o.Y && W == o.W && H == o.H;
    public override bool Equals(object? o) => o is R r && Equals(r);
    public override int GetHashCode() => HashCode.Combine(X, Y, W, H);
    public static bool operator ==(R a, R b) => a.Equals(b);
    public static bool operator !=(R a, R b) => !a.Equals(b);
    public override string ToString() => $"R({X},{Y},{W},{H})";
}

/// <summary>Palette, category accents and fonts (port of theme.py).</summary>
public static class T
{
    public static readonly Rgb BG = Rgb.Hex(0x15181C);
    public static readonly Rgb HEADER = BG;
    public static readonly Rgb PANEL = Rgb.Hex(0x23272D);
    public static readonly Rgb PANEL2 = Rgb.Hex(0x30353D);
    public static readonly Rgb LOG_BG = Rgb.Hex(0x0F1114);
    public static readonly Rgb BORDER = Rgb.Of(64, 70, 80);
    public static readonly Rgb EDGE = Rgb.Hex(0x383F49);           // hairline card outline
    public static readonly Rgb BUTTON_BORDER = Rgb.Of(88, 96, 108);
    public static readonly Rgb FG = Rgb.Of(236, 238, 240);
    public static readonly Rgb DIM = Rgb.Of(162, 170, 180);
    public static readonly Rgb FAINT = Rgb.Of(112, 120, 131);
    public static readonly Rgb ACCENT = Rgb.Of(112, 172, 240);
    public static readonly Rgb ACCENT_DK = Rgb.Of(40, 62, 92);
    public static readonly Rgb GOOD = Rgb.Of(84, 204, 132);
    public static readonly Rgb WARN = Rgb.Of(242, 184, 56);
    public static readonly Rgb BAD = Rgb.Of(238, 88, 78);
    public static readonly Rgb HEAD = Rgb.Of(138, 186, 240);
    public static readonly Rgb WHITE = Rgb.Of(255, 255, 255);
    public static readonly Rgb BLACK = Rgb.Of(0, 0, 0);
    public static readonly Rgb INK_ON_ACCENT = Rgb.Of(24, 22, 20);

    public static readonly Rgb ORANGE = Rgb.Of(240, 140, 40);
    public static readonly Rgb GREEN = Rgb.Of(86, 196, 112);
    public static readonly Rgb BLUE = Rgb.Of(78, 148, 236);
    public static readonly Rgb BROWN = Rgb.Of(198, 150, 104);
    public static readonly Rgb VIOLET = Rgb.Of(164, 128, 232);

    public static readonly Dictionary<string, Rgb> CATEGORIES = new()
    {
        ["link"] = ORANGE, ["tests"] = GREEN, ["cloud"] = VIOLET, ["discover"] = BLUE, ["device"] = BROWN,
    };

    /// <summary>Accent of the screen being drawn; shared widgets pick it up.</summary>
    public static Rgb CAT = ORANGE;
    public static void SetAccent(Rgb? c) => CAT = c ?? ORANGE;

    public static Rgb Tint(Rgb colour, double amount = 0.22, Rgb? over = null)
    {
        var b = over ?? PANEL;
        return new Rgb(b.R * (1 - amount) + colour.R * amount, b.G * (1 - amount) + colour.G * amount, b.B * (1 - amount) + colour.B * amount);
    }

    public static bool Same(Rgb a, Rgb b) => a.R8 == b.R8 && a.G8 == b.G8 && a.B8 == b.B8;

    /// <summary>Map a result colour to a verdict so cards add a shape, not colour alone.</summary>
    public static string? StatusKind(Rgb c) =>
        Same(c, GOOD) ? "pass" : Same(c, BAD) ? "fail" : Same(c, WARN) ? "warn" : null;

    // ---- fonts ------------------------------------------------------------------------
    public const double SCALE = 1.18;
    public const int MIN_PX = 13;

    /// <summary>Port of theme.font(size, bold, mono): callers size text in the DejaVu scale.</summary>
    public static Font Font(double size, bool bold = false, bool mono = false)
    {
        if (mono) return new Font(size, bold ? FontFace.MonoBold : FontFace.Mono);
        double px = Math.Max(MIN_PX, Math.Round(size * SCALE));
        return new Font(px, bold ? FontFace.SemiBold : FontFace.Regular);
    }

    /// <summary>Barlow at a design pixel size; weight regular, semibold or bold.</summary>
    public static Font FontPx(double px, string weight = "regular") =>
        new(px, weight switch { "bold" => FontFace.Bold, "semibold" => FontFace.SemiBold, _ => FontFace.Regular });
}
