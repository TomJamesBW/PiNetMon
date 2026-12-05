using PiNetMon.Native;
using static PiNetMon.Native.Cairo;

namespace PiNetMon.Gfx;

public enum FontFace { Regular = 0, SemiBold = 1, Bold = 2, Sans = 3, SansBold = 4, Mono = 5, MonoBold = 6 }
public enum Weight { Regular, SemiBold, Bold }
public enum Align { Left, Center, Right }

/// <summary>A font at a pixel size. Barlow faces fall back to DejaVu for symbols Barlow lacks.</summary>
public readonly record struct Font(double Px, FontFace Face)
{
    public bool IsBarlow => Face <= FontFace.Bold;
    public bool IsMono => Face >= FontFace.Mono;
    public (int W, int H) Size(string s) => Canvas.Shared!.MeasureFont(this, s);
    public int Height => Canvas.Shared!.FontHeight(this);
    public int LineSize => Height;
    public int Ascent => Canvas.Shared!.FontAscent(this);
}

public enum Anchor { TopLeft, TopRight, MidTop, MidLeft, MidRight, Center, BottomLeft, BottomRight, MidBottom }

/// <summary>
/// Anti-aliased drawing surface (Cairo ARGB32). Coordinates are design pixels; on larger
/// panels (PocketTerm35 640x480) the whole surface is scaled, so layouts stay identical.
/// </summary>
public sealed unsafe class Canvas : IDisposable
{
    public static Canvas? Shared;
    public readonly int PixelWidth, PixelHeight;
    public readonly double Scale;
    public readonly int Width, Height;       // design units
    public readonly IntPtr Surface;
    public readonly IntPtr Cr;
    R? clip;

    static IntPtr[]? _faces;
    static IntPtr _opts;
    static List<(int, int)>? _coverage;
    readonly Dictionary<(Font, string), (int, int)> measureCache = new();

    public Canvas(int pixelWidth, int pixelHeight, double scale = 1.0)
    {
        Cairo.Init();
        PixelWidth = pixelWidth; PixelHeight = pixelHeight; Scale = scale;
        Width = (int)Math.Round(pixelWidth / scale); Height = (int)Math.Round(pixelHeight / scale);
        Surface = cairo_image_surface_create(FORMAT_ARGB32, pixelWidth, pixelHeight);
        Cr = cairo_create(Surface);
        LoadFonts();
        cairo_set_font_options(Cr, _opts);
        cairo_scale(Cr, scale, scale);
        cairo_set_line_cap(Cr, LINE_CAP_ROUND);
        cairo_set_line_join(Cr, LINE_JOIN_ROUND);
        Shared ??= this;
    }

    public byte* Pixels { get { cairo_surface_flush(Surface); return cairo_image_surface_get_data(Surface); } }
    public int Stride => cairo_image_surface_get_stride(Surface);
    public void SavePng(string path) { cairo_surface_flush(Surface); cairo_surface_write_to_png(Surface, path); }

    static void LoadFonts()
    {
        if (_faces != null) return;
        var dir = Path.Combine(AppContext.BaseDirectory, "assets", "fonts");
        string[] files =
        {
            "BarlowSemiCondensed-Medium.ttf", "BarlowSemiCondensed-SemiBold.ttf", "BarlowSemiCondensed-Bold.ttf",
            "DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf",
        };
        if (FreeType.FT_Init_FreeType(out var lib) != 0) throw new InvalidOperationException("FreeType init failed");
        _faces = new IntPtr[files.Length];
        for (int i = 0; i < files.Length; i++)
        {
            var p = Path.Combine(dir, files[i]);
            if (!File.Exists(p)) p = Path.Combine("/usr/share/fonts/truetype/dejavu", files[i]);
            if (FreeType.FT_New_Face(lib, p, 0, out var ft) != 0)
                throw new FileNotFoundException("Font missing", p);
            _faces[i] = cairo_ft_font_face_create_for_ft_face(ft, 0);
        }
        _opts = cairo_font_options_create();
        cairo_font_options_set_antialias(_opts, ANTIALIAS_GRAY);
        cairo_font_options_set_hint_style(_opts, HINT_STYLE_SLIGHT);
        cairo_font_options_set_hint_metrics(_opts, HINT_METRICS_ON);
        _coverage = new();
        try
        {
            foreach (var line in File.ReadLines(Path.Combine(dir, "coverage.txt")))
            {
                var t = line.Trim();
                if (t.Length == 0 || t.StartsWith('#')) continue;
                var ab = t.Split('-');
                _coverage.Add((Convert.ToInt32(ab[0], 16), Convert.ToInt32(ab[1], 16)));
            }
        }
        catch { _coverage.Add((0x20, 0x7E)); }
    }

    static bool InBarlow(int cp)
    {
        foreach (var (a, b) in _coverage!) if (cp >= a && cp <= b) return true;
        return false;
    }

    // ---- state ------------------------------------------------------------------------
    public void Save() => cairo_save(Cr);
    public void Restore() => cairo_restore(Cr);
    public void Color(Rgb c) => cairo_set_source_rgba(Cr, c.R, c.G, c.B, c.A);

    public R? GetClip() => clip;
    public void SetClip(R? r)
    {
        cairo_reset_clip(Cr);
        clip = r;
        if (r is R c) { cairo_rectangle(Cr, c.X, c.Y, c.W, c.H); cairo_clip(Cr); }
    }

    // ---- pygame-style primitives -------------------------------------------------------
    public void Fill(Rgb c) { cairo_new_path(Cr); Color(c); cairo_paint(Cr); }

    public void RoundPath(double x, double y, double w, double h, double rad)
    {
        rad = Math.Max(0, Math.Min(rad, Math.Min(w, h) / 2));
        cairo_new_sub_path(Cr);
        if (rad <= 0) { cairo_rectangle(Cr, x, y, w, h); return; }
        cairo_arc(Cr, x + w - rad, y + rad, rad, -Math.PI / 2, 0);
        cairo_arc(Cr, x + w - rad, y + h - rad, rad, 0, Math.PI / 2);
        cairo_arc(Cr, x + rad, y + h - rad, rad, Math.PI / 2, Math.PI);
        cairo_arc(Cr, x + rad, y + rad, rad, Math.PI, 1.5 * Math.PI);
        cairo_close_path(Cr);
    }

    /// <summary>pygame.draw.rect: width 0 fills; otherwise an outline drawn inside the rect.</summary>
    public void Rect(Rgb c, R r, int width = 0, double radius = 0)
    {
        if (r.W <= 0 || r.H <= 0) return;
        cairo_new_path(Cr);
        if (width <= 0) { RoundPath(r.X, r.Y, r.W, r.H, radius); Color(c); cairo_fill(Cr); return; }
        double h = width / 2.0;
        RoundPath(r.X + h, r.Y + h, r.W - width, r.H - width, Math.Max(0, radius - h));
        Color(c); cairo_set_line_width(Cr, width); cairo_stroke(Cr);
    }

    public void Rect(Rgb c, int x, int y, int w, int h, int width = 0, double radius = 0) => Rect(c, new R(x, y, w, h), width, radius);

    /// <summary>Card: flat fill plus a hairline edge (the C# build's surface style).</summary>
    public void Card(R r, double radius, Rgb fill, Rgb? edge = null)
    {
        Rect(fill, r, 0, radius);
        Rect(edge ?? T.EDGE, r, 1, radius);
    }

    public void Circle(Rgb c, double cx, double cy, double r, int width = 0)
    {
        cairo_new_path(Cr);
        cairo_new_sub_path(Cr); cairo_arc(Cr, cx, cy, Math.Max(0, width > 0 ? r - width / 2.0 : r), 0, 2 * Math.PI);
        Color(c);
        if (width > 0) { cairo_set_line_width(Cr, width); cairo_stroke(Cr); } else cairo_fill(Cr);
    }

    public void Line(Rgb c, double x1, double y1, double x2, double y2, double width = 1)
    {
        cairo_new_path(Cr);
        cairo_set_line_cap(Cr, 0);
        // Crisp axis-aligned odd-width lines sit on pixel centres.
        if (width % 2 == 1)
        {
            if (x1 == x2) { x1 += 0.5; x2 += 0.5; }
            if (y1 == y2) { y1 += 0.5; y2 += 0.5; }
        }
        cairo_move_to(Cr, x1, y1); cairo_line_to(Cr, x2, y2);
        Color(c); cairo_set_line_width(Cr, width); cairo_stroke(Cr);
        cairo_set_line_cap(Cr, LINE_CAP_ROUND);
    }

    public void Lines(Rgb c, bool closed, IReadOnlyList<(double X, double Y)> pts, double width = 1)
    {
        if (pts.Count < 2) return;
        cairo_new_path(Cr);
        cairo_move_to(Cr, pts[0].X, pts[0].Y);
        for (int i = 1; i < pts.Count; i++) cairo_line_to(Cr, pts[i].X, pts[i].Y);
        if (closed) cairo_close_path(Cr);
        Color(c); cairo_set_line_width(Cr, width); cairo_stroke(Cr);
    }

    public void Polygon(Rgb c, IReadOnlyList<(double X, double Y)> pts, int width = 0)
    {
        if (pts.Count < 3) return;
        cairo_new_path(Cr);
        cairo_move_to(Cr, pts[0].X, pts[0].Y);
        for (int i = 1; i < pts.Count; i++) cairo_line_to(Cr, pts[i].X, pts[i].Y);
        cairo_close_path(Cr);
        Color(c);
        if (width > 0) { cairo_set_line_width(Cr, width); cairo_stroke(Cr); } else cairo_fill(Cr);
    }

    public void Arc(Rgb c, double cx, double cy, double r, double a1, double a2, double width)
    {
        cairo_new_path(Cr);
        cairo_arc(Cr, cx, cy, r, a1, a2);
        Color(c); cairo_set_line_width(Cr, width); cairo_stroke(Cr);
    }

    public void Area(IReadOnlyList<(double X, double Y)> pts, double baseY, Rgb c)
    {
        if (pts.Count < 2) return;
        cairo_new_path(Cr);
        cairo_move_to(Cr, pts[0].X, baseY);
        foreach (var p in pts) cairo_line_to(Cr, p.X, p.Y);
        cairo_line_to(Cr, pts[^1].X, baseY);
        cairo_close_path(Cr);
        Color(c); cairo_fill(Cr);
    }

    /// <summary>T568B-style category marker: solid colour with white diagonal stripes.</summary>
    public void Wire(R r, Rgb colour, double radius = -1)
    {
        var old = clip;
        Save();
        RoundPath(r.X, r.Y, r.W, r.H, radius < 0 ? r.H / 2.0 : radius);
        cairo_clip(Cr);
        Rect(colour, r);
        double h = r.H, step = Math.Max(8, h * 2.2), t = step * 0.42;
        cairo_new_path(Cr);
        Color(Rgb.Of(244, 241, 234));
        for (double x = r.X - h; x < r.Right + h; x += step)
        {
            cairo_move_to(Cr, x, r.Bottom); cairo_line_to(Cr, x + h, r.Y);
            cairo_line_to(Cr, x + h + t, r.Y); cairo_line_to(Cr, x + t, r.Bottom);
            cairo_close_path(Cr);
        }
        cairo_fill(Cr);
        Restore();
        clip = old;
    }

    // ---- text -------------------------------------------------------------------------
    void Use(FontFace f, double px)
    {
        cairo_set_font_face(Cr, _faces![(int)f]);
        cairo_set_font_size(Cr, px);
    }

    /// <summary>Runs of text: Barlow where it has the glyph, DejaVu Sans otherwise.</summary>
    static IEnumerable<(string Text, FontFace Face, double Px)> Runs(Font f, string s)
    {
        if (!f.IsBarlow) { yield return (s, f.Face, f.Px); yield break; }
        var fb = f.Face == FontFace.Regular ? FontFace.Sans : FontFace.SansBold;
        var sb = new System.Text.StringBuilder();
        bool? cur = null;
        foreach (var rune in s.EnumerateRunes())
        {
            bool ok = InBarlow(rune.Value);
            if (cur != null && ok != cur && sb.Length > 0)
            {
                yield return (sb.ToString(), cur.Value ? f.Face : fb, cur.Value ? f.Px : Math.Max(8, Math.Round(f.Px * 0.86)));
                sb.Clear();
            }
            cur = ok;
            sb.Append(rune.ToString());
        }
        if (sb.Length > 0)
            yield return (sb.ToString(), cur!.Value ? f.Face : fb, cur.Value ? f.Px : Math.Max(8, Math.Round(f.Px * 0.86)));
    }

    readonly Dictionary<Font, (int H, int A)> metrics = new();

    (int H, int A) Metrics(Font f)
    {
        if (metrics.TryGetValue(f, out var m)) return m;
        Use(f.Face, f.Px);
        cairo_font_extents(Cr, out var e);
        m = ((int)Math.Ceiling(e.Ascent + e.Descent), (int)Math.Round(e.Ascent));
        if (f.IsBarlow) m = ((int)Math.Round(f.Px * 1.2), (int)Math.Round(f.Px * 0.96));
        metrics[f] = m;
        return m;
    }

    public int FontHeight(Font f) => Metrics(f).H;
    public int FontAscent(Font f) => Metrics(f).A;

    public (int W, int H) MeasureFont(Font f, string s)
    {
        if (string.IsNullOrEmpty(s)) return (0, FontHeight(f));
        if (measureCache.TryGetValue((f, s), out var v)) return v;
        double w = 0;
        foreach (var (t, face, px) in Runs(f, s))
        {
            Use(face, px);
            cairo_text_extents(Cr, t, out var e);
            w += e.XAdvance;
        }
        if (measureCache.Count > 4000) measureCache.Clear();
        return measureCache[(f, s)] = ((int)Math.Ceiling(w), FontHeight(f));
    }

    /// <summary>Draws text with its box placed by anchor at (x, y), like blit(img, img.get_rect(anchor=pos)).</summary>
    public R Blit(Font f, string s, Rgb c, double x, double y, Anchor a = Anchor.TopLeft)
    {
        var (w, h) = MeasureFont(f, s);
        double left = a switch
        {
            Anchor.TopRight or Anchor.MidRight or Anchor.BottomRight => x - w,
            Anchor.MidTop or Anchor.Center or Anchor.MidBottom => x - w / 2.0,
            _ => x,
        };
        double top = a switch
        {
            Anchor.MidLeft or Anchor.MidRight or Anchor.Center => y - h / 2.0,
            Anchor.BottomLeft or Anchor.BottomRight or Anchor.MidBottom => y - h,
            _ => y,
        };
        left = Math.Round(left); top = Math.Round(top);
        if (string.IsNullOrEmpty(s)) return new R((int)left, (int)top, 0, h);
        double baseline = top + FontAscent(f);
        double cx = left;
        cairo_new_path(Cr);
        Color(c);
        foreach (var (t, face, px) in Runs(f, s))
        {
            Use(face, px);
            cairo_move_to(Cr, cx, baseline);
            cairo_show_text(Cr, t);
            cairo_text_extents(Cr, t, out var e);
            cx += e.XAdvance;
        }
        cairo_new_path(Cr);
        return new R((int)left, (int)top, w, h);
    }

    public string Ellipsize(Font f, string s, double maxW)
    {
        if (f.Size(s).W <= maxW) return s;
        int lo = 0, hi = s.Length;
        while (lo < hi)
        {
            int mid = (lo + hi + 1) / 2;
            if (f.Size(s[..mid] + "…").W <= maxW) lo = mid; else hi = mid - 1;
        }
        return s[..lo] + "…";
    }

    public void Dispose()
    {
        cairo_destroy(Cr);
        cairo_surface_destroy(Surface);
    }
}
