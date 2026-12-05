"""TCP connect port scanner (no nmap needed) with banner grabbing and TLS certificate info."""
import asyncio
import re
import socket
import ssl
import subprocess
import threading
import time

SERVICES = {
    20: "ftp-data", 21: "ftp", 22: "ssh", 23: "telnet", 25: "smtp", 53: "dns", 67: "dhcp",
    69: "tftp", 80: "http", 88: "kerberos", 102: "s7comm", 110: "pop3", 111: "rpcbind",
    119: "nntp", 123: "ntp", 135: "msrpc", 137: "netbios-ns", 139: "netbios-ssn", 143: "imap",
    161: "snmp", 179: "bgp", 389: "ldap", 443: "https", 445: "smb", 464: "kpasswd",
    465: "smtps", 500: "isakmp", 502: "modbus", 513: "rlogin", 514: "syslog", 515: "lpd",
    548: "afp", 554: "rtsp", 587: "submission", 593: "rpc-http", 623: "ipmi", 631: "ipp",
    636: "ldaps", 873: "rsync", 902: "vmware", 990: "ftps", 993: "imaps", 995: "pop3s",
    1080: "socks", 1194: "openvpn", 1433: "mssql", 1521: "oracle", 1723: "pptp",
    1883: "mqtt", 1900: "upnp", 2049: "nfs", 2082: "cpanel", 2222: "ssh-alt", 2375: "docker",
    2376: "docker-tls", 3000: "http-dev", 3128: "squid", 3268: "ldap-gc", 3269: "ldaps-gc",
    3306: "mysql", 3389: "rdp", 3478: "stun", 4433: "https-alt", 4443: "https-alt",
    4500: "ipsec-nat", 4786: "cisco-smi", 5000: "upnp/http", 5001: "synology", 5060: "sip",
    5061: "sips", 5222: "xmpp", 5353: "mdns", 5432: "postgres", 5555: "adb", 5601: "kibana",
    5900: "vnc", 5985: "winrm", 5986: "winrm-tls", 6379: "redis", 6443: "kube-api",
    6667: "irc", 7000: "afs", 7070: "rtsp-alt", 7443: "https-alt", 8000: "http-alt",
    8008: "http-alt", 8080: "http-proxy", 8081: "http-alt", 8088: "http-alt",
    8291: "mikrotik", 8443: "https-alt", 8880: "http-alt", 8888: "http-alt",
    9000: "http-alt", 9090: "http-alt", 9100: "jetdirect", 9200: "elasticsearch",
    9443: "https-alt", 10000: "webmin", 11211: "memcached", 27017: "mongodb",
    37777: "dahua-dvr", 47808: "bacnet", 49152: "upnp", 50000: "sap", 62078: "iphone-sync",
}
COMMON = sorted(SERVICES)
TLS_PORTS = {443, 465, 636, 990, 993, 995, 2376, 3269, 4433, 4443, 5001, 5061, 5986, 6443,
             7443, 8443, 9443, 10000}
HTTP_PORTS = {80, 3000, 5000, 7070, 8000, 8008, 8080, 8081, 8088, 8880, 8888, 9000, 9090,
              9200, 5601}
PORT_SETS = [("Common", None), ("1–1024", (1, 1024)), ("All", (1, 65535)), ("Custom", "custom")]


def service(port):
    if port in SERVICES:
        return SERVICES[port]
    try:
        return socket.getservbyport(port, "tcp")
    except OSError:
        return ""


def parse_ports(spec, limit=65535):
    """'22,80,8000-8100' -> sorted unique list. Raises ValueError on bad input."""
    out = set()
    for part in re.split(r"[,\s]+", spec.strip()):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            a, b = int(a), int(b)
            if a > b:
                a, b = b, a
            # Clamp before expanding: "1-2000000000" must not build a two-billion-entry set.
            out.update(range(max(a, 1), min(b, limit) + 1))
        else:
            out.add(int(part))
    ports = sorted(p for p in out if 1 <= p <= limit)
    if not ports:
        raise ValueError("no valid ports")
    return ports


def clean_banner(b):
    t = b.decode("utf-8", "replace")
    t = "".join(c if c.isprintable() else " " for c in t)
    return re.sub(r"\s+", " ", t).strip()[:90]


def cert_info(host, port, timeout=3):
    """Return list of 'k: v' strings describing the TLS certificate (no verification)."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            with ctx.wrap_socket(s, server_hostname=host if not _is_ip(host) else None) as t:
                der = t.getpeercert(binary_form=True)
                ver = t.version()
    except Exception as e:
        return [f"TLS: {type(e).__name__}"]
    pem = ssl.DER_cert_to_PEM_cert(der)
    try:
        out = subprocess.run(["openssl", "x509", "-noout", "-subject", "-issuer", "-enddate",
                              "-ext", "subjectAltName", "-nameopt", "oneline"],
                             input=pem, capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return [f"TLS {ver}"]
    info = [f"TLS {ver}"]
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("subject="):
            m = re.search(r"CN\s*=\s*([^,/]+)", line)
            info.append("CN " + (m.group(1).strip() if m else line[8:]))
        elif line.startswith("issuer="):
            m = re.search(r"(?:O|CN)\s*=\s*([^,/]+)", line)
            info.append("issuer " + (m.group(1).strip() if m else line[7:]))
        elif line.startswith("notAfter="):
            exp = line.split("=", 1)[1]
            try:
                t = time.mktime(time.strptime(exp.replace(" GMT", ""), "%b %d %H:%M:%S %Y"))
                days = int((t - time.time()) / 86400)
                info.append(f"expires {time.strftime('%Y-%m-%d', time.localtime(t))}"
                            + (f" (EXPIRED {-days}d ago)" if days < 0 else f" ({days}d)"))
            except ValueError:
                info.append("expires " + exp)
        elif line.startswith("DNS:"):
            names = [n.strip()[4:] for n in line.split(",") if n.strip().startswith("DNS:")]
            if names:
                info.append("SAN " + ", ".join(names[:3]) + (" …" if len(names) > 3 else ""))
    return info


def _is_ip(h):
    try:
        socket.inet_pton(socket.AF_INET6 if ":" in h else socket.AF_INET, h)
        return True
    except OSError:
        return False


class PortScan(threading.Thread):
    def __init__(self, host, ports, timeout=0.8, concurrency=256, banners=True):
        super().__init__(daemon=True)
        self.host = host
        self.ports = ports
        self.timeout = timeout
        self.concurrency = concurrency
        self.banners = banners
        self.ip = None
        self.open = {}          # port -> {"service", "banner", "tls": [..]}
        self.closed = 0
        self.filtered = 0
        self.done_count = 0
        self.cancel = False
        self.finished = False
        self.error = None
        self.phase = "resolving"
        self.started = time.time()
        self.elapsed = 0.0
        self.version = 0

    def stop(self):
        self.cancel = True

    def run(self):
        try:
            infos = socket.getaddrinfo(self.host, None, 0, socket.SOCK_STREAM)
            infos.sort(key=lambda i: i[0] != socket.AF_INET)
            self.ip = infos[0][4][0]
        except socket.gaierror as e:
            self.error = f"cannot resolve {self.host}: {e.strerror}"
            self.finished = True
            self.version += 1
            return
        self.phase = "scanning"
        self.version += 1
        try:
            asyncio.run(self._scan())
            if self.banners and self.open and not self.cancel:
                self.phase = "banners"
                self.version += 1
                asyncio.run(self._grab_all())
        except Exception as e:
            self.error = str(e)
        self.elapsed = time.time() - self.started
        self.phase = "cancelled" if self.cancel else "done"
        self.finished = True
        self.version += 1

    async def _probe(self, sem, port):
        async with sem:
            if self.cancel:
                return
            try:
                r, w = await asyncio.wait_for(asyncio.open_connection(self.ip, port), self.timeout)
                w.close()
                self.open[port] = {"service": service(port), "banner": "", "tls": []}
                self.version += 1
            except ConnectionRefusedError:
                self.closed += 1
            except (asyncio.TimeoutError, OSError):
                self.filtered += 1
            finally:
                self.done_count += 1

    async def _scan(self):
        sem = asyncio.Semaphore(self.concurrency)
        # schedule in chunks so a 65535-port scan doesn't create every task up front
        chunk = 2048
        for i in range(0, len(self.ports), chunk):
            if self.cancel:
                break
            await asyncio.gather(*(self._probe(sem, p) for p in self.ports[i:i + chunk]))

    async def _grab(self, port):
        info = self.open[port]
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(self.ip, port), 2)
            if port in HTTP_PORTS:
                w.write(f"HEAD / HTTP/1.0\r\nHost: {self.host}\r\nUser-Agent: netmon\r\n\r\n".encode())
                await w.drain()
            data = await asyncio.wait_for(r.read(512), 2.5)
            w.close()
            if data.startswith(b"HTTP/"):
                lines = data.decode("latin-1", "replace").split("\r\n")
                srv = next((l.split(":", 1)[1].strip() for l in lines
                            if l.lower().startswith("server:")), "")
                info["banner"] = lines[0][9:].strip() + (f" · {srv}" if srv else "")
            elif data:
                info["banner"] = clean_banner(data)
        except (asyncio.TimeoutError, OSError):
            pass
        if port in TLS_PORTS:
            info["tls"] = await asyncio.get_running_loop().run_in_executor(
                None, cert_info, self.host if not _is_ip(self.host) else self.ip, port)
        self.version += 1

    async def _grab_all(self):
        ports = sorted(self.open)[:64]
        await asyncio.gather(*(self._grab(p) for p in ports))
