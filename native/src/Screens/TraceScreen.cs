using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Screens;

public sealed class TraceScreen : ToolScreen
{
    static readonly string[] Protos = { "ICMP", "UDP", "TCP" };
    static readonly Regex MsRe = new(@"([\d.]+) ms");
    protected override string? CfgKey => "trace_target";
    int protoI;
    bool names;
    Button btnProto = null!, btnNames = null!;

    public TraceScreen(App app) : base(app) { Title = "Traceroute"; }

    protected override void Build()
    {
        int y = MakeTargetRow(Hdr + M);
        var (chips, y2) = MakeChips(y, new (string, Action)[]
        {
            ("Proto ICMP", CycleProto), ("Names off", ToggleNames), ("GW", () => SetTarget("gateway")), ("1.1.1.1", () => SetTarget("1.1.1.1")),
        });
        btnProto = chips[0]; btnNames = chips[1];
        Log = Add(new LogView(new R(M, y2, W - 2 * M, H - y2 - M)));
        Log.Append("Tap ▶ Start. ICMP mode works through most firewalls.", T.DIM);
    }

    void CycleProto() { protoI = (protoI + 1) % Protos.Length; btnProto.Label = "Proto " + Protos[protoI]; }
    void ToggleNames() { names = !names; btnNames.Label = names ? "Names on" : "Names off"; }

    protected override void Start()
    {
        var tgt = N.ResolveAlias(Target, Iface);
        List<string> cmd;
        if (N.Have("traceroute"))
        {
            cmd = new() { "traceroute", "-w", "2", "-q", "3", "-m", "30" };
            if (N.Link(Iface).Exists) { cmd.Add("-i"); cmd.Add(Iface); }
            if (Protos[protoI] == "ICMP") cmd.Add("-I");
            else if (Protos[protoI] == "TCP") cmd.Add("-T");
            if (!names) cmd.Add("-n");
            cmd.Add(tgt);
        }
        else
        {
            cmd = new() { "tracepath" };
            if (!names) cmd.Add("-n");
            cmd.Add(tgt);
        }
        Begin(new N.Job(N.LineBuf(cmd)), "$ " + string.Join(' ', cmd));
    }

    protected override Rgb? Color(string t)
    {
        if (t.StartsWith("traceroute") || t.StartsWith("$")) return T.HEAD;
        if (t.Trim().EndsWith("* * *")) return T.BAD;
        var ms = MsRe.Matches(t).Select(m => N.ParseD(m.Groups[1].Value) ?? 0).ToList();
        if (ms.Count > 0) { var v = ms.Min(); return v < 30 ? T.GOOD : v < 120 ? T.FG : T.WARN; }
        if (t.Contains('!')) return T.BAD;
        return null;
    }
}
