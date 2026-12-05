using PiNetMon.Gfx;
using PiNetMon.Platform;

namespace PiNetMon.UI;

/// <summary>
/// D-pad navigation (PocketTerm35): a focus ring that moves between on-screen controls.
/// Targets come from the screen's widgets; a press is delivered as a tap at the centre.
/// D-pad/arrows move · Start, A, X, Enter, Space press · Select, B, Y, Esc, Backspace go back ·
/// L/R, PgUp/PgDn scroll.
/// </summary>
public sealed class Focus
{
    public static readonly Dictionary<string, (int, int)> MOVE = new() { ["up"] = (0, -1), ["down"] = (0, 1), ["left"] = (-1, 0), ["right"] = (1, 0) };
    public static readonly HashSet<string> PRESS = new() { "pause", "enter", "space", "a", "x" };
    public static readonly HashSet<string> BACK = new() { "sysrq", "esc", "backspace", "b", "y" };
    public static readonly Dictionary<string, int> SCROLL = new() { ["l"] = -1, ["pageup"] = -1, ["r"] = 1, ["pagedown"] = 1 };

    public sealed class Target
    {
        public object Key; public R Rect; public Action Activate; public Widget? Widget; public int? Index;
        public Target(object key, R rect, Action activate, Widget? widget = null, int? index = null)
        { Key = key; Rect = rect; Activate = activate; Widget = widget; Index = index; }
    }

    readonly App app;
    public bool Visible;
    public Focus(App app) { this.app = app; }

    public static void Tap(Screen screen, R rect)
    {
        var (x, y) = rect.Center;
        screen.TouchEv(new Ev("down", x, y, x, y));
        screen.TouchEv(new Ev("up", x, y, x, y));
    }

    static R RowRect(Widget view, IListView lv, int index)
    {
        var r = view.Rect;
        int y = r.Y - lv.Offset + index * lv.RowHeight;
        return new R(r.X + 2, y + 1, r.W - 10, lv.RowHeight - 2);
    }

    public static List<Target> WidgetTargets(Screen screen, IEnumerable<Widget> widgets)
    {
        var outp = new List<Target>();
        var clip = new R(0, 0, screen.W, screen.H);
        foreach (var w in widgets)
        {
            if (!w.Visible || w == screen.BackButton || !w.Focusable) continue;
            if (w is IListView lv)
            {
                for (int i = 0; i < lv.Count; i++)
                {
                    var row = RowRect(w, lv, i);
                    if (row.Collide(w.Rect))
                    {
                        var rr = row.Clip(w.Rect);
                        outp.Add(new Target(("row", w, i), rr, () => Tap(screen, rr), w, i));
                    }
                }
                continue;
            }
            if (w is IPagedGrid pg)
            {
                foreach (var (i, box) in pg.Boxes().ToList())
                    outp.Add(new Target(("card", w, i), box, () => Tap(screen, box), w, i));
                if (pg.Pages() > 1)
                    foreach (var b in new[] { pg.Prev, pg.Next })
                        if (b.Enabled) outp.Add(new Target(("page", w, b.Label), b.Rect, () => Tap(screen, b.Rect), w));
                continue;
            }
            if (w is PagedLogView pl)
            {
                if (pl.MaxTop() > 0)
                    foreach (var b in new[] { pl.Prev, pl.Next })
                        if (b.Enabled) outp.Add(new Target(("page", w, b.Label), b.Rect, () => Tap(screen, b.Rect), w));
                continue;
            }
            if (w is LogView) continue;
            if (w is Button bt && (!bt.Enabled || (bt.OnTap == null && w.GetType() == typeof(Button)))) continue;
            if (!w.Rect.Collide(clip) || w.Rect.W < 4 || w.Rect.H < 4) continue;
            var wr = w.Rect;
            outp.Add(new Target(("w", w), wr, () => Tap(screen, wr), w));
        }
        return outp;
    }

    public static List<Target> TargetsFor(Screen s) => s.FocusTargets() ?? WidgetTargets(s, s.Widgets);

    static List<Target> ReadingOrder(List<Target> t) => t.OrderBy(x => x.Rect.Y / 12).ThenBy(x => x.Rect.X).ToList();

    static Target? Best(R cur, List<Target> targets, int dx, int dy)
    {
        var (cx, cy) = cur.Center;
        Target? best = null; double? bestScore = null;
        foreach (var t in targets)
        {
            var (tx, ty) = t.Rect.Center;
            int ax = tx - cx, ay = ty - cy;
            int along = ax * dx + ay * dy;
            if (along <= 4) continue;
            int overlap, gap;
            if (dx != 0)
            {
                overlap = Math.Min(cur.Bottom, t.Rect.Bottom) - Math.Max(cur.Top, t.Rect.Top);
                gap = dx > 0 ? t.Rect.Left - cur.Right : cur.Left - t.Rect.Right;
            }
            else
            {
                overlap = Math.Min(cur.Right, t.Rect.Right) - Math.Max(cur.Left, t.Rect.Left);
                gap = dy > 0 ? t.Rect.Top - cur.Bottom : cur.Top - t.Rect.Bottom;
            }
            int across = Math.Abs(dx != 0 ? ay : ax);
            double score = Math.Max(gap, 0) + (overlap > 0 ? 0 : across * 2 + 40) + across * 0.25;
            if (bestScore == null || score < bestScore) { best = t; bestScore = score; }
        }
        return best;
    }

    object? Owner => app.Popup != null ? app.Popup : app.Stack.Count > 0 ? app.Stack[^1] : null;

    List<Target> Targets()
    {
        if (app.Popup is TextPopup p) return p.Targets();
        return app.Stack.Count > 0 ? TargetsFor(app.Stack[^1]) : new();
    }

    (object? Key, R? Rect) Memory()
    {
        return Owner switch { Screen s => (s.FocusKey, s.FocusRect), TextPopup p => (p.FocusKey, p.FocusRect), _ => (null, null) };
    }

    void Remember(Target t)
    {
        if (Owner is Screen s) { s.FocusKey = t.Key; s.FocusRect = t.Rect; }
        else if (Owner is TextPopup p) { p.FocusKey = t.Key; p.FocusRect = t.Rect; }
    }

    public Target? Current(List<Target>? targets = null)
    {
        if (Owner == null) return null;
        targets ??= Targets();
        if (targets.Count == 0) return null;
        var (key, last) = Memory();
        foreach (var t in targets) if (Equals(t.Key, key)) return t;
        Target pick;
        if (last is R lr)
        {
            var (cx, cy) = lr.Center;
            pick = targets.OrderBy(t => Math.Abs(t.Rect.CenterX - cx) + Math.Abs(t.Rect.CenterY - cy)).First();
        }
        else pick = ReadingOrder(targets)[0];
        Remember(pick);
        return pick;
    }

    public bool Move(string direction)
    {
        var targets = Targets();
        var cur = Current(targets);
        if (cur == null) return false;
        if (!Visible) { Visible = true; return true; }
        var (dx, dy) = MOVE[direction];
        Target? nxt = null;
        if (cur.Widget is IListView lv && cur.Index is int idx && dy != 0) nxt = ListStep(cur.Widget, lv, idx + dy);
        nxt ??= Best(cur.Rect, targets.Where(t => !Equals(t.Key, cur.Key)).ToList(), dx, dy);
        if (nxt == null && cur.Widget is IPagedGrid pg && dy > 0 && pg.Page < pg.Pages() - 1)
        {
            pg.Turn(1);
            nxt = Targets().FirstOrDefault(t => t.Widget == cur.Widget && t.Key is ValueTuple<string, Widget, int> k && k.Item1 == "card");
        }
        if (nxt == null) return false;
        Remember(nxt);
        return true;
    }


    Target? ListStep(Widget view, IListView lv, int index)
    {
        if (index < 0 || index >= lv.Count) return null;
        var row = RowRect(view, lv, index);
        if (row.Top < view.Rect.Top) lv.Offset = Math.Max(0, lv.Offset - (view.Rect.Top - row.Top));
        else if (row.Bottom > view.Rect.Bottom) lv.Offset = Math.Min(lv.MaxOffset(), lv.Offset + row.Bottom - view.Rect.Bottom + 2);
        return Targets().FirstOrDefault(t => t.Widget == view && t.Index == index);
    }

    public bool Press()
    {
        var cur = Current();
        if (cur == null) return false;
        if (!Visible) { Visible = true; return true; }
        cur.Activate();
        return true;
    }

    public bool ScrollBy(int delta)
    {
        if (Owner is Screen s && s.Scroll(delta)) return true;
        var cur = Current();
        Widget? widget = cur?.Widget;
        if (!Scrollable(widget))
        {
            widget = null;
            var widgets = Owner is TextPopup p ? new List<Widget> { p.Log } : Owner is Screen sc ? sc.Widgets : new();
            var views = widgets.Where(w => w.Visible && Scrollable(w)).ToList();
            if (views.Count > 0) widget = views.OrderByDescending(w => w.Rect.W * w.Rect.H).First();
        }
        if (widget == null) return false;
        ScrollWidget(widget, delta);
        return true;
    }

    static bool Scrollable(Widget? w) => w is IListView or LogView or IPagedGrid;

    public static void ScrollWidget(Widget w, int delta)
    {
        switch (w)
        {
            case IPagedGrid g: g.Turn(delta); break;
            case PagedLogView pl: pl.Turn(delta); break;
            case IListView lv:
                int step = Math.Max(lv.RowHeight, w.Rect.H - lv.RowHeight);
                lv.Offset = Math.Min(Math.Max(0, lv.Offset + delta * step), lv.MaxOffset());
                break;
            case LogView l:
                l.Top = Math.Min(Math.Max(0, l.Top + delta * Math.Max(1, l.Rows - 1)), l.MaxTop());
                l.Follow = l.Top >= l.MaxTop();
                break;
        }
    }

    public void Draw()
    {
        if (!Visible) return;
        var cur = Current();
        if (cur == null) return;
        var r = cur.Rect.Inflate(4, 4);
        Ui.C.Rect(T.BLACK, r.Inflate(4, 4), 2, 11);
        Ui.C.Rect(T.WHITE, r, 3, 9);
    }
}
