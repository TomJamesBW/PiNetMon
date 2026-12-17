"""Tests → Port Spoof: open TCP ports on this unit so a scanner elsewhere sees them.

Used to test VLAN ACLs, switch and firewall rules: open a few ports here, scan this unit
from the other side (another PiNetMon's Port Scan, nmap, Test-NetConnection) and compare.

Open  PiNetMon listens on every address (IPv4 and IPv6). A connection gets a one-line
      banner naming this unit and the port, then is closed, so the scanner reports the
      port open and its banner shows the traffic really reached this unit.
Shut  No listener, so the kernel answers with a reset: the scanner reports "closed".
      "Filtered" (no reply) on the far side means something in the path dropped it.

Listeners live in the app: they stay open after leaving the screen and end when shut
here, when the app restarts, or at shutdown. TCP only. A port another service already
listens on (SSH, Host SMB…) is shown as in use and cannot be shut here.
"""
import errno
import os
import selectors
import socket
import threading
import time

from .portscan import parse_ports

COMMON = [
    (21, "FTP"), (22, "SSH"), (23, "Telnet"), (25, "SMTP"), (53, "DNS"), (80, "HTTP"),
    (110, "POP3"), (135, "MS RPC"), (139, "NetBIOS"), (143, "IMAP"), (389, "LDAP"),
    (443, "HTTPS"), (445, "SMB"), (1433, "MS SQL"), (3306, "MySQL"), (3389, "RDP"),
    (5060, "SIP"), (5900, "VNC"), (8080, "HTTP alt"), (8443, "HTTPS alt"), (9100, "Printer"),
]
NAMES = dict(COMMON)
MAX_OPEN = 256          # listeners at once; each holds a file descriptor
MAX_CUSTOM = 64         # added ports kept in the list


def name(port):
    if port in NAMES:
        return NAMES[port]
    from .portscan import service
    return service(port)


def parse_custom(spec):
    """'8000, 9000-9005' -> sorted ports. Raises ValueError (bad input or too many)."""
    try:
        ports = parse_ports(spec)
    except ValueError:
        raise ValueError("use numbers 1–65535, e.g. 8000 or 9000-9005") from None
    if len(ports) > MAX_CUSTOM:
        raise ValueError(f"at most {MAX_CUSTOM} ports at a time")
    return ports


def custom_to_text(ports):
    return ",".join(str(p) for p in sorted(set(ports)))


def system_listeners(proc="/proc/net"):
    """TCP ports something on this unit is listening on (from /proc/net/tcp and tcp6)."""
    found = set()
    for fname in ("tcp", "tcp6"):
        try:
            with open(os.path.join(proc, fname)) as f:
                next(f, None)
                for line in f:
                    parts = line.split()
                    if len(parts) > 3 and parts[3] == "0A":          # TCP_LISTEN
                        found.add(int(parts[1].rsplit(":", 1)[1], 16))
        except (OSError, ValueError, IndexError):
            continue
    return found


def _peer(addr):
    ip = addr[0] if addr else "?"
    return ip[7:] if ip.startswith("::ffff:") else ip


class Spoofer:
    """Listening sockets served by one background thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.ports = {}             # port -> {"sock", "since", "hits", "last", "last_at"}
        self.errors = {}            # port -> message from the last failed open
        self.label = "PiNetMon"
        self.hits = 0
        self.last = None            # (ip, port, time)
        self.version = 0
        self.sel = None
        self.thread = None
        self.wake_r = self.wake_w = None

    # ------------------------------------------------------------ control
    def is_open(self, port):
        return port in self.ports

    def open_ports(self):
        return sorted(self.ports)

    def open(self, port):
        """Start listening on port; returns None or an error message."""
        with self.lock:
            if port in self.ports:
                return None
            if len(self.ports) >= MAX_OPEN:
                return self._fail(port, f"{MAX_OPEN} ports already open")
            try:
                sock = self._listen(port)
            except OSError as e:
                if e.errno == errno.EADDRINUSE:
                    return self._fail(port, "in use by another service")
                if e.errno == errno.EACCES:
                    return self._fail(port, "needs root (ports below 1024)")
                return self._fail(port, e.strerror or str(e))
            self._ensure_thread()
            self.ports[port] = {"sock": sock, "since": time.time(), "hits": 0, "last": None, "last_at": 0}
            self.errors.pop(port, None)
            self.sel.register(sock, selectors.EVENT_READ, port)
            self.version += 1
        self._wake()
        return None

    def shut(self, port):
        with self.lock:
            info = self.ports.pop(port, None)
            self.errors.pop(port, None)
            if info:
                try:
                    self.sel.unregister(info["sock"])
                except (KeyError, ValueError):
                    pass
                info["sock"].close()
            self.version += 1
        self._wake()

    def shut_all(self):
        for port in list(self.ports):
            self.shut(port)

    def toggle(self, port):
        if self.is_open(port):
            self.shut(port)
            return None
        return self.open(port)

    def _fail(self, port, msg):
        self.errors[port] = msg
        self.version += 1
        return msg

    @staticmethod
    def _listen(port):
        try:
            sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            try:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("::", port))
            except OSError:
                sock.close()
                raise
        except OSError as e:
            if e.errno in (errno.EADDRINUSE, errno.EACCES):
                raise
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)   # no IPv6 on this unit
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("0.0.0.0", port))
            except OSError:
                sock.close()
                raise
        sock.listen(32)
        sock.setblocking(False)
        return sock

    # ------------------------------------------------------------ serving
    def _ensure_thread(self):
        if self.thread and self.thread.is_alive():
            return
        self.sel = self.sel or selectors.DefaultSelector()
        if self.wake_r is None:
            self.wake_r, self.wake_w = socket.socketpair()
            self.wake_r.setblocking(False)
            self.sel.register(self.wake_r, selectors.EVENT_READ, None)
        self.thread = threading.Thread(target=self._serve, name="portspoof", daemon=True)
        self.thread.start()

    def _wake(self):
        try:
            if self.wake_w:
                self.wake_w.send(b"x")
        except OSError:
            pass

    def _serve(self):
        while True:
            try:
                events = self.sel.select(1.0)
            except (OSError, ValueError):
                time.sleep(0.2)
                continue
            for key, _ in events:
                if key.data is None:
                    try:
                        self.wake_r.recv(256)
                    except OSError:
                        pass
                    continue
                self._accept(key.fileobj, key.data)

    def _accept(self, sock, port):
        try:
            conn, addr = sock.accept()
        except OSError:
            return              # shut while waiting, or the client gave up
        with conn:
            try:
                conn.setblocking(False)
                conn.send(f"{self.label} port spoof tcp/{port}\r\n".encode("ascii", "replace"))
            except OSError:
                pass
        now = time.time()
        ip = _peer(addr)
        with self.lock:
            info = self.ports.get(port)
            if info:
                info["hits"] += 1
                info["last"], info["last_at"] = ip, now
            self.hits += 1
            self.last = (ip, port, now)
            self.version += 1


SPOOFER = Spoofer()
