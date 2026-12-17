"""Field tools with shared controls and Graphical/RAW evidence views."""
from .. import netutil as N, theme as T
from ..tools import diagnostics as D
from ..widgets import LogView
from .ping import ToolScreen
from .resultviews import ResultViews


class DiagnosticScreen(ResultViews, ToolScreen):
    result_kind = 'diagnostics'
    kind = ''
    intro = ''

    def build(self):
        self.job = None
        self.idx = 0
        self._was_running = None
        y = self.make_target_row(self.hdr + self.m)
        self.log = self.add(LogView((self.m, y, self.W - 2 * self.m, self.H - y - self.m)))
        self.log.append(self.intro, T.HEAD)
        self._blank_label()

    def _blank_label(self):
        if self.optional_target and not self.target and self.blank_label:
            self.btn_target.label = self.blank_label

    def set_target(self, value):
        super().set_target(value)
        self._blank_label()

    optional_target = False        # blank target allowed (the tool picks sensible defaults)
    blank_label = ''

    def edit_target(self):
        self.keyboard(self.title + ' target', self.target, self.set_target,
                      allow_empty=self.kind == 'duplicate' or self.optional_target)

    def start(self):
        target = self.target.strip()
        iface = self.iface
        self.begin(N.ThreadJob(D.run, self.kind, iface, target), f'{self.title} via {iface}')


class MtuScreen(DiagnosticScreen):
    title = 'MTU / Path MTU'
    cfg_key = 'mtu_target'
    kind = 'mtu'
    intro = 'IPv4 no-fragment probes up to the local MTU. Blocked/lost ICMP is inconclusive. Enter a host or gateway.'


class NtpScreen(DiagnosticScreen):
    title = 'NTP Check'
    cfg_key = 'ntp_target'
    kind = 'ntp'
    optional_target = True
    blank_label = 'Gateway, this Pi\'s servers & public (tap to add one)'
    intro = ('Queries the gateway, the time servers this Pi uses and public NTP (Cloudflare, '
             'pool.ntp.org, time.windows.com, Google) on UDP 123. Each server is compared with '
             'the others, so a wrong server stands out. Add a server (e.g. a domain controller) to include it.')


class NatScreen(DiagnosticScreen):
    title = 'NAT / STUN'
    cfg_key = 'nat_target'
    kind = 'nat'
    optional_target = True
    blank_label = 'Google & Cloudflare STUN (tap for your own)'
    intro = ('Asks several STUN servers which public address and port they see, all from one UDP '
             'socket. A port that changes per destination means symmetric NAT: Meraki AutoVPN '
             'calls this "Unfriendly", and Teams direct media must use relays.')


class M365Screen(DiagnosticScreen):
    title = '365 / Teams'
    cfg_key = 'm365_tenant'
    kind = 'm365'
    optional_target = True
    blank_label = 'Core services (tap to add tenant, e.g. contoso)'
    intro = ('DNS, TCP and TLS to Entra sign-in, Exchange, Teams, the 365 portal and Graph, plus '
             'SharePoint/OneDrive for your tenant. Flags TLS inspection and slow paths, then tests '
             'Teams media to the transport relay on UDP 3478-3481 and TCP 443.')


class MerakiScreen(DiagnosticScreen):
    title = 'Meraki Cloud'
    cfg_key = 'meraki_target'
    kind = 'meraki'
    optional_target = True
    blank_label = 'Dashboard & backup ports (tap for a cloud IP)'
    intro = ('Checks what Meraki devices on this port need: DNS and TLS to the dashboard and API, '
             'backup cloud ports TCP 80/443/7734/7752, NTP to pool.ntp.org and the NAT type '
             'AutoVPN will see. For an exact port test, enter a cloud address from Help > Firewall info.')


class ProxyScreen(DiagnosticScreen):
    title = 'Proxy / Captive'
    cfg_key = 'proxy_target'
    kind = 'proxy'
    optional_target = True
    blank_label = 'Well-known sites (tap to add one)'
    intro = ('Looks for anything between this port and the internet: captive-portal redirects, '
             'proxy headers, HTTP leaving by a different address, WPAD, and TLS inspection '
             '(certificates re-signed by a firewall). Add a site users report problems with.')


class EgressScreen(DiagnosticScreen):
    title = 'Egress Ports'
    cfg_key = 'egress_target'
    kind = 'egress'
    optional_target = True
    blank_label = '25 common ports to portquiz.net (tap to change)'
    intro = ('Tries outbound TCP ports to portquiz.net, which answers on every port, so a failure '
             'means something on the way blocked it. Enter ports (22,443,8000-8010), or a host '
             'and ports for your own server (vpn.example.com 443,1194). TCP only; up to 128 ports.')


class DuplicateScreen(DiagnosticScreen):
    title = 'Duplicate IP'
    cfg_key = 'duplicate_target'
    kind = 'duplicate'
    intro = 'ARP probes on the selected local subnet. Blank target checks this Pi\'s IPv4. Proxy ARP may resemble a conflict; silence does not prove an address is free.'

    def build(self):
        super().build()
        if not self.target:
            self.btn_target.label = 'This Pi IPv4 (tap to change)'

    def set_target(self, value):
        super().set_target(value)
        if not value:
            self.btn_target.label = 'This Pi IPv4 (tap to change)'


class ConnectivityScreen(DiagnosticScreen):
    title = 'Connectivity'
    cfg_key = 'connectivity_target'
    kind = 'connectivity'
    intro = 'IPv4 checks: gateway ICMP, DNS, TCP 443, then HTTPS with certificate verification, and finally the public IP and ISP this link reaches the internet through. Enter a hostname only. HTTP error statuses still show a working HTTPS connection.'
