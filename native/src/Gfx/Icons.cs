using static PiNetMon.Native.Cairo;

namespace PiNetMon.Gfx;

/// <summary>
/// Vector line icons drawn on a 24-unit grid with round caps, so they stay sharp at any
/// size and take the category colour. Original drawings for PiNetMon.
/// </summary>
public static class Icons
{
    sealed class Pen
    {
        readonly IntPtr cr;
        public Pen(IntPtr cr) { this.cr = cr; }
        public Pen M(double x, double y) { cairo_move_to(cr, x, y); return this; }
        public Pen L(double x, double y) { cairo_line_to(cr, x, y); return this; }
        public Pen C(double a, double b, double c, double d, double e, double f) { cairo_curve_to(cr, a, b, c, d, e, f); return this; }
        public Pen Z() { cairo_close_path(cr); return this; }
        public Pen Seg(double x1, double y1, double x2, double y2) => M(x1, y1).L(x2, y2);
        public Pen Arc(double cx, double cy, double r, double fromDeg, double toDeg)
        {
            cairo_new_sub_path(cr);
            cairo_arc(cr, cx, cy, r, fromDeg * Math.PI / 180, toDeg * Math.PI / 180);
            return this;
        }
        public Pen Circle(double cx, double cy, double r) => Arc(cx, cy, r, 0, 360);
        public Pen Ellipse(double cx, double cy, double rx, double ry)
        {
            cairo_save(cr); cairo_translate(cr, cx, cy); cairo_scale(cr, rx, ry);
            cairo_new_sub_path(cr); cairo_arc(cr, 0, 0, 1, 0, 2 * Math.PI);
            cairo_restore(cr);
            return this;
        }
        public Pen RRect(double x, double y, double w, double h, double r)
        {
            cairo_new_sub_path(cr);
            cairo_arc(cr, x + w - r, y + r, r, -Math.PI / 2, 0);
            cairo_arc(cr, x + w - r, y + h - r, r, 0, Math.PI / 2);
            cairo_arc(cr, x + r, y + h - r, r, Math.PI / 2, Math.PI);
            cairo_arc(cr, x + r, y + r, r, Math.PI, 1.5 * Math.PI);
            cairo_close_path(cr);
            return this;
        }
        public void Stroke() => cairo_stroke(cr);
        public void Fill() => cairo_fill(cr);
        public void Dot(double x, double y, double r) { Circle(x, y, r); Fill(); }
    }

    static readonly Dictionary<string, Action<Pen>> Shapes = new()
    {
        ["autotest"] = p => { p.RRect(5, 4, 14, 17.5, 2).Stroke(); p.RRect(8.5, 2.5, 7, 3.5, 1).Stroke(); p.M(8.5, 13.2).L(11, 15.7).L(15.5, 10.7).Stroke(); },
        ["portinfo"] = p =>
        {
            p.RRect(3, 4.5, 18, 15, 2.5).Stroke();
            p.M(7, 15.5).L(7, 10.5).L(9, 10.5).L(9, 8.5).L(15, 8.5).L(15, 10.5).L(17, 10.5).L(17, 15.5).Z().Stroke();
            p.Seg(10, 11.8, 10, 13).Seg(12, 11.8, 12, 13).Seg(14, 11.8, 14, 13).Stroke();
        },
        ["cable"] = p =>
        {
            p.RRect(2.5, 8, 7.5, 8, 1.5).Stroke();
            p.Seg(10, 10.5, 12, 10.5).Seg(10, 13.5, 12, 13.5).Stroke();
            p.M(13.5, 12).L(15.2, 12).L(16.7, 6.5).L(18.8, 17.5).L(20.2, 12).L(22, 12).Stroke();
        },
        ["dhcp"] = p =>
        {
            p.RRect(3.5, 3.5, 17, 7, 1.8).Stroke(); p.RRect(3.5, 13.5, 17, 7, 1.8).Stroke();
            p.Seg(11, 7, 16.5, 7).Seg(11, 17, 16.5, 17).Stroke();
            p.Dot(7.3, 7, 1.25); p.Dot(7.3, 17, 1.25);
        },
        ["dupip"] = p =>
        {
            p.RRect(9, 9, 12, 12, 2).Stroke();
            p.M(15, 8.5).L(15, 5).C(15, 3.9, 14.1, 3, 13, 3).L(5, 3).C(3.9, 3, 3, 3.9, 3, 5).L(3, 13).C(3, 14.1, 3.9, 15, 5, 15).L(8.5, 15).Stroke();
            p.Seg(15, 12.5, 15, 15.5).Stroke(); p.Dot(15, 18, 1.1);
        },
        ["connectivity"] = p => { p.Circle(12, 12, 9).Stroke(); p.Ellipse(12, 12, 4, 9).Stroke(); p.Seg(3, 12, 21, 12).Stroke(); },
        ["ping"] = p => { p.M(2, 12.5).L(6, 12.5).L(8.7, 5).L(13, 19.5).L(15.6, 12.5).L(22, 12.5).Stroke(); },
        ["trace"] = p =>
        {
            p.Circle(5, 18, 2.2).Stroke(); p.Circle(19, 6, 2.2).Stroke();
            p.M(7.2, 18).L(13.5, 18).C(16.5, 18, 16.5, 12, 13.5, 12).L(10.5, 12).C(7.5, 12, 7.5, 6, 10.5, 6).L(16.8, 6).Stroke();
        },
        ["dns"] = p => { p.Circle(10.5, 10.5, 7).Stroke(); p.Seg(15.6, 15.6, 21, 21).Stroke(); p.Seg(7.5, 9, 13.5, 9).Seg(7.5, 12.3, 11.5, 12.3).Stroke(); },
        ["speed"] = p =>
        {
            p.Arc(12, 14, 9, 150, 390).Stroke();
            p.Seg(12, 14, 16.2, 8.6).Stroke(); p.Dot(12, 14, 1.8);
        },
        ["mtu"] = p =>
        {
            p.RRect(2.5, 7.5, 19, 9, 1.8).Stroke();
            p.Seg(6.5, 7.5, 6.5, 11).Seg(10, 7.5, 10, 12.5).Seg(13.5, 7.5, 13.5, 11).Seg(17, 7.5, 17, 12.5).Stroke();
        },
        ["m365"] = p =>
        {
            p.M(7.5, 18.5).L(17, 18.5).C(19.8, 18.5, 21.5, 16.6, 21.5, 14.3).C(21.5, 12, 19.8, 10.3, 17.6, 10.2)
             .C(16.9, 7.2, 14.6, 5.5, 11.9, 5.5).C(8.8, 5.5, 6.4, 7.8, 6.1, 10.8).C(3.9, 11.3, 2.5, 13, 2.5, 15)
             .C(2.5, 17, 4.6, 18.5, 7.5, 18.5).Z().Stroke();
            p.M(9.2, 13.6).L(11.3, 15.6).L(15, 11.7).Stroke();
        },
        ["nat"] = p =>
        {
            p.Seg(3, 8, 19, 8).M(15.5, 4.5).L(19, 8).L(15.5, 11.5).Stroke();
            p.Seg(21, 16, 5, 16).M(8.5, 12.5).L(5, 16).L(8.5, 19.5).Stroke();
        },
        ["ntp"] = p => { p.Circle(12, 12, 9).Stroke(); p.M(12, 7).L(12, 12).L(15.5, 14.2).Stroke(); },
        ["meraki"] = p =>
        {
            p.M(7, 13).L(17, 13).C(19.5, 13, 21, 11.4, 21, 9.5).C(21, 7.6, 19.5, 6.2, 17.6, 6.1).C(16.9, 3.7, 14.8, 2.5, 12.4, 2.5)
             .C(9.6, 2.5, 7.5, 4.4, 7.2, 6.9).C(5.1, 7.3, 3, 8.7, 3, 10.5).C(3, 12, 4.6, 13, 7, 13).Z().Stroke();
            p.Seg(12, 13, 12, 17).Stroke(); p.RRect(8, 17, 8, 4.5, 1).Stroke();
        },
        ["proxy"] = p =>
        {
            p.Seg(1, 15, 6, 15).Seg(18, 15, 23, 15).Stroke();
            p.RRect(6, 11, 12, 9, 1.5).Stroke(); p.Arc(12, 11, 4, 180, 360).Stroke(); p.Dot(12, 15.5, 1.6);
        },
        ["egress"] = p =>
        {
            p.Seg(15, 1, 15, 8).Seg(15, 16, 15, 23).Stroke();
            p.Seg(1, 12, 22, 12).M(18, 8).L(22, 12).L(18, 16).Stroke();
        },
        ["snmp"] = p =>
        {
            p.RRect(1, 9, 22, 10, 2).Stroke();
            p.RRect(4, 12.5, 3, 3, 0.5).Stroke(); p.RRect(9, 12.5, 3, 3, 0.5).Stroke(); p.RRect(14, 12.5, 3, 3, 0.5).Stroke();
            p.RRect(18.5, 12.5, 3, 3, 0.5).Fill();
            p.Seg(20, 1, 20, 5).Stroke(); p.M(17, 4.5).L(23, 4.5).L(20, 7.5).Z().Fill();
        },
        ["netscan"] = p =>
        {
            p.Circle(12, 12, 9).Stroke(); p.Circle(12, 12, 5).Stroke();
            p.Seg(12, 12, 18.4, 5.6).Stroke(); p.Dot(16, 15.5, 1.4); p.Dot(7.2, 9, 1.2);
        },
        ["portscan"] = p =>
        {
            p.Circle(10.5, 10.5, 7).Stroke(); p.Seg(15.6, 15.6, 21, 21).Stroke();
            p.Dot(7.7, 10.5, 1.15); p.Dot(10.5, 10.5, 1.15); p.Dot(13.3, 10.5, 1.15);
        },
        ["portspoof"] = p =>
        {
            p.RRect(2.5, 3, 19, 8, 4).Stroke(); p.Dot(17.5, 7, 2.4);
            p.RRect(2.5, 13, 19, 8, 4).Stroke(); p.Circle(6.5, 17, 2.2).Stroke();
        },
        ["capture"] = p => { p.Circle(12, 12, 9).Stroke(); p.Dot(12, 12, 4.2); },
        ["wifi"] = p =>
        {
            p.Arc(12, 19, 4, 225, 315).Stroke(); p.Arc(12, 19, 8.5, 225, 315).Stroke(); p.Arc(12, 19, 13, 225, 315).Stroke();
            p.Dot(12, 19, 1.5);
        },
        ["bluetooth"] = p => { p.M(6.5, 7.5).L(17, 16.5).L(12, 21).L(12, 3).L(17, 7.5).L(6.5, 16.5).Stroke(); },
        ["wol"] = p => { p.Arc(12, 13, 8, -55, 235).Stroke(); p.Seg(12, 2.8, 12, 11.5).Stroke(); },
        ["interfaces"] = p =>
        {
            p.RRect(9, 2.5, 6, 5.5, 1.2).Stroke(); p.RRect(2.5, 16, 6, 5.5, 1.2).Stroke(); p.RRect(15.5, 16, 6, 5.5, 1.2).Stroke();
            p.M(12, 8).L(12, 12).M(5.5, 16).L(5.5, 12).L(18.5, 12).L(18.5, 16).Stroke();
        },
        ["settings"] = p =>
        {
            const int teeth = 8; const double ro = 10, ri = 7.6, w = 0.36;
            for (int i = 0; i < teeth; i++)
            {
                double a = i * 2 * Math.PI / teeth, a0 = a - Math.PI / teeth, a1 = a - w, a2 = a + w, a3 = a + Math.PI / teeth;
                (double, double) P(double ang, double r) => (12 + r * Math.Cos(ang), 12 + r * Math.Sin(ang));
                var (x0, y0) = P(a0 + 0.12, ri); var (x1, y1) = P(a1, ri); var (x2, y2) = P(a1 + 0.1, ro);
                var (x3, y3) = P(a2 - 0.1, ro); var (x4, y4) = P(a2, ri); var (x5, y5) = P(a3 - 0.12, ri);
                if (i == 0) p.M(x0, y0); else p.L(x0, y0);
                p.L(x1, y1).L(x2, y2).L(x3, y3).L(x4, y4).L(x5, y5);
            }
            p.Z().Stroke(); p.Circle(12, 12, 3).Stroke();
        },
        ["update"] = p => { p.Seg(12, 3, 12, 15).M(7, 10.5).L(12, 15.5).L(17, 10.5).Stroke(); p.M(4, 15.5).L(4, 20).L(20, 20).L(20, 15.5).Stroke(); },
        ["usb"] = p =>
        {
            p.RRect(6.5, 9, 11, 13, 2.2).Stroke(); p.M(8.8, 9).L(8.8, 2.8).L(15.2, 2.8).L(15.2, 9).Stroke();
            p.Seg(11, 5.5, 11, 6.2).Seg(13, 5.5, 13, 6.2).Stroke();
        },
        ["smb"] = p =>
        {
            p.M(3, 4.5).L(9.3, 4.5).L(11.3, 6.8).L(21, 6.8).L(21, 16.5).L(3, 16.5).Z().Stroke();
            p.Seg(12, 16.5, 12, 21).Seg(6.5, 21, 17.5, 21).Stroke();
        },
        ["back"] = p => { p.Seg(19, 12, 5, 12).M(11, 6).L(5, 12).L(11, 18).Stroke(); },
        ["play"] = p => { p.M(7, 4.5).L(19.5, 12).L(7, 19.5).Z().Fill(); },
        ["stop"] = p => { p.RRect(5.5, 5.5, 13, 13, 2.2).Fill(); },
        ["check"] = p => { p.M(4.5, 12.5).L(9.5, 17.5).L(19.5, 6.5).Stroke(); },
        ["cross"] = p => { p.Seg(6, 6, 18, 18).Seg(18, 6, 6, 18).Stroke(); },
        ["warn"] = p => { p.M(12, 3.5).L(21.5, 20).L(2.5, 20).Z().Stroke(); p.Seg(12, 9.5, 12, 14).Stroke(); p.Dot(12, 17, 1.2); },
        ["bolt"] = p => { p.M(13.5, 2.5).L(5, 13.5).L(11.5, 13.5).L(10.5, 21.5).L(19, 10.5).L(12.5, 10.5).Z().Fill(); },
        ["refresh"] = p => { p.Arc(12, 12, 8, -30, 270).Stroke(); p.M(16.5, 2.5).L(19.2, 6).L(15, 7.5).Stroke(); },
        ["eject"] = p => { p.M(12, 4.5).L(20, 14).L(4, 14).Z().Fill(); p.RRect(4, 17, 16, 3, 1).Fill(); },
        ["terminal"] = p => { p.RRect(2.5, 4, 19, 16, 2).Stroke(); p.M(6.5, 9).L(9.5, 12).L(6.5, 15).Stroke(); p.Seg(11.5, 15.5, 16.5, 15.5).Stroke(); },
        ["keyboard"] = p => { p.RRect(2.5, 6, 19, 12, 2).Stroke(); p.Seg(6.5, 10, 7, 10).Seg(10, 10, 10.5, 10).Seg(13.5, 10, 14, 10).Seg(17, 10, 17.5, 10).Seg(8, 14, 16, 14).Stroke(); },
        ["calibrate"] = p => { p.Circle(12, 12, 6).Stroke(); p.Seg(12, 2, 12, 7).Seg(12, 17, 12, 22).Seg(2, 12, 7, 12).Seg(17, 12, 22, 12).Stroke(); },
        ["rotate"] = p => { p.RRect(6, 3, 12, 18, 2).Stroke(); p.Arc(12, 12, 10.5, 200, 250).Stroke(); },
        ["power"] = p => { p.Arc(12, 13, 8, -55, 235).Stroke(); p.Seg(12, 2.8, 12, 11.5).Stroke(); },
        ["ip"] = p => { p.RRect(3, 5, 18, 14, 2.5).Stroke(); p.Seg(7.5, 9, 7.5, 15).Stroke(); p.M(11, 15).L(11, 9).L(14, 9).C(17, 9, 17, 13, 14, 13).L(11, 13).Stroke(); },
        ["blink"] = p => { p.RRect(3, 7, 18, 10, 2).Stroke(); p.Dot(8, 12, 1.8); p.Seg(12, 12, 17, 12).Stroke(); },
        ["survey"] = p => { p.RRect(3, 3, 18, 18, 2).Stroke(); p.Seg(3, 9, 21, 9).Seg(3, 15, 21, 15).Seg(9, 3, 9, 21).Seg(15, 3, 15, 21).Stroke(); p.Dot(12, 12, 2.2); },
        ["radar"] = p => { p.Circle(12, 12, 9).Stroke(); p.Circle(12, 12, 4.5).Stroke(); p.Seg(12, 12, 18.4, 5.6).Stroke(); },
        ["file"] = p => { p.M(6, 3).L(14, 3).L(19, 8).L(19, 21).L(6, 21).Z().Stroke(); p.M(14, 3).L(14, 8).L(19, 8).Stroke(); },
        ["chev"] = p => { p.M(9, 5.5).L(15.5, 12).L(9, 18.5).Stroke(); },
        ["infinity"] = p =>
        {
            p.M(12, 12).C(9.5, 8.5, 4, 8.5, 4, 12).C(4, 15.5, 9.5, 15.5, 12, 12).C(14.5, 8.5, 20, 8.5, 20, 12).C(20, 15.5, 14.5, 15.5, 12, 12).Stroke();
        },
    };

    public static bool Has(string name) => Shapes.ContainsKey(name);

    public static void Draw(Canvas c, string name, R r, Rgb colour, double stroke = 2.0) =>
        Draw(c, name, r.X, r.Y, r.W, r.H, colour, stroke);

    public static void Draw(Canvas c, string name, double x, double y, double w, double h, Rgb colour, double stroke = 2.0)
    {
        if (!Shapes.TryGetValue(name, out var draw)) return;
        double s = Math.Min(w, h) / 24.0;
        cairo_save(c.Cr);
        cairo_new_path(c.Cr);
        cairo_translate(c.Cr, x + (w - 24 * s) / 2, y + (h - 24 * s) / 2);
        cairo_scale(c.Cr, s, s);
        cairo_set_line_width(c.Cr, stroke);
        cairo_set_line_cap(c.Cr, LINE_CAP_ROUND);
        cairo_set_line_join(c.Cr, LINE_JOIN_ROUND);
        cairo_set_source_rgba(c.Cr, colour.R, colour.G, colour.B, colour.A);
        draw(new Pen(c.Cr));
        cairo_restore(c.Cr);
    }
}
