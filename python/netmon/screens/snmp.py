"""Discover > SNMP: system, interfaces and which switch port a device is on."""
from .. import theme as T
from ..tools import snmp as S
from .. import netutil as N
from ..widgets import LogView
from .ping import ToolScreen
from .resultviews import ResultViews


class SnmpScreen(ResultViews, ToolScreen):
    title = 'SNMP'
    cfg_key = 'snmp_target'
    result_kind = 'diagnostics'
    intro = ('Reads a switch or device over SNMP v1/v2c (read-only): name, model, uptime and '
             'interfaces, then finds which port a device is on from the MAC tables. Find is blank '
             'for this Pi, or a MAC or IP. Cisco IOS per-VLAN tables are searched too. v3 is not supported.')

    def build(self):
        self.job = None
        self.idx = 0
        self._was_running = None
        y = self.make_target_row(self.hdr + self.m)
        self.chips, y = self.make_chips(y, [('', self.edit_community), ('', self.edit_find)])
        self.log = self.add(LogView((self.m, y, self.W - 2 * self.m, self.H - y - self.m)))
        self.log.append(self.intro, T.HEAD)
        self._labels()

    def _labels(self):
        if not self.target:
            self.btn_target.label = 'Gateway (tap for a switch IP)'
        c = self.cfg.get('snmp_community') or 'public'
        shown = c if c == 'public' else c[:2] + '•' * min(6, max(1, len(c) - 2))
        self.chips[0].label = f'Community: {shown}'
        f = self.cfg.get('snmp_find') or ''
        self.chips[1].label = f'Find: {f}' if f else 'Find: this Pi'

    def set_target(self, value):
        super().set_target(value)
        self._labels()

    def edit_target(self):
        self.keyboard('SNMP device (blank = gateway)', self.target, self.set_target, allow_empty=True)

    def edit_community(self):
        def done(v):
            self.cfg.set('snmp_community', v.strip() or 'public')
            self._labels()
        self.keyboard('SNMP community (read-only)', self.cfg.get('snmp_community') or 'public', done,
                      allow_empty=True, secret=True)

    def edit_find(self):
        def done(v):
            self.cfg.set('snmp_find', v.strip())
            self._labels()
        self.keyboard('Find MAC or IP (blank = this Pi)', self.cfg.get('snmp_find') or '', done, allow_empty=True)

    def start(self):
        iface = self.iface
        self.begin(N.ThreadJob(S.run, iface, self.target.strip(), self.cfg.get('snmp_community') or 'public',
                               self.cfg.get('snmp_find') or ''), f'SNMP via {iface}')
