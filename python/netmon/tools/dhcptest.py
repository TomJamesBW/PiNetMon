"""DHCP test client.

Broadcast mode: a real client DISCOVER (src 0.0.0.0, Ethernet broadcast) sent with a raw socket,
collecting every OFFER heard for a few seconds; several servers answering = rogue DHCP warning.

Server mode: when a server IP is given, NetMon acts as a DHCP *relay agent*: it sets giaddr to
its own IP and unicasts the DISCOVER to the server's port 67. The server replies unicast to
giaddr:67. This is how you test one specific server, including one on another subnet (it must
have a scope for the Pi's subnet).

Optionally completes DORA (REQUEST -> ACK/NAK) then RELEASEs the lease.
By default a random, locally-administered client MAC is used so the Pi's own lease is untouched.
"""
import random
import socket
import struct
import threading
import time

from .. import netutil as N

MAGIC = b"\x63\x82\x53\x63"
MSG_TYPES = {1: "DISCOVER", 2: "OFFER", 3: "REQUEST", 4: "DECLINE", 5: "ACK", 6: "NAK",
             7: "RELEASE", 8: "INFORM"}
PARAM_REQUEST = [1, 3, 6, 15, 26, 28, 42, 43, 44, 51, 54, 58, 59, 66, 67, 119, 121, 150, 252]
OPT_NAMES = {1: "Subnet mask", 3: "Router", 6: "DNS servers", 12: "Hostname", 15: "Domain",
             26: "MTU", 28: "Broadcast", 42: "NTP servers", 43: "Vendor specific (43)",
             44: "WINS servers", 46: "NetBIOS node type", 51: "Lease time", 53: "Message type",
             54: "Server identifier", 58: "Renewal (T1)", 59: "Rebinding (T2)",
             60: "Vendor class", 66: "TFTP server (66)", 67: "Boot file (67)",
             82: "Relay agent info (82)", 119: "Domain search", 121: "Classless routes",
             150: "TFTP servers (150)", 252: "WPAD (252)"}


def random_mac():
    return "02:" + ":".join(f"{random.randint(0, 255):02x}" for _ in range(5))


def build(msg_type, xid, mac, giaddr="0.0.0.0", ciaddr="0.0.0.0", requested=None,
          server_id=None, broadcast=True, hostname="netmon-dhcptest"):
    hw = bytes.fromhex(mac.replace(":", ""))
    pkt = struct.pack("!BBBBIHH4s4s4s4s", 1, 1, 6, 1 if giaddr != "0.0.0.0" else 0, xid, 0,
                      0x8000 if broadcast else 0, socket.inet_aton(ciaddr),
                      socket.inet_aton("0.0.0.0"), socket.inet_aton("0.0.0.0"),
                      socket.inet_aton(giaddr))
    pkt += hw + b"\0" * 10 + b"\0" * 64 + b"\0" * 128 + MAGIC
    opts = bytes([53, 1, msg_type]) + bytes([61, 7, 1]) + hw
    if requested:
        opts += bytes([50, 4]) + socket.inet_aton(requested)
    if server_id:
        opts += bytes([54, 4]) + socket.inet_aton(server_id)
    if msg_type in (1, 3, 8):
        hn = hostname.encode()[:60]
        opts += bytes([12, len(hn)]) + hn
        opts += bytes([55, len(PARAM_REQUEST)]) + bytes(PARAM_REQUEST)
    opts += b"\xff"
    pkt += opts
    return pkt + b"\0" * max(0, 300 - len(pkt))     # BOOTP minimum size


def parse(data):
    """Parse a BOOTP/DHCP message; returns dict or None."""
    if len(data) < 240 or data[236:240] != MAGIC:
        return None
    op, _ht, _hl, hops, xid, secs, flags = struct.unpack("!BBBBIHH", data[:12])
    ci, yi, si, gi = (socket.inet_ntoa(data[i:i + 4]) for i in (12, 16, 20, 24))
    chaddr = ":".join(f"{b:02x}" for b in data[28:28 + 6])
    sname = data[44:108].split(b"\0")[0].decode("latin-1")
    bfile = data[108:236].split(b"\0")[0].decode("latin-1")
    opts = {}
    i = 240
    while i < len(data):
        code = data[i]
        if code == 255:
            break
        if code == 0:
            i += 1
            continue
        ln = data[i + 1]
        opts[code] = data[i + 2:i + 2 + ln]
        i += 2 + ln
    mt = opts.get(53, b"\0")[0]
    return {"op": op, "xid": xid, "ciaddr": ci, "yiaddr": yi, "siaddr": si, "giaddr": gi,
            "chaddr": chaddr, "sname": sname, "file": bfile, "opts": opts,
            "type": MSG_TYPES.get(mt, str(mt)), "hops": hops}


def _ips(b):
    return [socket.inet_ntoa(b[i:i + 4]) for i in range(0, len(b) - 3, 4)]


def _dur(b):
    s = struct.unpack("!I", b[:4])[0]
    if s == 0xFFFFFFFF:
        return "infinite"
    return f"{s}s ({s / 3600:.1f} h)" if s >= 3600 else f"{s}s"


def _txt(b):
    t = b.decode("latin-1").rstrip("\0")
    return t if t.isprintable() else b.hex()


def _domain_search(b):
    out, i = [], 0
    labels = []
    try:
        while i < len(b):
            ln = b[i]
            if ln == 0:
                out.append(".".join(labels))
                labels = []
                i += 1
            elif ln & 0xC0:
                out.append(".".join(labels) + ".*")
                labels = []
                i += 2
            else:
                labels.append(b[i + 1:i + 1 + ln].decode("latin-1"))
                i += 1 + ln
    except IndexError:
        pass
    return ", ".join(x for x in out if x) or b.hex()


def _routes(b):
    out, i = [], 0
    while i < len(b):
        w = b[i]
        n = (w + 7) // 8
        net = b[i + 1:i + 1 + n] + b"\0" * (4 - n)
        gw = b[i + 1 + n:i + 5 + n]
        out.append(f"{socket.inet_ntoa(net)}/{w} via {socket.inet_ntoa(gw)}")
        i += 5 + n
    return "; ".join(out)


def describe_options(opts):
    """[(label, value)] for display, in a sensible order."""
    order = [54, 1, 3, 6, 15, 119, 51, 58, 59, 42, 44, 26, 28, 66, 67, 150, 43, 252, 121, 60, 82]
    out = []
    for code in order + sorted(c for c in opts if c not in order):
        if code not in opts or code in (53, 61, 255):
            continue
        b = opts[code]
        name = OPT_NAMES.get(code, f"Option {code}")
        try:
            if code in (1, 3, 6, 28, 42, 44, 54, 150):
                v = ", ".join(_ips(b))
            elif code in (51, 58, 59):
                v = _dur(b)
            elif code == 26:
                v = str(struct.unpack("!H", b[:2])[0])
            elif code == 119:
                v = _domain_search(b)
            elif code == 121:
                v = _routes(b)
            elif code in (12, 15, 60, 66, 67, 252):
                v = _txt(b).rstrip("\0")
            else:
                v = b.hex()
        except (IndexError, struct.error, OSError):
            v = b.hex()
        out.append((name, v))
    return out


class DhcpTest(threading.Thread):
    def __init__(self, iface, server=None, mac=None, dora=False, wait=8.0):
        super().__init__(daemon=True)
        self.iface = iface
        self.server = server or None
        self.mac = mac or random_mac()
        self.dora = dora
        self.wait = wait
        self.xid = random.randint(1, 0xFFFFFFFF)
        self.replies = []        # (t_ms, parsed, src_ip)
        self.lines = []          # (text, colour)
        self.cancel = False
        self.finished = False
        self.version = 0
        self.t0 = 0.0
        self._socks = []         # closed when run() ends, whichever way _run() leaves

    def _socket(self, *args):
        s = socket.socket(*args)
        self._socks.append(s)
        return s

    def emit(self, t, c=None):
        self.lines.append((t, c))
        self.version += 1

    def stop(self):
        self.cancel = True

    # ------------------------------------------------------------- sockets
    def _rx_socket(self):
        s = self._socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800))
        s.bind((self.iface, 0))
        try:   # some servers unicast the OFFER to the (random) client MAC
            idx = socket.if_nametoindex(self.iface)
            s.setsockopt(263, 1, struct.pack("iHH8s", idx, 1, 0, b"\0" * 8))
        except OSError:
            pass
        s.settimeout(0.2)
        return s

    def _frame(self, payload, src_mac):
        """Ethernet broadcast / IPv4 0.0.0.0 -> 255.255.255.255 / UDP 68 -> 67."""
        udp_len = 8 + len(payload)
        udp = struct.pack("!HHHH", 68, 67, udp_len, 0) + payload
        ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0x10, 20 + udp_len, random.randint(0, 65535), 0,
                         64, 17, 0, socket.inet_aton("0.0.0.0"), socket.inet_aton("255.255.255.255"))
        csum = _checksum(ip)
        ip = ip[:10] + struct.pack("!H", csum) + ip[12:]
        return b"\xff" * 6 + bytes.fromhex(src_mac.replace(":", "")) + b"\x08\x00" + ip + udp

    def _collect(self, rx, want, until):
        """Read DHCP replies matching our xid until `until`; returns list of new replies."""
        got = []
        while time.time() < until and not self.cancel:
            try:
                f = rx.recv(2048)
            except socket.timeout:
                continue
            if len(f) < 42 or f[23] != 17:
                continue
            ihl = (f[14] & 0x0F) * 4
            sport, dport = struct.unpack("!HH", f[14 + ihl:18 + ihl])
            if sport != 67 or dport not in (67, 68):
                continue
            p = parse(f[14 + ihl + 8:])
            if not p or p["op"] != 2 or p["xid"] != self.xid or p["type"] not in want:
                continue
            src = socket.inet_ntoa(f[26:30])
            if any(r[1]["opts"].get(54) == p["opts"].get(54) and r[1]["type"] == p["type"]
                   for r in self.replies + got):
                continue
            got.append(((time.time() - self.t0) * 1000, p, src))
        self.replies.extend(got)
        return got

    # ------------------------------------------------------------- run
    def run(self):
        try:
            self._run()
        except PermissionError:
            self.emit("Needs root (runs as root under the service).", (236, 84, 84))
        except OSError as e:
            self.emit(f"Error: {e}", (236, 84, 84))
        finally:
            for s in self._socks:
                s.close()
            self._socks.clear()
        self.finished = True
        self.version += 1

    def _send(self, pkt, relay_sock, my_mac):
        if self.server:
            relay_sock.sendto(pkt, (self.server, 67))
        else:
            with socket.socket(socket.AF_PACKET, socket.SOCK_RAW) as tx:
                tx.bind((self.iface, 0))
                tx.send(self._frame(pkt, my_mac))

    def _run(self):
        from .. import theme as T
        li = N.link_info(self.iface)
        if not li.get("exists"):
            self.emit(f"{self.iface} not found", T.BAD)
            return
        my_ip = (N.ipv4_cidr(self.iface) or "/").split("/")[0]
        relay = None
        giaddr = "0.0.0.0"
        if self.server:
            if not my_ip:
                self.emit("Server mode needs an IP on this interface (it acts as a relay).", T.BAD)
                return
            giaddr = my_ip
            relay = self._socket(socket.AF_INET, socket.SOCK_DGRAM)
            relay.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                relay.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_BINDTODEVICE", 25),
                                 self.iface.encode())
            except OSError:
                pass
            relay.bind((my_ip, 67))
        rx = self._rx_socket()
        mode = f"relay to {self.server} (giaddr {giaddr})" if self.server else "broadcast"
        self.emit(f"DISCOVER on {self.iface} · {mode}", T.HEAD)
        self.emit(f"client MAC {self.mac} · xid 0x{self.xid:08x}", T.DIM)
        self.t0 = time.time()
        disc = build(1, self.xid, self.mac, giaddr=giaddr)
        self._send(disc, relay, li["mac"])
        # servers often ping-check the address before offering it (~3 s), so wait 4 s first
        offers = self._collect(rx, {"OFFER"}, time.time() + min(4.0, self.wait))
        if not offers and not self.cancel and self.wait > 4:   # one retry, like a real client
            self.emit("no reply in 4 s, retrying…", T.DIM)
            self._send(disc, relay, li["mac"])
            offers += self._collect(rx, {"OFFER"}, time.time() + self.wait - 4.0)
        elif offers:                                       # keep listening for other servers
            offers += self._collect(rx, {"OFFER"}, time.time() + 1.5)
        if self.cancel:
            return
        if not offers:
            self.emit("✗ No DHCP OFFER received.", T.BAD)
            if self.server:
                self.emit("Check the server is reachable, has a scope for this subnet, and "
                          "that firewalls allow UDP 67.", T.WARN)
            else:
                self.emit("No DHCP server on this network/VLAN, or DHCP snooping dropped it.",
                          T.WARN)
            return
        servers = {o[1]["opts"].get(54, b"").hex() for o in offers}
        if len(servers) > 1:
            self.emit(f"⚠ {len(servers)} DHCP servers answered: check for a ROGUE DHCP server!",
                      T.BAD)
        for ms, p, src in offers:
            self._show(p, src, ms)
        if len(servers) > 1:          # repeat at the bottom, where the screen is scrolled to
            ids = [socket.inet_ntoa(o[1]["opts"][54]) if 54 in o[1]["opts"] else o[2] for o in offers]
            self.emit("", None)
            self.emit(f"⚠ ROGUE CHECK: {len(servers)} servers offered addresses: "
                      f"{', '.join(dict.fromkeys(ids))}. Only one should.", T.BAD)
        if not self.dora:
            self.emit("Discover only: no address was leased.", T.DIM)
            return
        ms, offer, src = offers[0]
        sid = socket.inet_ntoa(offer["opts"][54]) if 54 in offer["opts"] else src
        self.emit("", None)
        self.emit(f"REQUEST {offer['yiaddr']} from {sid}", T.HEAD)
        req = build(3, self.xid, self.mac, giaddr=giaddr, requested=offer["yiaddr"], server_id=sid)
        self._send(req, relay, li["mac"])
        acks = self._collect(rx, {"ACK", "NAK"}, time.time() + self.wait)
        if not acks:
            self.emit("✗ No ACK/NAK received.", T.BAD)
            return
        ms, ack, src = acks[0]
        if ack["type"] == "NAK":
            msg = ack["opts"].get(56, b"").decode("latin-1")
            self.emit(f"✗ NAK from {src}" + (f": {msg}" if msg else ""), T.BAD)
            return
        self.emit(f"✓ ACK in {ms:.0f} ms: {ack['yiaddr']} is leased to {self.mac}", T.GOOD)
        # tidy up: release the test lease
        rel = build(7, random.randint(1, 0xFFFFFFFF), self.mac, ciaddr=ack["yiaddr"],
                    server_id=sid, broadcast=False)
        try:
            s = relay or self._socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.sendto(rel, (sid, 67))
            self.emit("RELEASE sent: test lease handed back.", T.DIM)
        except OSError as e:
            self.emit(f"Could not send RELEASE ({e}); the test lease will expire on its own.",
                      T.WARN)

    def _show(self, p, src, ms):
        from .. import theme as T
        sid = socket.inet_ntoa(p["opts"][54]) if 54 in p["opts"] else src
        self.emit("", None)
        self.emit(f"✓ OFFER from {sid} in {ms:.0f} ms", T.GOOD)
        rows = [("Offered IP", p["yiaddr"])]
        if src != sid:
            rows.append(("Sent from", src))
        if p["giaddr"] != "0.0.0.0":
            rows.append(("Relay (giaddr)", p["giaddr"]))
        if p["siaddr"] != "0.0.0.0":
            rows.append(("Next server", p["siaddr"]))
        if p["sname"]:
            rows.append(("Server name", p["sname"]))
        if p["file"]:
            rows.append(("Boot file", p["file"]))
        rows += describe_options(p["opts"])
        for k, v in rows:
            self.emit(f"{k:<17} {v}")


def _checksum(b):
    if len(b) % 2:
        b += b"\0"
    s = sum(struct.unpack(f"!{len(b) // 2}H", b))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF
