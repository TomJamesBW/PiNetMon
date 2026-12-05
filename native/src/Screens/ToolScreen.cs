using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Shared target-field + start/stop + log layout (port of ping.ToolScreen).</summary>
public abstract class ToolScreen : Screen
{
    protected virtual string? CfgKey => null;
    protected string GoLabel = "▶ Start";
    protected string Target = "";
    protected Button BtnTarget = null!, BtnGo = null!;
    protected N.JobBase? Job;
    protected int Idx;
    bool? wasRunning;
    protected LogView Log = null!;
    protected ResultViews? RV;

    protected ToolScreen(App app) : base(app) { }

    protected int MakeTargetRow(int y, string? labelGo = null)
    {
        if (labelGo != null) GoLabel = labelGo;
        int bw = 92;
        Target = CfgKey != null ? Cfg.Str(CfgKey) : "";
        BtnTarget = Add(new Button(new R(M, y, W - 3 * M - bw, 38), Target, EditTarget, "field", fontSize: 16, align: "left"));
        BtnGo = Add(new Button(new R(W - M - bw, y, bw, 38), GoLabel, Toggle, "primary", fontSize: 16));
        return y + 38 + M;
    }

    protected (List<Button> Chips, int Y) MakeChips(int y, IList<(string Label, Action Cb)> specs, int h = 30)
    {
        int n = specs.Count;
        double w = (W - M * (n + 1)) / (double)n;
        var outp = new List<Button>();
        for (int i = 0; i < n; i++)
            outp.Add(Add(new Button(new R((int)(M + i * (w + M)), y, (int)w, h), specs[i].Label, specs[i].Cb, "chip", fontSize: 13)));
        return (outp, y + h + M);
    }

    protected virtual void EditTarget() => Keyboard(Title + " target", Target, SetTarget);

    protected virtual void SetTarget(string v)
    {
        Target = v;
        BtnTarget.Label = v;
        if (CfgKey != null) Cfg.Set(CfgKey, v);
    }

    /// <summary>Set the target from another screen (call after pushing).</summary>
    public void Preset(string v) { EnsureBuilt(); SetTarget(v); }
    /// <summary>Start the test from another screen.</summary>
    public void Go() { if (!IsRunning) Start(); }
    public string GoButtonLabel => BtnGo.Label;

    public bool IsRunning => Job != null && Job.Running;

    protected virtual void Toggle()
    {
        if (IsRunning) Job!.Stop();
        else Start();
    }

    protected abstract void Start();

    public override void OnExit() { if (IsRunning) Job!.Stop(); }

    /// <summary>Move new job lines into the log. Returns true if anything changed.</summary>
    protected bool PumpJob(Func<string, Rgb?>? colorFn = null)
    {
        if (Job == null) return false;
        bool changed = false;
        var fresh = Job.Lines.From(Idx);
        if (fresh.Count > 0)
        {
            Idx += fresh.Count;
            foreach (var (t, c) in fresh)
            {
                OnLine(t);
                Log.Append(t, c ?? colorFn?.Invoke(t));
            }
            changed = true;
        }
        bool run = Job.Running;
        if (run != wasRunning)
        {
            wasRunning = run;
            BtnGo.Label = run ? "■ Stop" : GoLabel;
            BtnGo.Style = run ? "stop" : "primary";
            if (!run) OnFinish();
            changed = true;
        }
        return changed;
    }

    protected void Begin(N.JobBase job, string header)
    {
        Job = job;
        Idx = 0;
        wasRunning = null;
        Log.Clear();
        Log.Append(header, T.DIM);
    }

    protected virtual void OnLine(string t) { }
    protected virtual void OnFinish() { }
    protected virtual Rgb? Color(string t) => null;

    public override bool Update()
    {
        bool changed = PumpJob(Color);
        if (RV != null) changed = RV.Tick() || changed;
        return changed;
    }

    protected List<(string Text, Rgb? Colour)> SourceLines() => Log.Src.ToList();

    /// <summary>Default card data: alerts, else the latest log lines.</summary>
    protected (List<Card>, string) DefaultData(List<Card>? cards = null, string? raw = null)
    {
        cards ??= new();
        var src = SourceLines();
        raw ??= string.Join("\n", src.Select(l => l.Text));
        cards.AddRange(ResultViews.Alerts(src));
        if (cards.Count == 0) cards = ResultViews.Details(src);
        return (cards, raw);
    }
}
