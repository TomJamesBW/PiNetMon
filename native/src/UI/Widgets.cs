using PiNetMon.Gfx;

namespace PiNetMon.UI;

public enum TK { Down, Move, Up }

/// <summary>Drawing helpers shared by every screen (port of widgets.text / fit_font / overflow).</summary>
public static class Ui
{
    public static Canvas C => Canvas.Shared!;
    static List<(R Rect, string Full)>? overflow;

    public static void CaptureOverflow(List<(R, string)>? regions) => overflow = regions;

    public static void RegisterOverflow(R rect, string full)
    {
        if (overflow == null) return;
        var vis = rect.Inflate(8, 6);
        if (C.GetClip() is R clip) vis = vis.Clip(clip);
        if (vis.W > 0 && vis.H > 0) overflow.Add((vis, full));
    }

    public static string Ellipsize(Font f, string txt, double maxW) => C.Ellipsize(f, txt, maxW);

    public static Font FitFont(string txt, double maxW, double size, bool bold = false, double minSize = 10, bool mono = false)
    {
        while (size > minSize && T.Font(size, bold, mono).Size(txt).W > maxW) size -= 1;
        return T.Font(size, bold, mono);
    }

    /// <summary>widgets.text(): draw text anchored at pos, ellipsized to max_w (tap shows the full text).</summary>
    public static R Text(string? txt, double x, double y, double size = 14, Rgb? color = null, bool bold = false,
                         bool mono = false, Anchor anchor = Anchor.TopLeft, double maxW = 0)
    {
        var full = txt ?? "";
        var f = T.Font(size, bold, mono);
        var shown = maxW > 0 ? C.Ellipsize(f, full, maxW) : full;
        var r = C.Blit(f, shown, color ?? T.FG, x, y, anchor);
        if (shown != full) RegisterOverflow(r, full);
        return r;
    }

    public static R TextF(Font f, string txt, Rgb color, double x, double y, Anchor anchor = Anchor.TopLeft, double maxW = 0)
    {
        var shown = maxW > 0 ? C.Ellipsize(f, txt, maxW) : txt;
        var r = C.Blit(f, shown, color, x, y, anchor);
        if (shown != txt) RegisterOverflow(r, txt);
        return r;
    }

    static readonly HashSet<string> Acronyms = new() { "DHCP", "VLAN", "LLDP", "HTTPS", "HTTP", "ICMP", "IPV4", "IPV6", "SSID", "RSSI", "PCAP", "DORA", "IEEE", "NBNS", "MDNS", "SNMP", "UUID", "EDDYSTONE" };

    /// <summary>Sentence case for shouted card labels, keeping protocol acronyms intact.</summary>
    public static string NiceTitle(string title)
    {
        var words = title.Split(' ');
        for (int i = 0; i < words.Length; i++)
        {
            var w = words[i];
            var core = new string(w.Where(char.IsLetterOrDigit).ToArray());
            if (core.Length >= 4 && core.All(char.IsLetter) && core == core.ToUpperInvariant() && !Acronyms.Contains(core.ToUpperInvariant()))
                words[i] = w.ToLowerInvariant();
        }
        var t = string.Join(' ', words);
        return t.Length > 0 ? char.ToUpperInvariant(t[0]) + t[1..] : t;
    }

    /// <summary>Inline symbol (✓ ✗ ⚠ ⚡ …) drawn centred in rect.</summary>
    public static void Glyph(string ch, R rect, Rgb colour)
    {
        string? icon = ch switch { "✓" => "check", "✗" => "cross", "⚠" => "warn", "⚡" => "bolt", "▶" => "play", "■" => "stop", "←" => "back", "⚙" => "settings", "⇄" => "nat", "↻" => "refresh", "⏏" => "eject", _ => null };
        if (icon != null && Icons.Has(icon)) { Icons.Draw(C, icon, rect.Inflate(4, 4), colour, icon is "play" or "stop" ? 2 : 2.6); return; }
        var f = new Font(Math.Max(8, rect.H * 1.15), FontFace.Sans);
        C.Blit(f, ch, colour, rect.CenterX, rect.CenterY, Anchor.Center);
    }

    public static int SignalBars(double x, double y, int? dbm, int h = 12)
    {
        int level = dbm is null ? 0 : dbm >= -55 ? 4 : dbm >= -65 ? 3 : dbm >= -72 ? 2 : dbm >= -80 ? 1 : 0;
        var col = level >= 3 ? T.GOOD : level == 2 ? T.WARN : T.BAD;
        for (int i = 0; i < 4; i++)
        {
            int bh = h * (i + 1) / 4;
            C.Rect(i < level ? col : T.PANEL2, new R((int)x + i * 4, (int)y + h - bh, 3, bh), 0, 1);
        }
        return 16;
    }

    public static void Segments(R r, IList<string> labels, int active, bool enabled = true, bool pressed = false, double? size = null)
    {
        C.Card(r, 8, pressed ? T.PANEL.Lighten(10) : T.PANEL);
        int n = labels.Count, inset = 3;
        int w = (r.W - 2 * inset) / n;
        var f = T.Font(size ?? 12, true);
        for (int i = 0; i < n; i++)
        {
            var seg = new R(r.X + inset + i * w, r.Y + inset, i < n - 1 ? w : r.Right - inset - (r.X + inset + i * w), r.H - 2 * inset);
            bool on = i == active;
            if (on)
            {
                C.Rect(T.PANEL2, seg, 0, 6);
                C.Rect(T.CAT, new R(seg.X + 8, seg.Bottom - 3, seg.W - 16, 2), 0, 1);
            }
            var col = enabled ? (on ? T.FG : T.DIM) : T.FAINT;
            C.Blit(f, C.Ellipsize(f, labels[i], seg.W - 8), col, seg.CenterX, seg.CenterY - (on ? 1 : 0), Anchor.Center);
        }
    }

    public static void Scrollbar(R r, int total, int visible, int pos, int maxPos)
    {
        var track = new R(r.Right - 5, r.Y + 3, 3, r.H - 6);
        C.Rect(T.PANEL, track, 0, 1.5);
        int th = Math.Max(12, (int)(track.H * (double)visible / Math.Max(1, total)));
        int ty = track.Y + (int)((track.H - th) * (pos / (double)Math.Max(1, maxPos)));
        C.Rect(T.DIM, new R(track.X, ty, track.W, th), 0, 1.5);
    }
}

public abstract class Widget
{
    public R Rect;
    public bool Visible = true;
    public bool Focusable = true;
    protected Widget(R rect) { Rect = rect; }
    public virtual void Draw() { }
    public virtual bool Touch(TK kind, int x, int y) => false;
    public virtual void ResetPress() { }
}

public class Button : Widget
{
    public string Label;
    public string? Sub;
    public Action? OnTap;
    public string Style;
    public double? FontSize;
    public string Align;
    public int Radius;
    public bool Pressed;
    public bool Enabled = true;
    public (string[] Labels, int Active)? Segments;
    public string? Icon;
    public object? Tag;

    public Button(R rect, string label, Action? onTap = null, string style = "normal", string? sub = null,
                  double? fontSize = null, string align = "center", int radius = 8) : base(rect)
    {
        Label = label; OnTap = onTap; Style = style; Sub = sub; FontSize = fontSize; Align = align; Radius = radius;
    }

    public override void ResetPress() => Pressed = false;

    public (Rgb Bg, Rgb Fg, Rgb? Line) Colours()
    {
        Rgb bg, fg = T.FG; Rgb? line = null;
        switch (Style)
        {
            case "primary": bg = T.CAT; fg = T.INK_ON_ACCENT; break;
            case "stop": bg = T.BAD; fg = T.FG; break;
            case "danger": bg = Rgb.Of(86, 38, 36); break;
            case "chip": case "segment": case "back": case "tile": bg = T.PANEL; line = T.EDGE; break;
            case "active": bg = T.Tint(T.CAT, .20); line = T.CAT; break;
            case "field": bg = T.LOG_BG; line = T.BORDER; break;
            case "key": bg = T.PANEL2; break;
            default: bg = T.PANEL2; break;
        }
        if (Style == "back") line = null;
        if (!Enabled)
        {
            bg = Style == "field" ? T.LOG_BG : T.PANEL; fg = T.FAINT;
            line = Style is "field" or "active" or "chip" ? T.EDGE : null;
        }
        else if (Pressed)
        {
            bg = bg.Lighten(28);
            if (line is Rgb l) line = l.Lighten(24);
        }
        return (bg, fg, line);
    }

    public override void Draw()
    {
        var c = Ui.C;
        var r = Rect;
        if (Segments is { } seg) { Ui.Segments(r, seg.Labels, seg.Active, Enabled, Pressed, FontSize); return; }
        var (bg, fg, line) = Colours();
        if (Style == "back")
        {
            if (Pressed) c.Rect(T.PANEL2, r, 0, Radius);
            Icons.Draw(c, "back", r.CenterX - 11, r.CenterY - 11, 22, 22, fg, 2.2);
            return;
        }
        c.Rect(bg, r, 0, Radius);
        if (line is Rgb ln) c.Rect(ln, r, Style == "active" ? 2 : 1, Radius);
        if (Style == "tile") c.Rect(T.CAT, new R(r.X, r.Y + 6, 3, r.H - 12), 0, 2);
        int pad = Style is "tile" or "field" ? 11 : 6;
        double size = FontSize ?? Math.Max(11, Math.Min(18, (int)(r.H * 0.42)));
        string label = Label;
        if (Sub != null)
        {
            size = FontSize ?? Math.Max(12, Math.Min(20, (int)(r.H * 0.26)));
            var f1 = Ui.FitFont(label, r.W - 2 * pad, size, true);
            var f2 = T.Font(Math.Max(11, size - 4));
            var sub = c.Ellipsize(f2, Sub, r.W - 2 * pad);
            var shown = c.Ellipsize(f1, label, r.W - 2 * pad);
            if (sub != Sub || shown != label) Ui.RegisterOverflow(r, label + "\n\n" + Sub);
            int h1 = f1.Height, h2 = f2.Height, gap = -1;
            int y = r.CenterY - (h1 + gap + h2) / 2;
            var subCol = Enabled ? (Style is "primary" or "stop" ? fg : T.DIM) : fg;
            if (Align == "left" || Style == "tile")
            {
                c.Blit(f1, shown, fg, r.X + pad, y);
                c.Blit(f2, sub, subCol, r.X + pad, y + h1 + gap);
            }
            else
            {
                c.Blit(f1, shown, fg, r.CenterX, y, Anchor.MidTop);
                c.Blit(f2, sub, subCol, r.CenterX, y + h1 + gap, Anchor.MidTop);
            }
            return;
        }
        // Leading ▶ / ■ become vector icons, as in the redesigned Ping screen.
        string? icon = Icon;
        if (icon == null && label.Length > 2 && label[1] == ' ' && (label[0] == '▶' || label[0] == '■'))
        {
            icon = label[0] == '▶' ? "play" : "stop";
            label = label[2..];
        }
        bool bold = Style != "field";
        double iconW = icon != null ? Math.Round(size * 0.95) : 0, gapW = icon != null && label.Length > 0 ? 6 : 0;
        var f = Ui.FitFont(label, r.W - 2 * pad - iconW - gapW, size, bold);
        var shownL = c.Ellipsize(f, label, r.W - 2 * pad - iconW - gapW);
        if (shownL != label) Ui.RegisterOverflow(r, Label);
        int tw = f.Size(shownL).W;
        if (Align == "left" || Style == "field")
        {
            double x = r.X + pad;
            if (icon != null) { Icons.Draw(c, icon, x, r.CenterY - iconW / 2, iconW, iconW, fg, 2.4); x += iconW + gapW; }
            c.Blit(f, shownL, fg, x, r.CenterY, Anchor.MidLeft);
        }
        else
        {
            double x = r.CenterX - (iconW + gapW + tw) / 2.0;
            if (icon != null) { Icons.Draw(c, icon, x, r.CenterY - iconW / 2, iconW, iconW, fg, 2.4); x += iconW + gapW; }
            c.Blit(f, shownL, fg, x, r.CenterY, Anchor.MidLeft);
        }
    }

    public override bool Touch(TK kind, int x, int y)
    {
        if (kind == TK.Down)
        {
            if (Enabled && Rect.Collide(x, y)) { Pressed = true; return true; }
            return false;
        }
        if (!Pressed) return false;
        bool inside = Rect.Inflate(20, 20).Collide(x, y);
        if (kind == TK.Move) return true;
        Pressed = false;
        if (inside) OnTap?.Invoke();
        return true;
    }
}

/// <summary>Scrollable, auto-following text view. Drag to scroll, tap to jump to the live tail.</summary>
public class LogView : Widget
{
    public int MaxLines = 3000;
    public Font Font;
    public int Lh, Cw, Pad = 4, Cols, Rows, ContIndent;
    public readonly List<(string, Rgb?)> Src = new();
    public readonly List<(string, Rgb?)> Wrapped = new();
    public int Top;
    public bool Follow = true;
    (int Y, int Top, bool Moved)? drag;

    public LogView(R rect, double size = 13, int contIndent = 2) : base(rect)
    {
        Font = T.Font(size, mono: true);
        Lh = Font.LineSize;
        Cw = Math.Max(1, Font.Size("MMMMMMMMMM").W / 10);
        ContIndent = contIndent;
        Layout();
    }

    public virtual void Layout()
    {
        Cols = Math.Max(12, (Rect.W - 2 * Pad - 6) / Cw);
        Rows = Math.Max(1, (Rect.H - 2 * Pad) / Lh);
    }

    public void Clear() { Src.Clear(); Wrapped.Clear(); Top = 0; Follow = true; }

    public void Append(string txt, Rgb? color = null)
    {
        Src.Add((txt, color));
        Wrap(txt, color);
        if (Wrapped.Count > MaxLines)
        {
            int cut = Wrapped.Count - MaxLines + 500;
            Wrapped.RemoveRange(0, cut);
            if (Src.Count > MaxLines) Src.RemoveRange(0, Src.Count - MaxLines);
            Top = Math.Max(0, Top - cut);
        }
        if (Follow) Top = MaxTop();
    }

    public void Extend(IEnumerable<(string, Rgb?)> lines) { foreach (var (t, c) in lines) Append(t, c); }

    public void SetLines(IEnumerable<(string, Rgb?)> lines, bool keepScroll = true)
    {
        int top = Top; bool follow = Follow;
        Clear();
        Follow = false;
        Extend(lines);
        if (keepScroll) { Top = Math.Min(top, MaxTop()); Follow = follow && Top >= MaxTop(); }
        else Top = 0;
    }

    void Wrap(string txt, Rgb? color)
    {
        txt = txt.Replace("\t", "    ").TrimEnd();
        if (txt.Length == 0) { Wrapped.Add(("", color)); return; }
        bool first = true;
        var ind = new string(' ', ContIndent);
        foreach (var part in txt.Split('\n'))
        {
            var t = part.TrimEnd();
            if (t.Length == 0) { Wrapped.Add(("", color)); continue; }
            while (t.Length > 0)
            {
                int n = first ? Cols : Cols - ContIndent;
                string chunk;
                if (t.Length <= n) { chunk = t; t = ""; }
                else
                {
                    int cut = t.LastIndexOf(' ', Math.Min(n, t.Length - 1), Math.Max(1, n - n / 2));
                    if (cut <= 0) cut = n;
                    chunk = t[..cut]; t = t[cut..].TrimStart();
                }
                Wrapped.Add((first ? chunk : ind + chunk, color));
                first = false;
            }
        }
    }

    public int MaxTop() => Math.Max(0, Wrapped.Count - Rows);

    public override void Draw()
    {
        var c = Ui.C;
        var r = Rect;
        c.Rect(T.LOG_BG, r, 0, 6);
        var old = c.GetClip();
        c.SetClip(old is R o ? r.Inflate(-2, -2).Clip(o) : r.Inflate(-2, -2));
        int y = r.Y + Pad;
        for (int i = Top; i < Math.Min(Wrapped.Count, Top + Rows); i++)
        {
            var (t, col) = Wrapped[i];
            if (t.Length > 0) c.Blit(Font, t, col ?? T.FG, r.X + Pad + 2, y);
            y += Lh;
        }
        c.SetClip(old);
        int n = Wrapped.Count;
        if (n > Rows)
        {
            Ui.Scrollbar(r, n, Rows, Top, MaxTop());
            if (!Follow && Top < MaxTop())
            {
                var f = T.Font(11, true);
                var (w, h) = f.Size(" ▼ more ");
                var b = new R(r.Right - 8 - w, r.Bottom - 3 - h, w, h);
                c.Rect(T.ACCENT_DK, b, 0, 4);
                c.Blit(f, " ▼ more ", T.WHITE, b.X, b.Y);
            }
        }
    }

    public override bool Touch(TK kind, int x, int y)
    {
        if (kind == TK.Down)
        {
            if (Rect.Collide(x, y)) { drag = (y, Top, false); return true; }
            return false;
        }
        if (drag is not { } d) return false;
        if (kind == TK.Move)
        {
            int dy = y - d.Y;
            bool moved = d.Moved || Math.Abs(dy) > 6;
            drag = (d.Y, d.Top, moved);
            if (moved) { Top = Math.Min(Math.Max(0, d.Top - dy / Lh), MaxTop()); Follow = Top >= MaxTop(); }
            return true;
        }
        if (!d.Moved) { Top = MaxTop(); Follow = true; }
        drag = null;
        return true;
    }

    public override void ResetPress() => drag = null;
}

/// <summary>Scrollable list of tappable rows. Render(rect, item, pressed) draws one row.</summary>
public class ListView<TItem> : Widget, IListView
{
    public int RowH;
    public Action<R, TItem, bool> Render;
    public Action<TItem>? OnTap;
    public List<TItem> Items = new();
    public int Offset { get; set; }
    public string Empty;
    (int Y, int Off, bool Moved)? drag;
    public int? PressedIndex;

    public ListView(R rect, int rowH, Action<R, TItem, bool> render, Action<TItem>? onTap = null, string empty = "Nothing to show") : base(rect)
    {
        RowH = rowH; Render = render; OnTap = onTap; Empty = empty;
    }

    public int Count => Items.Count;
    public int RowHeight => RowH;
    public void SetItems(IEnumerable<TItem> items) { Items = items.ToList(); Offset = Math.Min(Offset, MaxOffset()); }
    public int MaxOffset() => Math.Max(0, Items.Count * RowH - Rect.H);
    public int? Index(int y) { int i = (y - Rect.Y + Offset) / RowH; return y >= Rect.Y && i >= 0 && i < Items.Count ? i : null; }
    public Action? ActivateAt(int y) { var i = Index(y); if (i is int k && OnTap != null) { var item = Items[k]; return () => OnTap(item); } return null; }
    public override void ResetPress() { drag = null; PressedIndex = null; }

    public override void Draw()
    {
        var c = Ui.C;
        var r = Rect;
        c.Rect(T.LOG_BG, r, 0, 6);
        if (Items.Count == 0) { Ui.Text(Empty, r.CenterX, r.CenterY, 13, T.DIM, anchor: Anchor.Center, maxW: r.W - 12); return; }
        var old = c.GetClip();
        c.SetClip(old is R o ? r.Inflate(-2, -2).Clip(o) : r.Inflate(-2, -2));
        int first = Offset / RowH;
        int y = r.Y - Offset % RowH;
        for (int i = first; i < Items.Count; i++)
        {
            if (y > r.Bottom) break;
            Render(new R(r.X + 2, y + 1, r.W - 10, RowH - 2), Items[i], i == PressedIndex);
            y += RowH;
        }
        c.SetClip(old);
        int total = Items.Count * RowH;
        if (total > r.H) Ui.Scrollbar(r, total, r.H, Offset, MaxOffset());
    }

    public override bool Touch(TK kind, int x, int y)
    {
        if (kind == TK.Down)
        {
            if (!Rect.Collide(x, y)) return false;
            drag = (y, Offset, false);
            PressedIndex = Index(y);
            return true;
        }
        if (drag is not { } d) return false;
        if (kind == TK.Move)
        {
            int dy = y - d.Y;
            bool moved = d.Moved || Math.Abs(dy) > 8;
            if (moved) PressedIndex = null;
            drag = (d.Y, d.Off, moved);
            if (moved) Offset = Math.Min(Math.Max(0, d.Off - dy), MaxOffset());
            return true;
        }
        var idx = PressedIndex;
        bool mv = d.Moved || Math.Abs(y - d.Y) > 8;
        drag = null; PressedIndex = null;
        if (!mv && idx is int k && OnTap != null && Rect.Collide(x, y) && Index(y) == k) OnTap(Items[k]);
        return true;
    }
}

public interface IListView
{
    int Count { get; }
    int RowHeight { get; }
    int Offset { get; set; }
    int MaxOffset();
    Action? ActivateAt(int y);
}

/// <summary>Fixed result cards with immediate previous/next page jumps.</summary>
public class PagedGrid<TItem> : Widget, IPagedGrid
{
    public Action<R, TItem, bool> Render;
    public Action<TItem>? OnTap;
    public int Columns;
    public List<TItem> Items = new();
    public int Page { get; set; }
    public int? PressedIndex;
    (int X, int Y)? origin;
    public int Rows, Capacity;
    public Button Prev { get; }
    public Button Next { get; }
    public string EmptyTitle = "Ready when you are", EmptySub = "Start a test to see results";

    public PagedGrid(R rect, Action<R, TItem, bool> render, Action<TItem>? onTap = null, int columns = 2) : base(rect)
    {
        Render = render; OnTap = onTap; Columns = columns;
        Rows = Math.Max(1, (Rect.H - 27) / 68);
        Capacity = Rows * columns;
        Prev = new Button(new R(Rect.X, Rect.Bottom - 27, 82, 27), "‹ Previous", () => Turn(-1), "chip", fontSize: 11);
        Next = new Button(new R(Rect.Right - 82, Rect.Bottom - 27, 82, 27), "Next ›", () => Turn(1), "chip", fontSize: 11);
    }

    public void Relayout(R r)
    {
        Rect = r;
        Rows = Math.Max(1, (Rect.H - 27) / 68);
        Capacity = Rows * Columns;
        Prev.Rect = new R(Rect.X, Rect.Bottom - 27, 82, 27);
        Next.Rect = new R(Rect.Right - 82, Rect.Bottom - 27, 82, 27);
    }

    public int Pages() => Math.Max(1, (Items.Count + Capacity - 1) / Capacity);
    public void SetItems(IEnumerable<TItem> items) { Items = items.ToList(); Page = Math.Min(Page, Pages() - 1); }
    public void Turn(int delta) => Page = Math.Min(Math.Max(0, Page + delta), Pages() - 1);
    public override void ResetPress() { origin = null; PressedIndex = null; }

    public IEnumerable<(int Index, R Box)> Boxes()
    {
        int gap = 6;
        int width = (Rect.W - (Columns - 1) * gap) / Columns;
        int height = (Rect.H - 33 - (Rows - 1) * gap) / Rows;
        for (int local = 0; local < Capacity; local++)
        {
            int index = Page * Capacity + local;
            if (index >= Items.Count) yield break;
            yield return (index, new R(Rect.X + (local % Columns) * (width + gap), Rect.Y + (local / Columns) * (height + gap), width, height));
        }
    }

    public Action? ActivateAt(int x, int y)
    {
        if (OnTap == null) return null;
        foreach (var (i, b) in Boxes()) if (b.Collide(x, y)) { var item = Items[i]; return () => OnTap(item); }
        return null;
    }

    public override void Draw()
    {
        var c = Ui.C;
        var old = c.GetClip();
        c.SetClip(Rect);
        if (Items.Count == 0)
        {
            Ui.Text(EmptyTitle, Rect.CenterX, Rect.CenterY - 24, 14, T.FG, true, anchor: Anchor.Center);
            Ui.Text(EmptySub, Rect.CenterX, Rect.CenterY, 11, T.DIM, anchor: Anchor.Center);
        }
        foreach (var (i, r) in Boxes()) Render(r, Items[i], PressedIndex == i);
        Prev.Enabled = Page > 0;
        Next.Enabled = Page < Pages() - 1;
        if (Pages() > 1)
        {
            Prev.Draw(); Next.Draw();
            Ui.Text($"{Page + 1} / {Pages()}", Rect.CenterX, Rect.Bottom - 14, 10, T.DIM, anchor: Anchor.Center);
        }
        else Ui.Text("Tap a card for details", Rect.CenterX, Rect.Bottom - 14, 10, T.DIM, anchor: Anchor.Center);
        c.SetClip(old);
    }

    public override bool Touch(TK kind, int x, int y)
    {
        if (Pages() > 1)
            foreach (var b in new[] { Prev, Next })
                if (b.Touch(kind, x, y)) return true;
        if (kind == TK.Down && Rect.Collide(x, y))
        {
            origin = (x, y);
            PressedIndex = null;
            foreach (var (i, r) in Boxes()) if (r.Collide(x, y)) { PressedIndex = i; break; }
            return true;
        }
        if (origin is { } o)
        {
            int d = Math.Abs(x - o.X) + Math.Abs(y - o.Y);
            if (kind == TK.Move && d > 12) PressedIndex = null;
            if (kind == TK.Up)
            {
                var index = PressedIndex;
                origin = null; PressedIndex = null;
                if (d <= 12 && index is int k && OnTap != null && Boxes().Any(b => b.Index == k && b.Box.Collide(x, y)))
                    OnTap(Items[k]);
            }
            return true;
        }
        return false;
    }
}

public interface IPagedGrid
{
    int Page { get; }
    IEnumerable<(int Index, R Box)> Boxes();
    int Pages();
    void Turn(int delta);
    Button Prev { get; }
    Button Next { get; }
    Action? ActivateAt(int x, int y);
}

/// <summary>RAW text pages; no continuous drag repainting on slow SPI panels.</summary>
public class PagedLogView : LogView
{
    public readonly Button Prev, Next;

    public PagedLogView(R rect, double size = 11, int contIndent = 2) : base(rect, size, contIndent)
    {
        Prev = new Button(new R(Rect.X, Rect.Bottom - 27, 82, 27), "‹ Previous", () => Turn(-1), "chip", fontSize: 11);
        Next = new Button(new R(Rect.Right - 82, Rect.Bottom - 27, 82, 27), "Next ›", () => Turn(1), "chip", fontSize: 11);
        Layout();
    }

    public override void Layout()
    {
        base.Layout();
        Rows = Math.Max(1, (Rect.H - 35) / Lh);
        if (Prev != null)
        {
            Prev.Rect = new R(Rect.X, Rect.Bottom - 27, 82, 27);
            Next.Rect = new R(Rect.Right - 82, Rect.Bottom - 27, 82, 27);
        }
    }

    public void Turn(int delta) { Top = Math.Min(Math.Max(0, Top + delta * Rows), MaxTop()); Follow = false; }

    public override void Draw()
    {
        base.Draw();
        Ui.C.Rect(T.BG, new R(Rect.X, Rect.Bottom - 31, Rect.W, 31));
        if (MaxTop() == 0) return;
        Prev.Enabled = Top > 0;
        Next.Enabled = Top < MaxTop();
        Prev.Draw(); Next.Draw();
        int start = Wrapped.Count > 0 ? Top + 1 : 0;
        Ui.Text($"{start}–{Math.Min(Top + Rows, Wrapped.Count)}", Rect.CenterX, Rect.Bottom - 14, 10, T.DIM, anchor: Anchor.Center);
    }

    public override bool Touch(TK kind, int x, int y)
    {
        if (MaxTop() > 0)
            foreach (var b in new[] { Prev, Next })
                if (b.Touch(kind, x, y)) return true;
        return Rect.Collide(x, y) && kind == TK.Down;
    }
}
