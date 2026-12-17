using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Discover > SNMP: system, interfaces and which switch port a device is on (screens/snmp.py).</summary>
public sealed class SnmpScreen : ToolScreen
{
    protected override string? CfgKey => "snmp_target";
    const string Intro = "Reads a switch or device over SNMP v1/v2c (read-only): name, model, uptime and interfaces, then finds which port a device is on from the MAC tables. Find is blank for this Pi, or a MAC or IP. Cisco IOS per-VLAN tables are searched too. v3 is not supported.";
    List<Button> chips = new();

    public SnmpScreen(App app) : base(app) { Title = "SNMP"; }

    public IReadOnlyList<string> ChipLabels => chips.Select(c => c.Label).ToList();

    protected override void Build()
    {
        int y = MakeTargetRow(Hdr + M);
        (chips, y) = MakeChips(y, new (string, Action)[] { ("", EditCommunity), ("", EditFind) });
        Log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M)));
        Log.Append(Intro, T.HEAD);
        Labels();
        RV = new ResultViews(this, "diagnostics", Log, Data);
    }

    string Community => Cfg.Str("snmp_community") is { Length: > 0 } c ? c : "public";

    void Labels()
    {
        if (Target == "") BtnTarget.Label = "Gateway (tap for a switch IP)";
        var c = Community;
        var shown = c == "public" ? c : c[..Math.Min(2, c.Length)] + new string('•', Math.Clamp(c.Length - 2, 1, 6));
        chips[0].Label = $"Community: {shown}";
        var f = Cfg.Str("snmp_find");
        chips[1].Label = f != "" ? $"Find: {f}" : "Find: this Pi";
    }

    protected override void SetTarget(string v) { base.SetTarget(v); Labels(); }

    protected override void EditTarget() => Keyboard("SNMP device (blank = gateway)", Target, SetTarget, allowEmpty: true);

    void EditCommunity() => Keyboard("SNMP community (read-only)", Community, v => { Cfg.Set("snmp_community", v.Trim() != "" ? v.Trim() : "public"); Labels(); }, allowEmpty: true, secret: true);

    void EditFind() => Keyboard("Find MAC or IP (blank = this Pi)", Cfg.Str("snmp_find"), v => { Cfg.Set("snmp_find", v.Trim()); Labels(); }, allowEmpty: true);

    protected override void Start()
    {
        var iface = Iface;
        string target = Target.Trim(), community = Community, find = Cfg.Str("snmp_find");
        Begin(new DiagJob(j => Snmp.Run(j, iface, target, community, find)), $"SNMP via {iface}");
    }

    (List<Card>, string) Data()
    {
        var cards = (Job as DiagJob)?.Results ?? new List<Card>();
        if (cards.Count == 0) cards = new List<Card> { new("Ready", Title, "Start a test; see RAW for usage notes", T.HEAD) };
        return DefaultData(cards);
    }
}
