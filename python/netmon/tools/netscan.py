"""Subnet discovery: ARP sweep (local) or ping sweep (routed), then names, vendors and hints."""
import asyncio
import ipaddress
import random
import re
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait

from .. import netutil as N

MAX_HOSTS = 4096
QUICK_PORTS = [22, 53, 80, 443, 445, 515, 554, 631, 3389, 8080, 9100, 5900]

VENDOR_HINTS = [
    (("ricoh", "kyocera", "canon", "brother", "epson", "lexmark", "xerox", "konica", "sharp",
      "zebra", "hewlett packard", "hp inc"), "printer?"),
    (("hikvision", "dahua", "axis comm", "hanwha", "uniview", "reolink"), "camera"),
    (("cisco", "juniper", "aruba", "hewlett packard enterprise", "ubiquiti", "meraki",
      "mikrotik", "netgear", "tp-link", "zyxel", "fortinet", "palo alto", "sophos"), "network"),
    (("apple",), "Apple"), (("raspberry",), "Raspberry Pi"),
    (("vmware",), "VM"), (("microsoft",), "Hyper-V/MS"), (("sonos",), "Sonos"),
    (("polycom", "yealink", "avaya", "mitel", "snom", "grandstream"), "VoIP phone"),
    (("synology", "qnap"), "NAS"), (("samsung", "lg electronics"), "TV/phone?"),
    (("intel", "dell", "lenovo", "hp", "asustek", "micro-star", "gigabyte"), "PC"),
]


def target_network(iface, spec="auto"):
    """Returns (ip_network, note). Big local subnets are narrowed to the /24 around us."""
    note = ""
    if not spec or spec == "auto":
        cidr = N.ipv4_cidr(iface)
        if not cidr:
            raise ValueError(f"{iface} has no IPv4 address")
        iface_ip = ipaddress.ip_interface(cidr)
        net = iface_ip.network
        if net.prefixlen < 22:
            note = f"{net} is large; scanning {ipaddress.ip_network(f'{iface_ip.ip}/24', strict=False)} (enter a CIDR to override)"
            net = ipaddress.ip_network(f"{iface_ip.ip}/24", strict=False)
        return net, note
    spec = spec.strip()
    if "-" in spec and "/" not in spec:              # 10.0.0.10-50 or 10.0.0.10-10.0.0.50
        a, b = spec.split("-", 1)
        start = ipaddress.ip_address(a.strip())
        end = ipaddress.ip_address(b.strip()) if "." in b else \
            ipaddress.ip_address(a.rsplit(".", 1)[0] + "." + b.strip())
        nets = list(ipaddress.summarize_address_range(start, end))
        hosts = sum(n.num_addresses for n in nets)
        if hosts > MAX_HOSTS:
            raise ValueError(f"range too large ({hosts} addresses, max {MAX_HOSTS})")
        return nets, note
    net = ipaddress.ip_network(spec if "/" in spec else spec + "/32", strict=False)
    if net.version != 4:
        raise ValueError("only IPv4 ranges are supported")
    if net.num_addresses > MAX_HOSTS:
        raise ValueError(f"{net} has {net.num_addresses} addresses (max {MAX_HOSTS}, i.e. /20)")
    return net, note


def hosts_of(net):
    if isinstance(net, list):            # explicit range: every address in it is a target
        return [str(a) for n in net for a in n]
    return [str(h) for h in (net.hosts() if net.num_addresses > 2 else net)]


# ------------------------------------------------------------------ packet builders/parsers
def arp_request(src_mac, src_ip, dst_ip):
    sm = bytes.fromhex(src_mac.replace(":", ""))
    return (b"\xff" * 6 + sm + b"\x08\x06" +
            struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + sm + socket.inet_aton(src_ip) +
            b"\x00" * 6 + socket.inet_aton(dst_ip))


def parse_arp(frame):
    """Returns (op, sender_mac, sender_ip) or None."""
    if len(frame) < 42 or frame[12:14] != b"\x08\x06":
        return None
    op = struct.unpack("!H", frame[20:22])[0]
    mac = ":".join(f"{b:02x}" for b in frame[22:28])
    ip = socket.inet_ntoa(frame[28:32])
    return op, mac, ip


def nbstat_query(tid=0x4E4D):
    name = b"*" + b"\0" * 15
    enc = bytes(c for b in name for c in (0x41 + (b >> 4), 0x41 + (b & 0xF)))
    return struct.pack("!HHHHHH", tid, 0, 1, 0, 0, 0) + b"\x20" + enc + b"\x00" + \
        struct.pack("!HH", 0x21, 1)


def parse_nbstat(data):
    """Returns {'name', 'workgroup', 'user'} from a NetBIOS node-status reply, or None."""
    try:
        off = 12 + 34 + 2 + 2 + 4 + 2
        n = data[off]
        off += 1
        res = {}
        for i in range(n):
            raw = data[off:off + 18]
            off += 18
            nm = raw[:15].decode("ascii", "replace").strip()
            suffix, flags = raw[15], struct.unpack("!H", raw[16:18])[0]
            group = bool(flags & 0x8000)
            if suffix == 0x00 and not group and "name" not in res:
                res["name"] = nm
            elif suffix == 0x00 and group and "workgroup" not in res:
                res["workgroup"] = nm
            elif suffix == 0x03 and not group and nm != res.get("name") and "user" not in res:
                res["user"] = nm
        return res or None
    except (IndexError, struct.error):
        return None


def dns_ptr_query(ip, tid=0):
    q = b"".join(bytes([len(l)]) + l.encode() for l in
                 (ip.split(".")[::-1] + ["in-addr", "arpa"])) + b"\0"
    return struct.pack("!HHHHHH", tid, 0, 1, 0, 0, 0) + q + struct.pack("!HH", 12, 1)


def _read_name(msg, off, depth=0):
    labels = []
    while True:
        if off >= len(msg) or depth > 20:
            raise ValueError("bad name")
        ln = msg[off]
        if ln == 0:
            return ".".join(labels), off + 1
        if ln & 0xC0 == 0xC0:
            ptr = struct.unpack("!H", msg[off:off + 2])[0] & 0x3FFF
            name, _ = _read_name(msg, ptr, depth + 1)
            labels.append(name)
            return ".".join(l for l in labels if l), off + 2
        labels.append(msg[off + 1:off + 1 + ln].decode("utf-8", "replace"))
        off += 1 + ln


def parse_ptr_answer(msg):
    """First PTR target in a DNS/mDNS response, or None."""
    try:
        qd, an = struct.unpack("!HH", msg[4:8])
        off = 12
        for _ in range(qd):
            _, off = _read_name(msg, off)
            off += 4
        for _ in range(an):
            _, off = _read_name(msg, off)
            typ, _cls, _ttl, rdlen = struct.unpack("!HHIH", msg[off:off + 10])
            off += 10
            if typ == 12:
                name, _ = _read_name(msg, off)
                return name.rstrip(".")
            off += rdlen
    except (ValueError, IndexError, struct.error):
        pass
    return None


def hints_for(h):
    hints = []
    p = set(h.get("ports", []))
    v = (h.get("vendor") or "").lower()
    if h.get("is_gateway"):
        hints.append("gateway")
    if h.get("is_self"):
        hints.append("this Pi")
    if p & {9100, 515, 631}:
        hints.append("printer")
    if 3389 in p:
        hints.append("Windows/RDP")
    elif 445 in p:
        hints.append("SMB")
    if 554 in p:
        hints.append("camera/RTSP")
    if 22 in p and not hints:
        hints.append("SSH")
    if 53 in p and not h.get("is_gateway"):
        hints.append("DNS server")
    if 5900 in p:
        hints.append("VNC")
    for keys, label in VENDOR_HINTS:
        if any(k in v for k in keys):
            if label == "printer?" and "printer" in hints:
                break
            if label not in hints:
                hints.append(label)
            break
    if (h.get("mac") or "")[:2] and int(h["mac"][:2], 16) & 2:
        hints.append("random MAC")
    return hints


# ------------------------------------------------------------------ scanner
class NetScan(threading.Thread):
    def __init__(self, iface, spec="auto", quick_ports=True):
        super().__init__(daemon=True)
        self.iface = iface
        self.spec = spec
        self.quick_ports = quick_ports
        self.hosts = {}          # ip -> dict
        self.phase = "starting"
        self.method = ""
        self.sent = 0
        self.total = 0
        self.note = ""
        self.error = None
        self.cancel = False
        self.finished = False
        self.started = time.time()
        self.elapsed = 0.0
        self.net_label = ""
        self.version = 0

    def stop(self):
        self.cancel = True

    def _host(self, ip, **kw):
        h = self.hosts.get(ip)
        new = h is None
        if new:
            h = self.hosts[ip] = {"ip": ip, "mac": "", "vendor": "", "names": {}, "ports": [],
                                  "rtt": None, "first": time.time()}
        for k, v in kw.items():
            if v not in (None, ""):
                h[k] = v
        self.version += 1
        return h

    def run(self):
        try:
            self._run()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
        self.elapsed = time.time() - self.started
        if not self.error:
            self.phase = "cancelled" if self.cancel else "done"
        self.finished = True
        self.version += 1

    def _run(self):
        try:
            net, self.note = target_network(self.iface, self.spec)
        except ValueError as e:
            self.error = str(e)
            return
        self.net_label = ", ".join(map(str, net)) if isinstance(net, list) else str(net)
        targets = hosts_of(net)
        self.total = len(targets)
        cidr = N.ipv4_cidr(self.iface)
        my_ip = cidr.split("/")[0] if cidr else None
        li = N.link_info(self.iface)
        gw = N.gateway_for(self.iface)
        local = my_ip and ipaddress.ip_network(cidr, strict=False).overlaps(
            net[0] if isinstance(net, list) else net)
        self.phase = "sweep"
        self.version += 1
        if local and li.get("mac"):
            try:
                self.method = "ARP"
                self._arp_sweep(targets, my_ip, li["mac"])
            except PermissionError:
                self.method = "ping"
                self._ping_sweep(targets)
        else:
            self.method = "ping"
            self._ping_sweep(targets)
        if self.cancel:
            return
        if my_ip and my_ip in targets:
            self._host(my_ip, mac=li.get("mac", ""), is_self=True)
        for ip, h in self.hosts.items():
            if h.get("mac") and not h.get("vendor"):
                h["vendor"] = N.oui_vendor(h["mac"])
            if ip == gw:
                h["is_gateway"] = True
        ips = list(self.hosts)
        self.phase = "names"
        self.version += 1
        self._names(ips)
        if self.quick_ports and not self.cancel:
            self.phase = "ports"
            self.version += 1
            asyncio.run(self._ports([ip for ip in ips if not self.hosts[ip].get("is_self")]))
        for h in self.hosts.values():
            h["hints"] = hints_for(h)
            h["name"] = h["names"].get("dns") or h["names"].get("netbios") or \
                h["names"].get("mdns") or ""
        self.version += 1

    # ---------------------------------------------------------- discovery
    def _arp_sweep(self, targets, my_ip, my_mac):
        s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0806))
        s.bind((self.iface, 0x0806))
        s.settimeout(0.2)
        tset = set(targets)
        sent_at = {}
        stop_rx = threading.Event()

        def rx():
            while not stop_rx.is_set():
                try:
                    frame = s.recv(128)
                except socket.timeout:
                    continue
                except OSError:
                    return
                r = parse_arp(frame)
                if not r:
                    continue
                op, mac, ip = r
                if ip in tset and ip != my_ip and mac != "00:00:00:00:00:00":
                    rtt = (time.time() - sent_at[ip]) * 1000 if op == 2 and ip in sent_at else None
                    h = self.hosts.get(ip)
                    if h is None or h.get("rtt") is None:
                        self._host(ip, mac=mac, rtt=rtt)
        t = threading.Thread(target=rx, daemon=True)
        t.start()
        order = list(targets)
        for rnd in range(2):                     # two passes catch hosts that drop the first ARP
            random.shuffle(order)
            for ip in order:
                if self.cancel:
                    break
                if rnd and ip in self.hosts:
                    continue
                if ip == my_ip:
                    continue
                sent_at.setdefault(ip, time.time())
                s.send(arp_request(my_mac, my_ip, ip))
                self.sent += 1
                time.sleep(0.003)
            if self.cancel:
                break
            time.sleep(0.8)
        time.sleep(1.0)
        stop_rx.set()
        t.join(1)
        s.close()
        # merge anything the kernel already knows (e.g. hosts answering slowly)
        for n in N.ip_neigh(self.iface):
            if n["ip"] in tset and n["ip"] not in self.hosts and n["state"] in ("REACHABLE", "STALE", "DELAY"):
                self._host(n["ip"], mac=n["mac"])

    def _ping_sweep(self, targets):
        def one(ip):
            if self.cancel:
                return
            rc, out = N.sh(["ping", "-n", "-c", "1", "-W", "1", ip], 3)
            self.sent += 1
            self.version += 1
            if rc == 0:
                m = re.search(r"time=([\d.]+)", out)
                self._host(ip, rtt=float(m.group(1)) if m else None)
        with ThreadPoolExecutor(64) as ex:
            list(ex.map(one, targets))
        for n in N.ip_neigh(self.iface):
            if n["ip"] in self.hosts and n["mac"]:
                self.hosts[n["ip"]]["mac"] = n["mac"]

    # ---------------------------------------------------------- names
    def _names(self, ips):
        if not ips:
            return
        threads = [threading.Thread(target=f, args=(ips,), daemon=True)
                   for f in (self._rdns, self._netbios, self._mdns)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)

    def _rdns(self, ips):
        def one(ip):
            try:
                name = socket.gethostbyaddr(ip)[0]
                self.hosts[ip]["names"]["dns"] = name
                self.version += 1
            except (OSError, KeyError):
                pass
        ex = ThreadPoolExecutor(32)
        futs = [ex.submit(one, ip) for ip in ips]
        wait(futs, timeout=8)
        ex.shutdown(wait=False, cancel_futures=True)

    def _udp_collect(self, ips, port, payload_fn, parse, store, wait_s=2.0):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        try:
            for ip in ips:
                try:
                    s.sendto(payload_fn(ip), (ip, port))
                except OSError:
                    pass
            end = time.time() + wait_s
            while time.time() < end and not self.cancel:
                try:
                    data, (src, _) = s.recvfrom(2048)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if src in self.hosts:
                    r = parse(data)
                    if r:
                        store(self.hosts[src], r)
                        self.version += 1
        finally:
            s.close()

    def _netbios(self, ips):
        def store(h, r):
            if r.get("name"):
                h["names"]["netbios"] = r["name"]
            if r.get("workgroup"):
                h["workgroup"] = r["workgroup"]
            if r.get("user"):
                h["nb_user"] = r["user"]
        self._udp_collect(ips, 137, lambda ip: nbstat_query(), parse_nbstat, store)

    def _mdns(self, ips):
        def store(h, name):
            h["names"]["mdns"] = name
        self._udp_collect(ips, 5353, lambda ip: dns_ptr_query(ip, random.randint(1, 65535)),
                          parse_ptr_answer, store)

    # ---------------------------------------------------------- quick ports
    async def _ports(self, ips):
        sem = asyncio.Semaphore(200)

        async def probe(ip, port):
            async with sem:
                if self.cancel:
                    return
                try:
                    _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), 0.6)
                    w.close()
                    self.hosts[ip]["ports"].append(port)
                    self.version += 1
                except (asyncio.TimeoutError, OSError):
                    pass
        await asyncio.gather(*(probe(ip, p) for ip in ips for p in QUICK_PORTS))
        for ip in ips:
            self.hosts[ip]["ports"].sort()
