using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Screens;

/// <summary>Field tools with shared controls and Cards/RAW evidence views.</summary>
public abstract class DiagnosticScreen : ToolScreen
{
    protected abstract string Kind { get; }
    protected abstract string Intro { get; }
    protected virtual bool OptionalTarget => false;
    protected virtual string BlankLabel => "";

    protected DiagnosticScreen(App app) : base(app) { }

    protected override void Build()
    {
        int y = MakeTargetRow(Hdr + M);
        Log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M)));
        Log.Append(Intro, T.HEAD);
        BlankLabelApply();
        RV = new ResultViews(this, "diagnostics", Log, Data);
    }

    protected virtual void BlankLabelApply()
    {
        if (OptionalTarget && Target == "" && BlankLabel != "") BtnTarget.Label = BlankLabel;
    }

    protected override void SetTarget(string v) { base.SetTarget(v); BlankLabelApply(); }

    protected override void EditTarget() => Keyboard(Title + " target", Target, SetTarget, allowEmpty: Kind == "duplicate" || OptionalTarget);

    protected override void Start()
    {
        var target = Target.Trim();
        var iface = Iface;
        var kind = Kind;
        Begin(new DiagJob(j => Diagnostics.Run(j, kind, iface, target)), $"{Title} via {iface}");
    }

    (List<Card>, string) Data()
    {
        var cards = (Job as DiagJob)?.Results ?? new List<Card>();
        if (cards.Count == 0) cards = new List<Card> { new("Ready", Title, "Start a test; see RAW for usage notes", T.HEAD) };
        return DefaultData(cards);
    }
}

public sealed class MtuScreen : DiagnosticScreen
{
    protected override string? CfgKey => "mtu_target";
    protected override string Kind => "mtu";
    protected override string Intro => "IPv4 no-fragment probes up to the local MTU. Blocked/lost ICMP is inconclusive. Enter a host or gateway.";
    public MtuScreen(App app) : base(app) { Title = "MTU / Path MTU"; }
}

public sealed class NtpScreen : DiagnosticScreen
{
    protected override string? CfgKey => "ntp_target";
    protected override string Kind => "ntp";
    protected override bool OptionalTarget => true;
    protected override string BlankLabel => "Gateway, this Pi's servers & public (tap to add one)";
    protected override string Intro => "Queries the gateway, the time servers this Pi uses and public NTP (Cloudflare, pool.ntp.org, time.windows.com, Google) on UDP 123. Each server is compared with the others, so a wrong server stands out. Add a server (e.g. a domain controller) to include it.";
    public NtpScreen(App app) : base(app) { Title = "NTP Check"; }
}

public sealed class NatScreen : DiagnosticScreen
{
    protected override string? CfgKey => "nat_target";
    protected override string Kind => "nat";
    protected override bool OptionalTarget => true;
    protected override string BlankLabel => "Google & Cloudflare STUN (tap for your own)";
    protected override string Intro => "Asks several STUN servers which public address and port they see, all from one UDP socket. A port that changes per destination means symmetric NAT: Meraki AutoVPN calls this \"Unfriendly\", and Teams direct media must use relays.";
    public NatScreen(App app) : base(app) { Title = "NAT / STUN"; }
}

public sealed class M365Screen : DiagnosticScreen
{
    protected override string? CfgKey => "m365_tenant";
    protected override string Kind => "m365";
    protected override bool OptionalTarget => true;
    protected override string BlankLabel => "Core services (tap to add tenant, e.g. contoso)";
    protected override string Intro => "DNS, TCP and TLS to Entra sign-in, Exchange, Teams, the 365 portal and Graph, plus SharePoint/OneDrive for your tenant. Flags TLS inspection and slow paths, then tests Teams media to the transport relay on UDP 3478-3481 and TCP 443.";
    public M365Screen(App app) : base(app) { Title = "365 / Teams"; }
}

public sealed class MerakiScreen : DiagnosticScreen
{
    protected override string? CfgKey => "meraki_target";
    protected override string Kind => "meraki";
    protected override bool OptionalTarget => true;
    protected override string BlankLabel => "Dashboard & backup ports (tap for a cloud IP)";
    protected override string Intro => "Checks what Meraki devices on this port need: DNS and TLS to the dashboard and API, backup cloud ports TCP 80/443/7734/7752, NTP to pool.ntp.org and the NAT type AutoVPN will see. For an exact port test, enter a cloud address from Help > Firewall info.";
    public MerakiScreen(App app) : base(app) { Title = "Meraki Cloud"; }
}

public sealed class ProxyScreen : DiagnosticScreen
{
    protected override string? CfgKey => "proxy_target";
    protected override string Kind => "proxy";
    protected override bool OptionalTarget => true;
    protected override string BlankLabel => "Well-known sites (tap to add one)";
    protected override string Intro => "Looks for anything between this port and the internet: captive-portal redirects, proxy headers, HTTP leaving by a different address, WPAD, and TLS inspection (certificates re-signed by a firewall). Add a site users report problems with.";
    public ProxyScreen(App app) : base(app) { Title = "Proxy / Captive"; }
}

public sealed class EgressScreen : DiagnosticScreen
{
    protected override string? CfgKey => "egress_target";
    protected override string Kind => "egress";
    protected override bool OptionalTarget => true;
    protected override string BlankLabel => "25 common ports to portquiz.net (tap to change)";
    protected override string Intro => "Tries outbound TCP ports to portquiz.net, which answers on every port, so a failure means something on the way blocked it. Enter ports (22,443,8000-8010), or a host and ports for your own server (vpn.example.com 443,1194). TCP only; up to 128 ports.";
    public EgressScreen(App app) : base(app) { Title = "Egress Ports"; }
}

public sealed class DuplicateScreen : DiagnosticScreen
{
    protected override string? CfgKey => "duplicate_target";
    protected override string Kind => "duplicate";
    protected override string Intro => "ARP probes on the selected local subnet. Blank target checks this Pi's IPv4. Proxy ARP may resemble a conflict; silence does not prove an address is free.";
    public DuplicateScreen(App app) : base(app) { Title = "Duplicate IP"; }
    protected override void BlankLabelApply() { if (Target == "") BtnTarget.Label = "This Pi IPv4 (tap to change)"; }
}

public sealed class ConnectivityScreen : DiagnosticScreen
{
    protected override string? CfgKey => "connectivity_target";
    protected override string Kind => "connectivity";
    protected override string Intro => "IPv4 checks: gateway ICMP, DNS, TCP 443, then HTTPS with certificate verification, and finally the public IP and ISP this link reaches the internet through. Enter a hostname only. HTTP error statuses still show a working HTTPS connection.";
    public ConnectivityScreen(App app) : base(app) { Title = "Connectivity"; }
}
