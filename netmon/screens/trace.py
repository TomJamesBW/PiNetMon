import re

from .. import netutil
from .. import theme as T
from ..theme import P
from ..widgets import LogView
from .ping import ToolScreen

PROTOS = ["ICMP", "UDP", "TCP"]
MS_RE = re.compile(r"([\d.]+) ms")


class TraceScreen(ToolScreen):
    title = "Traceroute"
    cfg_key = "trace_target"

    def build(self):
        self.job = None
        self.idx = 0
        self._was_running = None
        self.proto_i = 0
        self.names = False
        y = self.make_target_row(self.hdr + self.m)
        chips, y = self.make_chips(y, [("Proto ICMP", self.cycle_proto),
                                       ("Names off", self.toggle_names),
                                       ("GW", lambda: self.set_target("gateway")),
                                       ("1.1.1.1", lambda: self.set_target("1.1.1.1"))])
        self.btn_proto, self.btn_names = chips[0], chips[1]
        self.log = self.add(LogView((self.m, y, self.W - 2 * self.m, self.H - y - self.m)))
        self.log.append("Tap ▶ Start. ICMP mode works through most firewalls.", T.DIM)

    def cycle_proto(self):
        self.proto_i = (self.proto_i + 1) % len(PROTOS)
        self.btn_proto.label = "Proto " + PROTOS[self.proto_i]

    def toggle_names(self):
        self.names = not self.names
        self.btn_names.label = "Names on" if self.names else "Names off"

    def start(self):
        tgt = netutil.resolve_alias(self.target, self.iface)
        if netutil.have("traceroute"):
            cmd = ["traceroute", "-w", "2", "-q", "3", "-m", "30"]
            if netutil.link_info(self.iface).get("exists"):
                cmd += ["-i", self.iface]
            proto = PROTOS[self.proto_i]
            cmd += {"ICMP": ["-I"], "TCP": ["-T"], "UDP": []}[proto]
            if not self.names:
                cmd.append("-n")
            cmd.append(tgt)
        else:
            cmd = ["tracepath"] + ([] if self.names else ["-n"]) + [tgt]
        self.begin(netutil.Job(netutil.linebuf(cmd)), "$ " + " ".join(cmd))

    @staticmethod
    def color(t):
        if t.startswith("traceroute") or t.startswith("$"):
            return T.HEAD
        if t.strip().endswith("* * *"):
            return T.BAD
        ms = [float(v) for v in MS_RE.findall(t)]
        if ms:
            v = min(ms)
            return T.GOOD if v < 30 else (T.FG if v < 120 else T.WARN)
        if "!" in t:
            return T.BAD
        return None

    def update(self):
        return self.pump_job(self.color)
