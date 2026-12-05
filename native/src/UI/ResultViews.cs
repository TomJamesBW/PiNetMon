using System.Text.Json;
using PiNetMon.Gfx;
using PiNetMon.Screens;

namespace PiNetMon.UI;

public sealed record Card(string Title, string Value = "", string Detail = "", Rgb? Colour = null, double? Fraction = null,
    Action? Action = null, IList<(string Label, Rgb Colour)>? Stages = null, IList<string>? Nodes = null,
    string? Expected = null, string? Evidence = null)
{
    public Rgb Col => Colour ?? T.ACCENT;
    public string Signature => $"{Title}\u0001{Value}\u0001{Detail}\u0001{Col.Css}\u0001{Fraction}\u0001{(Stages == null ? "" : string.Join(",", Stages.Select(s => s.Label + s.Colour.Css)))}\u0001{(Nodes == null ? "" : string.Join(",", Nodes))}";
}

/// <summary>
/// Shared presentation-only Cards/RAW switch for tool screens. Switching never starts a network job.
/// The screen supplies its cards and RAW text through <see cref="Data"/>.
/// </summary>
public sealed class ResultViews
{
    readonly Screen s;
    public readonly string Kind;
    public bool RawView;
    public Widget Source;
    public Button BView;
    public PagedGrid<Card> Graph;
    public PagedLogView Raw;
    string? cardSnap, rawSnap;
    double refreshAt;
    public Func<(List<Card> Cards, string Raw)> Data;
    public Func<int> PacketVersion = () => -1;
    int packetVersion = -1;
    public Action? OnRawShown;
    public bool Native;   // netscan / wifi keep their own list in Cards view

    public ResultViews(Screen screen, string kind, Widget source, Func<(List<Card>, string)> data, Button? viewButton = null, R? viewRect = null)
    {
        s = screen; Kind = kind; Source = source; Data = data;
        Native = kind is "netscan" or "wifi";
        var r = source.Rect;
        if (viewButton != null)
        {
            BView = viewButton;
            BView.OnTap = Toggle;
        }
        else if (viewRect is R vr)
        {
            BView = s.Add(new Button(vr, "", Toggle, "chip", fontSize: 12));
            r = new R(r.X, r.Y + 4, r.W, r.H - 4);
        }
        else
        {
            BView = s.Add(new Button(new R(r.X, r.Y, r.W, 28), "", Toggle, "chip", fontSize: 13));
            r = new R(r.X, r.Y + 32, r.W, r.H - 32);
        }
        source.Rect = r;
        if (source is LogView lv) { lv.Layout(); lv.Top = Math.Min(lv.Top, lv.MaxTop()); }
        Graph = s.Add(new PagedGrid<Card>(r, RenderCard, Open, s.Portrait ? 1 : 2));
        Raw = s.Add(new PagedLogView(r, 11, 2) { MaxLines = 200000, Follow = false });
        Apply();
        Refresh();
    }

    void Apply()
    {
        Source.Visible = Native && !RawView;
        Graph.Visible = !Native && !RawView;
        Raw.Visible = RawView;
        BView.Segments = (new[] { "Cards", "Raw" }, RawView ? 1 : 0);
    }

    public void Toggle()
    {
        RawView = !RawView;
        Apply();
        if (RawView) OnRawShown?.Invoke();
        Refresh();
        s.App.Dirty = true;
    }

    void Open(Card c)
    {
        if (c.Action != null) c.Action();
        else s.App.Push(new ResultDetailScreen(s.App, c));
    }

    /// <summary>Call from the screen's Update(); returns true when the views changed.</summary>
    public bool Tick()
    {
        double now = App.Now();
        int pv = PacketVersion();
        if (now >= refreshAt || pv != packetVersion)
        {
            refreshAt = now + 0.2;
            packetVersion = pv;
            return Refresh();
        }
        return false;
    }

    public bool Refresh()
    {
        if (Native && !RawView) return false;
        var (cards, raw) = Data();
        var sig = string.Join("\n", cards.Select(c => c.Signature));
        bool changed = sig != cardSnap;
        if (changed) { Graph.SetItems(cards); cardSnap = sig; }
        if (RawView && raw != rawSnap)
        {
            Raw.SetLines(raw.Split('\n').Select(l => (l, (Rgb?)T.FG)));
            rawSnap = raw;
            changed = true;
        }
        return changed;
    }

    public static void RenderCard(R r, Card item, bool pressed)
    {
        var c = Ui.C;
        var colour = item.Col;
        var verdict = T.StatusKind(colour);
        c.Card(r, 8, pressed ? T.PANEL2 : T.PANEL);
        c.Rect(colour, new R(r.X + 5, r.Y + 8, 3, r.H - 16), 0, 1.5);
        int titleW = r.W - 22 - (verdict != null ? 18 : 0);
        Ui.Text(Ui.NiceTitle(item.Title), r.X + 14, r.Y + 4, 10, T.DIM, maxW: titleW);
        if (verdict != null)
            Icons.Draw(c, verdict == "pass" ? "check" : verdict == "fail" ? "cross" : "warn", r.Right - 21, r.Y + 5, 14, 14, colour, 2.6);
        var valueColour = verdict != null ? colour : T.FG;
        int contentBottom = r.Y + 22 + T.Font(15, true).Height;
        if (item.Nodes is { Count: > 0 } nodes)
        {
            int width = (r.W - 52) / 2;
            var left = new R(r.X + 13, r.Y + 21, width, 20);
            var right = new R(r.Right - 10 - width, r.Y + 21, width, 20);
            c.Line(colour, left.Right, left.CenterY, right.X, right.CenterY, 2);
            contentBottom = left.Bottom;
            var boxes = new[] { left, right };
            for (int i = 0; i < Math.Min(2, nodes.Count); i++)
            {
                c.Rect(T.PANEL2, boxes[i], 0, 5);
                Ui.Text(nodes[i], boxes[i].CenterX, boxes[i].CenterY, 11, T.FG, true, anchor: Anchor.Center, maxW: boxes[i].W - 8);
            }
        }
        else if (item.Stages is { Count: > 0 } stages)
        {
            int gap = 6, width = (r.W - 20 - gap) / 2;
            contentBottom = r.Y + 22;
            for (int i = 0; i < stages.Count; i++)
            {
                var (label, col) = stages[i];
                var box = new R(r.X + 10 + (i % 2) * (width + gap), r.Y + 22 + (i / 2) * 21, width, 18);
                bool done = !T.Same(col, T.DIM) && !T.Same(col, T.FAINT);
                c.Rect(done ? T.Tint(col, .25) : T.PANEL2, box, 0, 5);
                Ui.Text(label, box.CenterX, box.CenterY, 10, done ? col : T.DIM, true, anchor: Anchor.Center, maxW: box.W - 6);
                contentBottom = Math.Max(contentBottom, box.Bottom);
            }
        }
        else Ui.Text(item.Value, r.X + 14, r.Y + 20, 15, valueColour, true, maxW: r.W - 24);
        if (r.Bottom - 20 >= contentBottom + 2) Ui.Text(item.Detail, r.X + 14, r.Bottom - 21, 10, T.DIM, maxW: r.W - 24);
        if (item.Fraction is double frac && double.IsFinite(frac))
        {
            var track = new R(r.X + 14, r.Bottom - 7, r.W - 26, 3);
            c.Rect(T.PANEL2, track, 0, 1.5);
            c.Rect(colour, new R(track.X, track.Y, (int)(track.W * Math.Clamp(frac, 0, 1)), 3), 0, 1.5);
        }
    }

    // ---- helpers shared by screens' Data() ----------------------------------------------
    public static List<Card> Alerts(IEnumerable<(string Text, Rgb? Colour)> lines) =>
        lines.Where(l => l.Text != "" && l.Colour is Rgb c && (T.Same(c, T.BAD) || T.Same(c, T.WARN)))
             .Select(l => new Card("Notice", l.Text, "See RAW for full details", l.Colour)).TakeLast(6).ToList();

    public static List<Card> Details(IEnumerable<(string Text, Rgb? Colour)> lines) =>
        lines.Where(l => l.Text != "").Select(l => new Card("DETAILS", l.Text, Colour: l.Colour ?? T.DIM)).TakeLast(12).ToList();

    static readonly JsonSerializerOptions Pretty = new() { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    public static string Dump(string label, object? value)
    {
        string body;
        try { body = JsonSerializer.Serialize(value, Pretty); } catch (Exception e) { body = $"<{e.Message}>"; }
        return label + "\n" + body;
    }

    public static string Metric(double? v, string unit = "") => v is null ? "Not reported" : $"{v.Value:0.00} {unit}".Trim();
}
