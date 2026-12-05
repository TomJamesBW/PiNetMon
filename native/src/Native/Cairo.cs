using System.Reflection;
using System.Runtime.InteropServices;

namespace PiNetMon.Native;

/// <summary>
/// Thin P/Invoke layer over Cairo (2D vector drawing) and FreeType (font loading).
/// Both are standard system libraries (libcairo2, libfreetype6) on Raspberry Pi OS,
/// so the app ships with no third-party managed packages.
/// </summary>
internal static unsafe class Cairo
{
    const string Lib = "cairo";

    static Cairo()
    {
        NativeLibrary.SetDllImportResolver(typeof(Cairo).Assembly, Resolve);
    }

    public static void Init() { /* forces the static constructor */ }

    static IntPtr Resolve(string name, Assembly asm, DllImportSearchPath? path)
    {
        string[] candidates = name switch
        {
            "cairo" => new[] { "libcairo.so.2", "libcairo.2.dylib", "/opt/homebrew/lib/libcairo.2.dylib", "/usr/local/lib/libcairo.2.dylib", "libcairo.so" },
            "freetype" => new[] { "libfreetype.so.6", "libfreetype.6.dylib", "/opt/homebrew/lib/libfreetype.6.dylib", "/usr/local/lib/libfreetype.6.dylib", "libfreetype.so" },
            _ => new[] { name },
        };
        foreach (var c in candidates)
            if (NativeLibrary.TryLoad(c, out var h)) return h;
        return IntPtr.Zero;
    }

    public const int FORMAT_ARGB32 = 0;
    public const int LINE_CAP_ROUND = 1;
    public const int LINE_JOIN_ROUND = 1;
    public const int ANTIALIAS_GRAY = 2;
    public const int HINT_STYLE_SLIGHT = 2;
    public const int HINT_METRICS_ON = 2;
    public const int OPERATOR_SOURCE = 1;
    public const int FILL_RULE_EVEN_ODD = 1;

    [StructLayout(LayoutKind.Sequential)]
    public struct TextExtents { public double XBearing, YBearing, Width, Height, XAdvance, YAdvance; }

    [StructLayout(LayoutKind.Sequential)]
    public struct FontExtents { public double Ascent, Descent, Height, MaxXAdvance, MaxYAdvance; }

    [DllImport(Lib)] public static extern IntPtr cairo_image_surface_create(int format, int w, int h);
    [DllImport(Lib)] public static extern byte* cairo_image_surface_get_data(IntPtr s);
    [DllImport(Lib)] public static extern int cairo_image_surface_get_stride(IntPtr s);
    [DllImport(Lib)] public static extern void cairo_surface_flush(IntPtr s);
    [DllImport(Lib)] public static extern void cairo_surface_destroy(IntPtr s);
    [DllImport(Lib)] public static extern int cairo_surface_write_to_png(IntPtr s, [MarshalAs(UnmanagedType.LPUTF8Str)] string file);

    [DllImport(Lib)] public static extern IntPtr cairo_create(IntPtr s);
    [DllImport(Lib)] public static extern void cairo_destroy(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_save(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_restore(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_set_source_rgba(IntPtr cr, double r, double g, double b, double a);
    [DllImport(Lib)] public static extern void cairo_set_operator(IntPtr cr, int op);
    [DllImport(Lib)] public static extern void cairo_set_line_width(IntPtr cr, double w);
    [DllImport(Lib)] public static extern void cairo_set_line_cap(IntPtr cr, int cap);
    [DllImport(Lib)] public static extern void cairo_set_line_join(IntPtr cr, int join);
    [DllImport(Lib)] public static extern void cairo_set_fill_rule(IntPtr cr, int rule);
    [DllImport(Lib)] public static extern void cairo_set_dash(IntPtr cr, double[]? dashes, int n, double offset);
    [DllImport(Lib)] public static extern void cairo_new_path(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_new_sub_path(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_close_path(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_move_to(IntPtr cr, double x, double y);
    [DllImport(Lib)] public static extern void cairo_line_to(IntPtr cr, double x, double y);
    [DllImport(Lib)] public static extern void cairo_curve_to(IntPtr cr, double x1, double y1, double x2, double y2, double x3, double y3);
    [DllImport(Lib)] public static extern void cairo_arc(IntPtr cr, double xc, double yc, double r, double a1, double a2);
    [DllImport(Lib)] public static extern void cairo_arc_negative(IntPtr cr, double xc, double yc, double r, double a1, double a2);
    [DllImport(Lib)] public static extern void cairo_rectangle(IntPtr cr, double x, double y, double w, double h);
    [DllImport(Lib)] public static extern void cairo_fill(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_fill_preserve(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_stroke(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_stroke_preserve(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_paint(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_clip(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_reset_clip(IntPtr cr);
    [DllImport(Lib)] public static extern void cairo_translate(IntPtr cr, double x, double y);
    [DllImport(Lib)] public static extern void cairo_scale(IntPtr cr, double x, double y);
    [DllImport(Lib)] public static extern void cairo_rotate(IntPtr cr, double a);

    [DllImport(Lib)] public static extern IntPtr cairo_ft_font_face_create_for_ft_face(IntPtr ftFace, int loadFlags);
    [DllImport(Lib)] public static extern void cairo_set_font_face(IntPtr cr, IntPtr face);
    [DllImport(Lib)] public static extern void cairo_set_font_size(IntPtr cr, double size);
    [DllImport(Lib)] public static extern void cairo_show_text(IntPtr cr, [MarshalAs(UnmanagedType.LPUTF8Str)] string text);
    [DllImport(Lib)] public static extern void cairo_text_extents(IntPtr cr, [MarshalAs(UnmanagedType.LPUTF8Str)] string text, out TextExtents ext);
    [DllImport(Lib)] public static extern void cairo_font_extents(IntPtr cr, out FontExtents ext);
    [DllImport(Lib)] public static extern IntPtr cairo_font_options_create();
    [DllImport(Lib)] public static extern void cairo_font_options_set_antialias(IntPtr o, int aa);
    [DllImport(Lib)] public static extern void cairo_font_options_set_hint_style(IntPtr o, int h);
    [DllImport(Lib)] public static extern void cairo_font_options_set_hint_metrics(IntPtr o, int h);
    [DllImport(Lib)] public static extern void cairo_set_font_options(IntPtr cr, IntPtr o);
}

internal static class FreeType
{
    const string Lib = "freetype";
    [DllImport(Lib)] public static extern int FT_Init_FreeType(out IntPtr library);
    [DllImport(Lib)] public static extern int FT_New_Face(IntPtr library, [MarshalAs(UnmanagedType.LPUTF8Str)] string path, IntPtr faceIndex, out IntPtr face);
}
