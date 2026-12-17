import os
import time

from .. import netutil, supply
from .. import theme as T
from ..theme import P
from ..keys import keyboard_present
from ..widgets import Button, LogView
from .base import Screen


class SettingsScreen(Screen):
    title = "Settings"

    def build(self):
        m = P(6)
        profile = self.app.profile
        specs = [
            ("name", "Device name", self.edit_name),
            ("iface", "Interface", self.open_interfaces),
            ("country", "Wi-Fi country", self.cycle_country),
            ("bt", "Bluetooth adapter", self.cycle_bt),
            ("saver", "Screensaver", self.cycle_saver),
            ("iperf", "iperf3 server", self.edit_iperf),
            ("cal", "Calibrate touch", self.calibrate),
            ("rot", "Rotate screen", self.rotate),
            ("sys", "System info", self.sysinfo),
            ("power", "Battery", self.sysinfo),
            ("restart", "Restart app", self.restart),
            ("shell", "Console", self.open_console),
            ("reboot", "Reboot", lambda: self.confirm("reboot")),
            ("halt", "Shut down", lambda: self.confirm("halt")),
        ]
        # Capacitive, fixed-orientation hardware has nothing to calibrate or rotate;
        # it reports its supply state instead.
        hidden = set()
        if not profile.calibrate:
            hidden.add("cal")
        if not profile.rotate:
            hidden.add("rot")
        if not profile.supply_monitor:
            hidden.add("power")
        # The console needs something to type with: always on keyboard units (PocketTerm35),
        # elsewhere only while a keyboard is plugged in.
        if not (profile.keyboard or keyboard_present()):
            hidden.add("shell")
        specs = [spec for spec in specs if spec[0] not in hidden]
        cols = 2 if self.portrait else 3
        rows = (len(specs) + cols - 1) // cols
        top = self.hdr + m
        bw = (self.W - m * (cols + 1)) / cols
        bh = (self.H - top - m * rows) / rows
        self.btns = {}
        self.armed = {}
        for i, (key, label, fn) in enumerate(specs):
            c, r = i % cols, i // cols
            style = "danger" if key in ("reboot", "halt") else "normal"
            w = bw
            if i == len(specs) - 1:                     # last tile fills the rest of its row
                w = self.W - m - (m + c * (bw + m))
            self.btns[key] = self.add(Button((int(m + c * (bw + m)), int(top + r * (bh + m)),
                                              int(w), int(bh)), label, fn, style=style,
                                             sub=" ", font_size=15))
        self.refresh()

    def refresh(self):
        b = self.btns
        b["name"].sub = self.cfg.get("device_name") or "not set"
        b["iface"].sub = (f"Auto ({self.iface})" if self.cfg.get("interface") == "auto"
                          else self.iface)
        b["country"].sub = self.cfg.get("wifi_country")
        b["bt"].sub = self.bt_label()
        mins = self.cfg.get("screensaver_minutes") or 0
        b["saver"].sub = f"after {mins} min" if mins else "off"
        srv = self.cfg.get("iperf_server")
        b["iperf"].sub = f"{srv}:{self.cfg.get('iperf_port')}" if srv else "not set"
        if "cal" in b:
            b["cal"].sub = "saved" if self.cfg.get("calibration") else "not calibrated"
        if "rot" in b:
            rotation = self.cfg.get("rotation")
            b["rot"].sub = ("Portrait (auto)" if rotation == "portrait" else "Landscape (auto)"
                            if rotation == "landscape" else
                            f"{'Portrait' if self.portrait else 'Landscape'} · {rotation}°")
        if "power" in b:
            b["power"].sub = supply_summary(self.app.status.get("supply"))
        b["sys"].sub = "temp, power, versions"
        b["restart"].sub = "reload PiNetMon"
        if "shell" in b:
            b["shell"].sub = "bash · exit returns"
        for k in ("reboot", "halt"):
            armed = self.armed.get(k, 0) > time.time()
            b[k].sub = "tap again to confirm" if armed else ("restart Pi" if k == "reboot"
                                                             else "safe power-off")

    def on_resume(self):
        self.refresh()

    def update(self):
        before = {k: v for k, v in self.armed.items()}
        self.armed = {k: v for k, v in self.armed.items() if v > time.time()}
        if before != self.armed:
            self.refresh()
            return True
        return False

    COUNTRIES = ["GB", "IE", "ES", "PT", "FR", "DE", "NL", "BE", "IT", "US"]

    def cycle_country(self):
        cur = self.cfg.get("wifi_country")
        c = self.COUNTRIES
        nxt = c[(c.index(cur) + 1) % len(c)] if cur in c else c[0]
        self.cfg.set("wifi_country", nxt)
        netutil.sh(["iw", "reg", "set", nxt], 5)
        self.refresh()

    def cycle_saver(self):
        opts = [5, 10, 30, 0]
        cur = self.cfg.get("screensaver_minutes") or 0
        self.cfg.set("screensaver_minutes", opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else 5)
        self.refresh()

    def bt_label(self):
        from ..tools import bluetooth as B
        pref = self.cfg.get("bt_adapter")
        adapters = getattr(self, "_bt_cache", None)
        if adapters is None:
            adapters = self._bt_cache = B.list_adapters()
        chosen, _ = B.choose_adapter(adapters, pref)
        if not chosen:
            return "Auto (none found)" if pref == "auto" else pref
        return ("Auto: " if pref == "auto" else "") + B.adapter_label(chosen)

    def cycle_bt(self):
        from ..tools import bluetooth as B
        self._bt_cache = B.list_adapters()
        opts = ["auto"] + [a["address"] for a in self._bt_cache]
        cur = self.cfg.get("bt_adapter")
        self.cfg.set("bt_adapter", opts[(opts.index(cur) + 1) % len(opts)] if cur in opts else "auto")
        self.refresh()

    def edit_name(self):
        def done(value):
            self.cfg.set("device_name", " ".join(value.split())[:80])
            self.refresh()
        self.keyboard("Device name (blank = default)", self.cfg.get("device_name"),
                      done, allow_empty=True)

    def edit_iperf(self):
        def done(v):
            if v.count(":") == 1 and v.split(":")[1].isdigit():
                v, port = v.split(":")
                self.cfg.set("iperf_port", int(port))
            self.cfg.set("iperf_server", v)
            self.refresh()
        self.keyboard("iperf3 server (host[:port])", self.cfg.get("iperf_server"), done)

    def calibrate(self):
        from .calibrate import CalibrateScreen
        self.app.push(CalibrateScreen(self.app))

    def rotate(self):
        from .rotate import RotateScreen
        self.app.push(RotateScreen(self.app))

    def restart(self):
        self.app.quit(3)

    def open_console(self):
        from .power import PowerScreen
        self.app.push(PowerScreen(self.app, "shell"))

    def sysinfo(self):
        self.app.push(SystemScreen(self.app))

    def confirm(self, what):
        if self.armed.get(what, 0) > time.time():
            from .power import PowerScreen
            self.app.push(PowerScreen(self.app, what))
        else:
            self.armed[what] = time.time() + 3
            self.refresh()


def supply_summary(state):
    """One line for the supply state; the PocketTerm35 battery has LEDs, not a gauge."""
    if not state:
        return "not reported"
    if state.get("now"):
        return "low - charge the battery"
    if state.get("seen"):
        return "OK · was low earlier"
    return "OK · see the battery LEDs"


THROTTLE_BITS = {0: "under-voltage NOW", 1: "freq capped NOW", 2: "throttled NOW",
                 3: "soft temp limit NOW", 16: "under-voltage occurred",
                 17: "freq capping occurred", 18: "throttling occurred",
                 19: "soft temp limit occurred"}


class SystemScreen(Screen):
    title = "System"

    def build(self):
        m = self.m
        self.log = self.add(LogView((m, self.hdr + m, self.W - 2 * m, self.H - self.hdr - 2 * m),
                                    size=12, cont_indent=14))
        self.next = 0

    def update(self):
        if time.time() < self.next:
            return False
        self.next = time.time() + 3
        self.log.set_lines(self.collect())
        return True

    def collect(self):
        from .. import __version__
        L = []
        kv = lambda k, v, c=None: L.append((f"{k:<13} {v}", c))
        os_name = "?"
        for line in netutil.readf("/etc/os-release").splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip('"')
        kv("Hostname", os.uname().nodename)
        kv("Model", netutil.readf("/proc/device-tree/model").rstrip("\0") or "?")
        kv("OS", os_name)
        kv("Kernel", os.uname().release)
        up = float(netutil.readf("/proc/uptime", "0").split()[0] or 0)
        kv("Uptime", f"{int(up // 86400)}d {int(up % 86400 // 3600)}h {int(up % 3600 // 60)}m")
        try:
            t = int(netutil.readf("/sys/class/thermal/thermal_zone0/temp")) / 1000
            kv("CPU temp", f"{t:.1f} °C", T.WARN if t > 70 else None)
        except ValueError:
            pass
        load = netutil.readf("/proc/loadavg").split()[:3]
        kv("Load", " ".join(load))
        mem = {}
        for line in netutil.readf("/proc/meminfo").splitlines():
            k, _, v = line.partition(":")
            mem[k] = int(v.split()[0]) if v.split() else 0
        if mem.get("MemTotal"):
            kv("Memory", f"{(mem['MemTotal'] - mem.get('MemAvailable', 0)) // 1024} / "
                         f"{mem['MemTotal'] // 1024} MB used")
        st = os.statvfs("/")
        kv("Disk /", f"{(st.f_blocks - st.f_bavail) * st.f_frsize // 2**20} / "
                     f"{st.f_blocks * st.f_frsize // 2**20} MB used")
        if self.app.profile.supply_monitor:
            state = supply.read()
            kv("Battery", supply_summary(state), T.BAD if state.get("now") else
               T.WARN if state.get("seen") else T.GOOD if state else T.DIM)
            kv("", "Charge level: the four LEDs beside the screen", T.DIM)
        if netutil.have("vcgencmd"):
            rc, out = netutil.sh(["vcgencmd", "get_throttled"], 3)
            try:
                val = int(out.strip().split("=")[1], 16)
                flags = [n for b, n in THROTTLE_BITS.items() if val & (1 << b)]
                kv("Power", "OK" if not flags else ", ".join(flags),
                   T.GOOD if not flags else T.BAD)
            except (IndexError, ValueError):
                pass
        L.append(("", None))
        L.append(("── Interfaces ──", T.HEAD))
        for d in netutil.list_ifaces():
            i = d["name"]
            li = netutil.link_info(i)
            ip = netutil.ipv4_cidr(i) or "-"
            sp = f"{li['speed']}M" if li.get("speed") else ""
            kv(i, f"{d['label']} · {li.get('oper', '?')} {sp} {ip}",
               T.GOOD if li.get("carrier") else T.DIM)
            if d["product"] or d["driver"]:
                kv("", f"{d['product']} [{d['driver']}]".strip(), T.DIM)
        from ..tools import bluetooth as B
        bts = B.list_adapters()
        if bts:
            L.append(("", None))
            L.append(("── Bluetooth ──", T.HEAD))
            for a in bts:
                kv(a["hci"], f"{B.adapter_label(a).split()[0]} · {a['address']} · "
                             f"{'on' if a['powered'] else 'off'}", T.GOOD if a["powered"] else T.DIM)
        L.append(("", None))
        L.append(("── PiNetMon ──", T.HEAD))
        kv("Version", __version__)
        kv("Device", self.app.profile.label)
        kv("Display", self.app.display.describe())
        kv("Touch", self.app.touch.describe() if self.app.touch else "none")
        if self.app.profile.keyboard:
            kv("Keyboard", self.app.keyboard.describe() if self.app.keyboard else "none")
        kv("Config", self.cfg.path)
        kv("Internet test", "Cloudflare (built in)")
        from ..tools.speedtest import ookla_available
        kv("Ookla CLI", "installed" if ookla_available() else "not installed (optional)", T.DIM)
        tools = [t for t in ("ping", "arping", "curl", "traceroute", "dig", "iperf3", "ethtool", "lldpcli",
                             "nmcli", "iw", "bluetoothctl") if not netutil.have(t)]
        kv("Missing", ", ".join(tools) if tools else "nothing", T.WARN if tools else T.GOOD)
        return L
