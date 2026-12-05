"""Packet capture (tcpdump) with a live decoded view, plus export to USB storage."""
import json
import os
import socket
import shutil
import signal
import struct
import subprocess
import threading
import time
import uuid

from .. import netutil as N
from ..storage import USB_IO_LOCK, EJECTED_PATHS

CAPTURE_DIRS = ["/var/lib/netmon/captures", os.path.expanduser("~/.local/share/netmon/captures")]
MOUNT_POINT = "/media/netmon-usb"


def capture_dir():
    for d in CAPTURE_DIRS:
        try:
            os.makedirs(d, exist_ok=True)
            if os.access(d, os.W_OK):
                return d
        except OSError:
            continue
    return "/tmp"


def list_captures(d=None):
    d = d or capture_dir()
    out = []
    if not os.path.isdir(d):
        return out
    for f in sorted(os.listdir(d)):
        if f.endswith(".pcap"):
            p = os.path.join(d, f)
            out.append({"name": f, "path": p, "size": os.path.getsize(p),
                        "mtime": os.path.getmtime(p)})
    return out


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def check_filter(iface, expr):
    """Returns None if tcpdump accepts the filter, else its error message."""
    if not expr.strip():
        return None
    rc, out = N.sh(["tcpdump", "-i", iface, "-d", expr], 10)
    if rc == 0:
        return None
    lines = [l for l in out.strip().splitlines() if l.strip()]
    return (lines[-1] if lines else f"tcpdump exit {rc}").replace("tcpdump: ", "")


class PcapCounter:
    """Counts packets in a pcap byte stream as it arrives."""

    def __init__(self):
        self.buf = b""
        self.header = False
        self.packets = 0
        self.endian = "<"

    def feed(self, data):
        self.buf += data
        if not self.header:
            if len(self.buf) < 24:
                return
            magic = self.buf[:4]
            self.endian = "<" if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
            self.buf = self.buf[24:]
            self.header = True
        while len(self.buf) >= 16:
            incl = struct.unpack(self.endian + "I", self.buf[8:12])[0]
            if len(self.buf) < 16 + incl:
                break
            self.buf = self.buf[16 + incl:]
            self.packets += 1


class Capture(threading.Thread):
    def __init__(self, iface, expr="", max_mb=1024, dest_dir=None, fstype=""):
        super().__init__(daemon=True)
        self.iface = iface
        self.expr = expr.strip()
        self.max_bytes = max_mb * 1024 * 1024
        if fstype in ("vfat", "msdos", "fat", "fat32"):
            self.max_bytes = min(self.max_bytes, 4000 * 1024 * 1024)   # FAT32 file-size limit
        self.dest_dir = dest_dir or capture_dir()
        os.makedirs(self.dest_dir, exist_ok=True)
        self.path = os.path.join(self.dest_dir,
                                 f"capture-{time.strftime('%Y%m%d-%H%M%S')}-{iface}-{uuid.uuid4().hex[:8]}.pcap")
        self.lines = []
        self.bytes = 0
        self.counter = PcapCounter()
        self.error = None
        self.notes = []
        self.stop_reason = ""
        self.started = time.time()
        self.ended = None
        self.cancel = False
        self.finished = False
        self.version = 0
        self.p1 = self.p2 = None
        self._readers = []

    @property
    def packets(self):
        return self.counter.packets

    def elapsed(self):
        return (self.ended or time.time()) - self.started

    def stop(self, reason="stopped"):
        if not self.cancel:
            self.stop_reason = reason
        self.cancel = True
        if self.p1 and self.p1.poll() is None:
            try:
                self.p1.send_signal(signal.SIGINT)
            except OSError:
                pass

    def run(self):
        try:
            self._run()
        except OSError as e:
            self.error = f"write failed ({e.strerror}); was the USB drive removed or full?"
            self.stop("write error")
        except Exception as e:
            self.error = str(e)
        finally:
            self._finish_processes()
        self.ended = time.time()
        self.finished = True
        self.version += 1

    def _finish_processes(self):
        """Reap both tcpdump children even if opening/writing the USB file fails."""
        if self.p1 and self.p1.poll() is None and not self.cancel:
            self.stop(self.stop_reason or "capture ended")
        if self.p2 and self.p2.stdin:
            try:
                self.p2.stdin.close()
            except (OSError, ValueError):
                pass
        for process in (self.p1, self.p2):
            if process is None:
                continue
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            except OSError:
                pass
        for reader in self._readers:
            reader.join(timeout=1)
        for process in (self.p1, self.p2):
            if process is not None:
                for stream in (process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()

    def _run(self):
        if self.cancel:
            return
        cmd = ["tcpdump", "-i", self.iface, "-U", "-s", "0", "-w", "-"]
        if self.expr:
            cmd.append(self.expr)
        try:
            self.p1 = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except FileNotFoundError:
            self.error = "tcpdump is not installed (re-run install.sh)"
            return
        self.p2 = subprocess.Popen(["tcpdump", "-n", "-l", "-q", "-t", "-r", "-"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL)
        if self.cancel:
            self.stop(self.stop_reason)
        # (names avoid threading.Thread's own private attributes such as _stderr)
        self._readers = [threading.Thread(target=target, daemon=True)
                         for target in (self._read_decoded, self._read_errors)]
        for reader in self._readers:
            reader.start()
        fd = self.p1.stdout.fileno()
        with open(self.path, "xb") as f:
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                f.write(chunk)
                f.flush()
                self.bytes += len(chunk)
                self.counter.feed(chunk)
                try:
                    self.p2.stdin.write(chunk)
                    self.p2.stdin.flush()
                except (BrokenPipeError, ValueError):
                    pass
                self.version += 1
                if self.bytes >= self.max_bytes and not self.cancel:
                    self.stop(f"size limit {human(self.max_bytes)} reached")
                if self.bytes % (4 << 20) < len(chunk):
                    st = os.statvfs(os.path.dirname(self.path))
                    if st.f_bavail * st.f_frsize < 64 << 20 and not self.cancel:
                        self.stop("disk nearly full")
        self.p1.wait()
        try:
            self.p2.stdin.close()
        except OSError:
            pass
        self.p2.wait(timeout=10)
        if self.p1.returncode not in (0, -2, 130) and self.bytes <= 24 and not self.error:
            self.error = self.error or f"tcpdump exited {self.p1.returncode}"

    def _read_decoded(self):
        for raw in self.p2.stdout:
            self.lines.append(raw.decode("utf-8", "replace").rstrip("\n"))
            if len(self.lines) > 2000:
                del self.lines[:500]
            self.version += 1

    ERROR_HINTS = ("syntax error", "no such device", "permission", "not permitted",
                   "doesn't exist", "can't parse", "that device", "error", "not supported")

    def _read_errors(self):
        for raw in self.p1.stderr:
            line = raw.decode("utf-8", "replace").strip().replace("tcpdump: ", "")
            if not line or "packets captured" in line or "packets received" in line:
                continue
            if "dropped by kernel" in line:
                if not line.startswith("0 "):
                    self.stop_reason = (self.stop_reason + "; " if self.stop_reason else "") + line
                continue
            low = line.lower()
            if any(h in low for h in self.ERROR_HINTS) and "warning" not in low:
                self.error = line
            else:                      # informational, e.g. "data link type LINUX_SLL2"
                self.notes.append(line)
            self.version += 1


# ---------------------------------------------------------------- USB storage
def usb_partitions(lsblk_json=None):
    """USB storage partitions: [{path, label, fstype, size, mountpoint}]."""
    if lsblk_json is None:
        rc, out = N.sh(["lsblk", "-J", "-b", "-o",
                        "NAME,PATH,TRAN,RM,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT"], 5)
        try:
            lsblk_json = json.loads(out)
        except ValueError:
            return []
    out = []
    for disk in lsblk_json.get("blockdevices", []):
        usb = disk.get("tran") == "usb" or (disk.get("rm") in (True, "1", 1) and
                                            not disk.get("name", "").startswith("mmcblk"))
        if not usb:
            continue
        parts = disk.get("children") or ([disk] if disk.get("fstype") else [])
        for p in parts:
            if not p.get("fstype") or p.get("fstype") in ("swap", "LVM2_member", "crypto_LUKS"):
                continue
            mp = p.get("mountpoint")
            if mp in ("/", "/boot", "/boot/firmware"):
                continue
            out.append({"path": p.get("path") or "/dev/" + p["name"], "label": p.get("label") or "",
                        "fstype": p["fstype"], "size": int(p.get("size") or 0), "mountpoint": mp})
    return out


def drive_label(part):
    return part.get("label") or os.path.basename(part.get("path", "USB"))


def mount_drive(part):
    """Make sure the partition is mounted. Returns (mountpoint, mounted_by_us). Raises OSError."""
    with USB_IO_LOCK:
        return _mount_drive(part)


def _mount_drive(part):
    if part.get("mountpoint") and not part["mountpoint"].startswith("/run/netmon/report-usb/"):
        return part["mountpoint"], False
    os.makedirs(MOUNT_POINT, exist_ok=True)
    if os.path.ismount(MOUNT_POINT):
        N.sh(["umount", MOUNT_POINT], 20)
    fat = part["fstype"] in ("vfat", "exfat", "ntfs")
    opts = "uid=0,gid=0,umask=000" if fat else "defaults"
    rc, out = N.sh(["mount", "-o", opts, part["path"], MOUNT_POINT], 20)
    if rc != 0 and part["fstype"] == "ntfs":
        rc, out = N.sh(["mount", "-t", "ntfs3", part["path"], MOUNT_POINT], 20)
    if rc != 0:
        raise OSError(f"could not mount {part['path']} ({part['fstype']}): {out.strip()[-80:]}")
    return MOUNT_POINT, True


def eject_drive(mountpoint):
    """sync + unmount. Returns (ok, message)."""
    from . import smbshare
    if str(mountpoint) == str(smbshare.MOUNT) and smbshare.active():
        return False, "Shared over SMB: turn off Device > Host SMB first."
    with USB_IO_LOCK:
        paths = [p["path"] for p in usb_partitions() if p.get("mountpoint") == mountpoint]
        result = _eject_drive(mountpoint)
        if result[0]:
            EJECTED_PATHS.update(paths)
        return result


def _eject_drive(mountpoint):
    N.sh(["sync"], 60)
    rc, out = N.sh(["umount", mountpoint], 30)
    if rc == 0:
        return True, "USB drive ejected: safe to remove."
    return False, f"Could not unmount ({out.strip()[-60:]}). Wait a moment and try again."


def free_bytes(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 0


# ---------------------------------------------------------------- pcap analysis
SERVICE_PORTS = {
    20: "ftp-data", 21: "ftp", 22: "ssh", 23: "telnet", 25: "smtp", 53: "dns", 67: "dhcp", 68: "dhcp",
    69: "tftp", 80: "http", 88: "kerberos", 110: "pop3", 123: "ntp", 135: "msrpc", 137: "netbios-ns",
    138: "netbios-dgm", 139: "netbios", 143: "imap", 161: "snmp", 162: "snmp-trap", 389: "ldap",
    443: "https", 445: "smb", 465: "smtps", 500: "ike", 514: "syslog", 515: "lpd", 554: "rtsp",
    587: "smtp-sub", 631: "ipp", 636: "ldaps", 853: "dns-tls", 993: "imaps", 995: "pop3s",
    1194: "openvpn", 1433: "mssql", 1812: "radius", 1813: "radius-acct", 1883: "mqtt",
    1900: "ssdp", 3268: "ldap-gc", 3306: "mysql", 3389: "rdp", 3478: "stun", 3702: "ws-discovery",
    4500: "ipsec-nat", 5060: "sip", 5061: "sips", 5353: "mdns", 5355: "llmnr", 5432: "postgres",
    5900: "vnc", 5985: "winrm", 8080: "http-alt", 8443: "https-alt", 9100: "jetdirect",
}
ICMP_TYPES = {0: "echo reply", 3: "unreachable", 5: "redirect", 8: "echo request", 11: "time exceeded"}


def _svc(l4, sport, dport):
    for p in sorted((sport, dport)):
        if p in SERVICE_PORTS:
            name = SERVICE_PORTS[p]
            if l4 == "UDP" and p == 443:
                name = "quic"
            return name
    return f"{l4.lower()}/{min(sport, dport)}" if min(sport, dport) < 1024 else f"{l4.lower()} high ports"


def _dns_qname(b):
    try:
        if b[2] & 0x80:            # response
            return None
        i, labels = 12, []
        while b[i]:
            ln = b[i]
            labels.append(b[i + 1:i + 1 + ln].decode("ascii", "replace"))
            i += 1 + ln
        return ".".join(labels).lower()
    except IndexError:
        return None


def analyze(path, limit=300000, progress=None, cancel=lambda: False):
    """Summarise a pcap file. Returns a dict of counters (see CaptureResultsScreen)."""
    from collections import Counter
    r = {"packets": 0, "bytes": 0, "first": None, "last": None, "truncated": False,
         "proto": Counter(), "proto_bytes": Counter(), "ipver": Counter(), "talkers": Counter(),
         "convs": Counter(), "conv_pkts": Counter(), "services": Counter(), "dns": Counter(),
         "icmp": Counter(), "vlans": Counter(), "macs": set(), "bcast": 0, "mcast": 0,
         "arp_req": 0, "tcp_syn": 0, "tcp_rst": 0, "tcp": 0, "linktype": None, "error": None}
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        gh = f.read(24)
        if len(gh) < 24:
            r["error"] = "empty capture"
            return r
        magic = gh[:4]
        if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
            e = "<"
        elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
            e = ">"
        else:
            r["error"] = "not a pcap file (pcapng is not supported)"
            return r
        nano = magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
        lt = struct.unpack(e + "I", gh[20:24])[0] & 0x0FFFFFFF
        r["linktype"] = lt
        hdr = struct.Struct(e + "IIII")
        pos = 24
        while True:
            h = f.read(16)
            if len(h) < 16:
                break
            ts_s, ts_f, incl, orig = hdr.unpack(h)
            data = f.read(incl)
            if len(data) < incl:
                break
            pos += 16 + incl
            ts = ts_s + ts_f / (1e9 if nano else 1e6)
            r["first"] = ts if r["first"] is None else r["first"]
            r["last"] = ts
            r["packets"] += 1
            r["bytes"] += orig
            try:
                _one(r, lt, data, orig)
            except (IndexError, struct.error):
                r["proto"]["malformed"] += 1
            if r["packets"] % 5000 == 0:
                if progress:
                    progress(pos / max(1, size))
                if cancel():
                    break
            if r["packets"] >= limit:
                r["truncated"] = True
                break
    return r


def _one(r, lt, d, orig):
    pkttype = None
    if lt == 1:                                   # Ethernet
        dst, src = d[0:6], d[6:12]
        r["macs"].add(src)
        if dst == b"\xff" * 6:
            r["bcast"] += 1
        elif dst[0] & 1:
            r["mcast"] += 1
        et, off = struct.unpack("!H", d[12:14])[0], 14
        while et in (0x8100, 0x88A8, 0x9100):
            r["vlans"][struct.unpack("!H", d[off:off + 2])[0] & 0xFFF] += 1
            et, off = struct.unpack("!H", d[off + 2:off + 4])[0], off + 4
        if et <= 1500:
            llc = d[off:off + 8]
            if dst == b"\x01\x80\xc2\x00\x00\x00" or llc[:2] == b"\x42\x42":
                return _count(r, "STP", orig)
            if llc[:3] == b"\xaa\xaa\x03" and llc[3:6] == b"\x00\x00\x0c":
                pid = struct.unpack("!H", llc[6:8])[0]
                return _count(r, {0x2000: "CDP", 0x2004: "DTP", 0x010B: "STP", 0x2003: "VTP"}.get(pid, "Cisco L2"), orig)
            return _count(r, "LLC", orig)
    elif lt == 113:                               # Linux cooked v1
        pkttype = struct.unpack("!H", d[0:2])[0]
        et, off = struct.unpack("!H", d[14:16])[0], 16
    elif lt == 276:                               # Linux cooked v2 (tcpdump -i any)
        et, off = struct.unpack("!H", d[0:2])[0], 20
        pkttype = d[10]
    elif lt in (101, 12, 14):                     # raw IP
        et, off = (0x86DD if d[0] >> 4 == 6 else 0x0800), 0
    else:
        return _count(r, f"linktype {lt}", orig)
    if pkttype == 1:
        r["bcast"] += 1
    elif pkttype == 2:
        r["mcast"] += 1
    p = d[off:]
    if et == 0x0806:
        if len(p) >= 8 and struct.unpack("!H", p[6:8])[0] == 1:
            r["arp_req"] += 1
        return _count(r, "ARP", orig)
    if et == 0x88CC:
        return _count(r, "LLDP", orig)
    if et == 0x888E:
        return _count(r, "802.1X", orig)
    if et == 0x8809:
        return _count(r, "LACP", orig)
    if et == 0x0800:
        r["ipver"]["IPv4"] += 1
        ihl = (p[0] & 0x0F) * 4
        proto = p[9]
        src, dst = socket.inet_ntoa(p[12:16]), socket.inet_ntoa(p[16:20])
        frag = struct.unpack("!H", p[6:8])[0] & 0x1FFF
        l4 = p[ihl:] if not frag else b""
    elif et == 0x86DD:
        r["ipver"]["IPv6"] += 1
        proto = p[6]
        src, dst = socket.inet_ntop(socket.AF_INET6, p[8:24]), socket.inet_ntop(socket.AF_INET6, p[24:40])
        l4 = p[40:]
    else:
        return _count(r, f"EtherType 0x{et:04x}", orig)
    r["talkers"][src] += orig
    if dst != src:
        r["talkers"][dst] += orig
    key = tuple(sorted((src, dst)))
    r["convs"][key] += orig
    r["conv_pkts"][key] += 1
    if proto in (6, 17) and len(l4) >= 4:
        name = "TCP" if proto == 6 else "UDP"
        sport, dport = struct.unpack("!HH", l4[:4])
        r["services"][_svc(name, sport, dport)] += 1
        if proto == 6 and len(l4) >= 14:
            r["tcp"] += 1
            fl = l4[13]
            if fl & 0x02 and not fl & 0x10:
                r["tcp_syn"] += 1
            if fl & 0x04:
                r["tcp_rst"] += 1
        if proto == 17 and 53 in (sport, dport) and len(l4) > 20:
            q = _dns_qname(l4[8:])
            if q:
                r["dns"][q] += 1
        return _count(r, name, orig)
    if proto == 1:
        r["icmp"][ICMP_TYPES.get(l4[0] if l4 else -1, f"type {l4[0] if l4 else '?'}")] += 1
        return _count(r, "ICMP", orig)
    if proto == 58:
        return _count(r, "ICMPv6", orig)
    return _count(r, {2: "IGMP", 47: "GRE", 50: "ESP", 89: "OSPF", 112: "VRRP"}.get(proto, f"IP proto {proto}"), orig)


def _count(r, label, orig):
    r["proto"][label] += 1
    r["proto_bytes"][label] += orig
