"""Helpers for shelling out and reading interface state."""
import ipaddress
import json
import os
import re
import shutil
import signal
import subprocess
import threading

from . import theme as T


def have(cmd):
    return shutil.which(cmd) is not None


def sh(cmd, timeout=8):
    """Run a command, return (rc, combined output). Never raises."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, text=True, errors="replace",
                           timeout=timeout)
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        return 124, out
    except Exception as e:
        return 1, str(e)


def linebuf(cmd):
    """Force line-buffered stdout for tools that buffer when piped."""
    return (["stdbuf", "-oL"] + cmd) if have("stdbuf") else cmd


def readf(path, default=""):
    try:
        with open(path, errors="replace") as f:
            return f.read().strip()
    except Exception:
        return default


def interfaces():
    try:
        return sorted(n for n in os.listdir("/sys/class/net") if n != "lo")
    except OSError:
        return []


def link_info(iface):
    base = f"/sys/class/net/{iface}"
    if not os.path.isdir(base):
        return {"exists": False}
    speed = readf(base + "/speed")
    try:
        speed = int(speed)
        if speed <= 0:
            speed = None
    except ValueError:
        speed = None
    return {
        "exists": True,
        "oper": readf(base + "/operstate", "unknown"),
        "carrier": readf(base + "/carrier", "0") == "1",
        "speed": speed,
        "duplex": readf(base + "/duplex"),
        "mac": readf(base + "/address"),
        "mtu": readf(base + "/mtu"),
        "wireless": os.path.isdir(base + "/wireless"),
    }


def ip_addrs(iface):
    rc, out = sh(["ip", "-j", "addr", "show", "dev", iface], 3)
    res = []
    try:
        for ifc in json.loads(out):
            res.extend(ifc.get("addr_info", []))
    except Exception:
        pass
    return res


def ipv4_cidr(iface):
    for a in ip_addrs(iface):
        if a.get("family") == "inet":
            return f"{a.get('local')}/{a.get('prefixlen')}"
    return ""


def default_gateway(iface=None):
    cmd = ["ip", "-j", "route", "show", "default"] + (["dev", iface] if iface else [])
    rc, out = sh(cmd, 3)
    try:
        for r in json.loads(out):
            if r.get("gateway"):
                return r["gateway"]
    except Exception:
        pass
    return None


def gateway_for(iface):
    return default_gateway(iface) or default_gateway(None)


IP_RE = re.compile(r"(?:\d{1,3}\.){3}\d{1,3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+")


def _valid_ip(s):
    try:
        ipaddress.ip_address(s.split("%")[0])
        return True
    except ValueError:
        return False


def is_ip(s):
    return _valid_ip(s.strip())


def dns_servers(iface=None):
    """Upstream DNS servers; looks past the systemd-resolved stub if present."""
    servers = []
    for line in readf("/etc/resolv.conf").splitlines():
        p = line.split()
        if len(p) >= 2 and p[0] == "nameserver":
            servers.append(p[1])
    if servers and not all(s.startswith("127.") for s in servers):
        return servers
    up = []
    if iface and have("nmcli"):
        rc, out = sh(["nmcli", "-t", "-g", "IP4.DNS,IP6.DNS", "device", "show", iface], 4)
        up = [x for x in IP_RE.findall(out) if _valid_ip(x)]
    if not up and have("resolvectl"):
        rc, out = sh(["resolvectl", "dns"] + ([iface] if iface else []), 4)
        for line in out.splitlines():
            if ":" in line:
                up += [x for x in line.split(":", 1)[1].split() if _valid_ip(x)]
    return up or servers


def search_domains():
    for line in readf("/etc/resolv.conf").splitlines():
        p = line.split()
        if p and p[0] in ("search", "domain"):
            return p[1:]
    return []


def resolve_alias(target, iface):
    t = target.strip()
    if t.lower() in ("gateway", "gw"):
        return gateway_for(iface) or t
    return t


_oui = {}


def oui_vendor(mac):
    if not mac or len(mac) < 8:
        return ""
    key = mac.upper().replace(":", "-")[:8]
    if key in _oui:
        return _oui[key]
    try:
        if int(key[:2], 16) & 0x02:
            _oui[key] = "locally administered"
            return _oui[key]
    except ValueError:
        return ""
    val = ""
    for path in ("/usr/share/ieee-data/oui.txt", "/usr/share/misc/oui.txt"):
        try:
            with open(path, errors="ignore") as f:
                for line in f:
                    if line.startswith(key) and "(hex)" in line:
                        val = line.split("(hex)", 1)[1].strip()
                        break
            if val:
                break
        except OSError:
            continue
    _oui[key] = val
    return val


class Job:
    """Run a command and collect its output lines in a background thread."""

    def __init__(self, cmd, env=None):
        self.cmd = cmd
        self.lines = []          # (text, colour|None)
        self.running = True
        self.rc = None
        self.version = 0
        self.proc = None
        try:
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, bufsize=1, errors="replace",
                start_new_session=True, env=env)
        except FileNotFoundError:
            self.lines.append((f"{cmd[0]}: not installed - run install.sh", T.BAD))
            self.running = False
            self.rc = 127
            return
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        for line in self.proc.stdout:
            self.lines.append((line.rstrip("\r\n"), None))
            self.version += 1
        self.rc = self.proc.wait()
        self.running = False
        self.version += 1

    def stop(self, sig=signal.SIGINT):
        if self.proc and self.running:
            try:
                os.killpg(self.proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
            threading.Timer(2.5, self._kill).start()

    def _kill(self):
        if self.running and self.proc:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


class ThreadJob:
    """Run fn(job, *args) in a thread; fn calls job.emit(text, colour)."""

    def __init__(self, fn, *args):
        self.lines = []
        self.running = True
        self.cancel = False
        self.version = 0
        self.rc = None
        threading.Thread(target=self._run, args=(fn, args), daemon=True).start()

    def emit(self, text, color=None):
        self.lines.append((text, color))
        self.version += 1

    def _run(self, fn, args):
        try:
            fn(self, *args)
            self.rc = 0
        except Exception as e:
            self.emit(f"Error: {e}", T.BAD)
            self.rc = 1
        self.running = False
        self.version += 1

    def stop(self):
        self.cancel = True


# ---------------------------------------------------------------- interface discovery
ONBOARD_DRIVERS = {"smsc95xx": "Onboard Ethernet", "lan78xx": "Onboard Ethernet",
                   "bcmgenet": "Onboard Ethernet", "macb": "Onboard Ethernet",
                   "brcmfmac": "Onboard Wi-Fi"}
VIRTUAL_PREFIXES = ("lo", "docker", "veth", "br-", "virbr", "tun", "tap", "wg", "zt",
                    "tailscale", "dummy", "bond", "p2p")


def iface_details(iface, sysroot="/sys/class/net"):
    """Classify an interface: kind (ethernet|wifi|other), bus (onboard|usb|...), label."""
    base = os.path.join(sysroot, iface)
    wireless = os.path.isdir(base + "/wireless") or os.path.exists(base + "/phy80211")
    dev = os.path.realpath(base + "/device") if os.path.exists(base + "/device") else ""
    driver = os.path.basename(os.path.realpath(base + "/device/driver")) \
        if os.path.exists(base + "/device/driver") else ""
    arptype = readf(base + "/type", "1")
    kind = "wifi" if wireless else ("ethernet" if arptype == "1" and dev else "other")
    if driver in ONBOARD_DRIVERS:
        bus = "onboard"
    elif "/usb" in dev:
        bus = "usb"
    elif "/pci" in dev:
        bus = "pci"
    else:
        bus = "virtual" if not dev else "other"
    product = ""
    if bus == "usb" and dev:
        # interface dir is .../1-1.3:1.0 ; the usb device (with product strings) is its parent
        udev = os.path.dirname(dev)
        mfr = readf(udev + "/manufacturer")
        prod = readf(udev + "/product")
        product = prod if (mfr and prod.lower().startswith(mfr.split()[0].lower())) \
            else f"{mfr} {prod}".strip()
    if kind == "wifi":
        label = "Onboard Wi-Fi" if bus == "onboard" else ("USB Wi-Fi" if bus == "usb" else "Wi-Fi")
    elif kind == "ethernet":
        label = {"onboard": "Onboard Ethernet", "usb": "USB Ethernet"}.get(bus, "Ethernet")
    else:
        label = "Other"
    return {"name": iface, "kind": kind, "bus": bus, "driver": driver,
            "product": product, "label": label}


def list_ifaces(sysroot="/sys/class/net"):
    """Physical interfaces (wired first, onboard before USB), virtual ones skipped."""
    out = []
    try:
        names = sorted(os.listdir(sysroot))
    except OSError:
        return out
    for n in names:
        if n.startswith(VIRTUAL_PREFIXES):
            continue
        d = iface_details(n, sysroot)
        if d["kind"] == "other" and d["bus"] == "virtual":
            continue
        out.append(d)
    rank = {"ethernet": 0, "wifi": 1, "other": 2}
    busr = {"onboard": 0, "usb": 1, "pci": 2}
    out.sort(key=lambda d: (rank[d["kind"]], busr.get(d["bus"], 3), d["name"]))
    return out


def pick_auto(ifaces=None, sysroot="/sys/class/net"):
    """Auto mode: wired port with link (onboard first, then USB) -> any wired ->
    Wi-Fi with an IP -> any Wi-Fi."""
    ifaces = ifaces if ifaces is not None else list_ifaces(sysroot)
    carrier = lambda n: readf(f"{sysroot}/{n}/carrier", "0") == "1"
    wired = [d["name"] for d in ifaces if d["kind"] == "ethernet"]
    wifi = [d["name"] for d in ifaces if d["kind"] == "wifi"]
    for n in wired:
        if carrier(n):
            return n
    for n in wifi:
        if carrier(n) and ipv4_cidr(n):
            return n
    if wired:
        return wired[0]
    if wifi:
        return wifi[0]
    return "eth0"


def is_wireless(iface):
    return os.path.isdir(f"/sys/class/net/{iface}/wireless") or \
        os.path.exists(f"/sys/class/net/{iface}/phy80211")


def renew_dhcp(iface):
    """Best effort DHCP renew via whichever network stack is present. Returns (ok, message)."""
    if have("nmcli"):
        rc, out = sh(["nmcli", "device", "reapply", iface], 15)
        if rc != 0:
            rc, out = sh(["nmcli", "device", "connect", iface], 30)
        return rc == 0, out.strip().splitlines()[-1] if out.strip() else "nmcli done"
    if have("dhcpcd"):
        rc, out = sh(["dhcpcd", "-n", iface], 20)
        return rc == 0, "dhcpcd rebind requested"
    if have("dhclient"):
        sh(["dhclient", "-r", iface], 10)
        rc, out = sh(["dhclient", "-1", iface], 30)
        return rc == 0, "dhclient renewed" if rc == 0 else "dhclient failed"
    return False, "no DHCP client found"


def ip_neigh(iface=None):
    """Kernel neighbour (ARP) table: [{ip, mac, state}]."""
    rc, out = sh(["ip", "-j", "-4", "neigh", "show"] + (["dev", iface] if iface else []), 3)
    res = []
    try:
        for n in json.loads(out):
            st = n.get("state", [])
            res.append({"ip": n.get("dst", ""), "mac": n.get("lladdr", ""),
                        "state": st[0] if isinstance(st, list) and st else str(st)})
    except Exception:
        pass
    return res


# ---------------------------------------------------------------- practical throughput
LINK_PRACTICAL = {10: 9.4, 100: 94, 1000: 940, 2500: 2350, 5000: 4700, 10000: 9400}
USB_PRACTICAL = {1.5: 1, 12: 8, 480: 300, 5000: 3200, 10000: 6400, 20000: 12800}


def usb_link(iface, sysroot="/sys/class/net"):
    """For a USB-attached NIC: {"mbps": 480|5000|…, "version": "2.10"|"3.20"}; else None."""
    dev = os.path.join(sysroot, iface, "device")
    if not os.path.exists(dev):
        return None
    d = os.path.realpath(dev)
    if "/usb" not in d:
        return None
    while d and d != os.path.dirname(d):
        name = os.path.basename(d)
        if ":" not in name and os.path.isfile(os.path.join(d, "speed")):
            try:
                return {"mbps": float(readf(os.path.join(d, "speed"))),
                        "version": readf(os.path.join(d, "version")).strip()}
            except ValueError:
                return None
        d = os.path.dirname(d)
    return None


def usb3_ports_available(devroot="/sys/bus/usb/devices"):
    try:
        for n in os.listdir(devroot):
            if n.startswith("usb") and float(readf(os.path.join(devroot, n, "speed"), "0")) >= 5000:
                return True
    except (OSError, ValueError):
        pass
    return False


def practical_max(iface, speed, sysroot="/sys/class/net", devroot="/sys/bus/usb/devices"):
    """Returns (mbps or None, note, tip) describing the realistic throughput ceiling."""
    if not speed:
        return None, "", ""
    link_cap = LINK_PRACTICAL.get(speed, round(speed * 0.94))
    usb = usb_link(iface, sysroot)
    if not usb:
        return link_cap, f"≈{link_cap:g} Mbps", ""
    usb_cap = USB_PRACTICAL.get(usb["mbps"], usb["mbps"] * 0.6)
    gen = {480: "USB 2.0", 5000: "USB 3", 10000: "USB 3 (10 Gb/s)", 12: "USB 1.1"}.get(
        usb["mbps"], f"USB {usb['mbps']:g} Mb/s")
    if usb_cap < link_cap:
        cap = usb_cap
        note = f"≈{cap:g} Mbps: limited by its {gen} connection"
    else:
        cap = link_cap
        note = f"≈{cap:g} Mbps (via {gen})"
    tip = ""
    if usb["mbps"] <= 480 and speed >= 1000 and usb["version"].startswith("3") and \
            usb3_ports_available(devroot):
        tip = "This adapter supports USB 3 but is in a USB 2.0 port: move it to a blue USB 3 port."
    return cap, note, tip
