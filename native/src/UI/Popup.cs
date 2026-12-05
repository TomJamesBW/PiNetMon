using PiNetMon.Gfx;
using PiNetMon.Platform;

namespace PiNetMon.UI;

/// <summary>Full-text overlay for any shortened text; background work keeps running.</summary>
public sealed class TextPopup
{
    readonly App app;
    readonly Action? action;
    readonly Screen? source;
    public R Rect;
    public PagedLogView Log;
    public Button Close;
    public Button? Open;
    Widget? captured;
    public object? FocusKey;
    public R? FocusRect;

    public static Action? Activation(Widget? w, int x, int y) => w switch
    {
        Button b => b.Enabled ? b.OnTap : null,
        IListView lv => lv.ActivateAt(y),
        IPagedGrid g => g.ActivateAt(x, y),
        _ => null,
    };

    public TextPopup(App app, string value, Action? action = null, Screen? source = null)
    {
        this.app = app; this.action = action; this.source = source;
        int margin = app.W > app.H ? 18 : 12;
        var r = new R(margin, 24, app.W - 2 * margin, app.H - 48);
        Log = new PagedLogView(new R(r.X + 12, r.Y + 42, r.W - 24, r.H - 98), 13) { Follow = false };
        Log.Append(value, T.FG);
        int height = Math.Min(app.H - 48, Math.Max(178, Log.Wrapped.Count * Log.Lh + 135));
        Rect = r = new R(margin, (app.H - height) / 2, app.W - 2 * margin, height);
        Log = new PagedLogView(new R(r.X + 12, r.Y + 42, r.W - 24, r.H - 98), 13) { Follow = false };
        Log.Append(value, T.FG);
        int width = action != null ? (r.W - 32) / 2 : r.W - 24;
        Close = new Button(new R(r.X + 12, r.Bottom - 44, width, 32), "Close", Dismiss, "primary", fontSize: 13);
        if (action != null) Open = new Button(new R(r.Right - width - 12, r.Bottom - 44, width, 32), "Open item", Proceed, "normal", fontSize: 13);
    }

    public void Dismiss() { app.Popup = null; app.Dirty = true; }

    void Proceed()
    {
        Dismiss();
        if (action != null && app.Stack.Count > 0 && app.Top == source) action();
    }

    public void Draw()
    {
        var c = Ui.C;
        c.Rect(Rgb.Of(0, 0, 0, 175 / 255.0), new R(0, 0, app.W, app.H));
        c.Card(Rect, 12, T.PANEL, T.BORDER);
        Ui.Text("Full text", Rect.X + 12, Rect.Y + 12, 15, T.FG, true);
        Log.Draw(); Close.Draw(); Open?.Draw();
    }

    public void Touch(Ev ev)
    {
        var kind = ev.Kind == "down" ? TK.Down : ev.Kind == "move" ? TK.Move : TK.Up;
        var widgets = new List<Widget> { Close };
        if (Open != null) widgets.Add(Open);
        widgets.Add(Log);
        if (kind == TK.Down) captured = widgets.FirstOrDefault(w => w.Touch(kind, ev.X, ev.Y));
        else if (captured != null)
        {
            captured.Touch(kind, ev.X, ev.Y);
            if (kind == TK.Up) captured = null;
        }
    }

    public List<Focus.Target> Targets()
    {
        var outp = new List<Focus.Target>();
        foreach (var b in new[] { Close, Open })
            if (b != null && b.Enabled) { var bb = b; outp.Add(new Focus.Target(("popup", b.Label), b.Rect, () => bb.OnTap?.Invoke(), b)); }
        if (Log.MaxTop() > 0)
            foreach (var b in new[] { Log.Prev, Log.Next })
                if (b.Enabled) { var bb = b; outp.Add(new Focus.Target(("page", b.Label), b.Rect, () => bb.OnTap?.Invoke(), Log)); }
        return outp;
    }
}
