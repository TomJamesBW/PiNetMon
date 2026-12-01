"""Field tools with shared controls and Graphical/RAW evidence views."""
from .. import netutil as N, theme as T
from ..theme import P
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

    def edit_target(self):
        self.keyboard(self.title + ' target', self.target, self.set_target,
                      allow_empty=self.kind == 'duplicate')

    def start(self):
        target = self.target.strip()
        iface = self.iface
        self.begin(N.ThreadJob(D.run, self.kind, iface, target), f'{self.title} via {iface}')


class MtuScreen(DiagnosticScreen):
    title = 'MTU / Path MTU'
    cfg_key = 'mtu_target'
    kind = 'mtu'
    intro = 'IPv4 no-fragment probes up to the local MTU. Blocked/lost ICMP is inconclusive. Enter a host or gateway.'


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
