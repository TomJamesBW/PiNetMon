"""Cloud checks: NTP time sources, NAT behaviour (STUN), Microsoft 365 / Teams readiness,
Meraki cloud reachability, proxy / captive-portal / TLS-inspection detection and outbound
(egress) port filtering.

All of them run through diagnostics.run() and report result cards like the other
diagnostics. Nothing on the Pi is reconfigured; every probe is a short UDP or TCP
exchange from the selected interface.
"""
import ipaddress
import os
import re
import socket
import ssl
import statistics
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from .. import netutil as N, theme as T
from .diagnostics import Cancelled, command, context, public_ip_info, resolve, result

SO_BINDTODEVICE = getattr(socket, 'SO_BINDTODEVICE', 25)


def check_cancel(job):
    if job.cancel:
        raise Cancelled()


def udp_socket(iface, source):
    """UDP socket leaving through `iface` from `source` (binding the device needs root)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, SO_BINDTODEVICE, iface.encode() + b'\0')
    except OSError:
        pass                    # not root: the source address still selects the route
    sock.bind((str(source), 0))
    return sock


def split_host_port(spec, default_port):
    spec = spec.strip()
    m = re.fullmatch(r'\[?([^\]]+?)\]?(?::(\d{1,5}))?', spec)
    if not m:
        return spec, default_port
    port = int(m.group(2)) if m.group(2) else default_port
    return m.group(1), port if 0 < port < 65536 else default_port


def lookup(job, host, source):
    """IPv4 address for host (an address is returned unchanged)."""
    if N.is_ip(host):
        return host if ':' not in host else None
    return resolve(job, host, source)


# --- NTP -------------------------------------------------------------------------------------
NTP_DELTA = 2208988800                     # 1900-01-01 to 1970-01-01
PUBLIC_NTP = ('time.cloudflare.com', 'pool.ntp.org', 'time.windows.com', 'time.google.com')
KISS_CODES = {'RATE': 'Rate limited (kiss-o\'-death)', 'DENY': 'Access denied (kiss-o\'-death)',
              'RSTR': 'Access restricted (kiss-o\'-death)'}


def to_ntp(t):
    whole = int(t) + NTP_DELTA
    return struct.pack('!II', whole & 0xFFFFFFFF, int((t % 1) * 2**32) & 0xFFFFFFFF)


def from_ntp(b):
    sec, frac = struct.unpack('!II', b)
    return sec - NTP_DELTA + frac / 2**32


def parse_ntp(data, t1, t4):
    """Fields of an NTP server reply; offset/delay per RFC 5905 (seconds)."""
    if len(data) < 48:
        raise ValueError('short NTP reply')
    li, vn, mode = data[0] >> 6, (data[0] >> 3) & 7, data[0] & 7
    stratum = data[1]
    raw_ref = data[12:16]
    if stratum <= 1:
        refid = raw_ref.rstrip(b'\0').decode('ascii', 'replace')
    else:
        refid = socket.inet_ntoa(raw_ref)
    t2, t3 = from_ntp(data[32:40]), from_ntp(data[40:48])
    return dict(li=li, version=vn, mode=mode, stratum=stratum, refid=refid,
                offset=((t2 - t1) + (t3 - t4)) / 2, delay=(t4 - t1) - (t3 - t2))


def ntp_query(sock, ip, timeout=2.0, port=123):
    packet = bytearray(48)
    packet[0] = (0 << 6) | (4 << 3) | 3          # no leap warning, version 4, client
    t1 = time.time()
    stamp = to_ntp(t1)
    packet[40:48] = stamp
    sock.sendto(bytes(packet), (ip, port))
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        sock.settimeout(remaining)
        try:
            data, peer = sock.recvfrom(512)
        except socket.timeout:
            return None
        t4 = time.time()
        if peer[0] == ip and len(data) >= 48 and data[24:32] == stamp:
            return parse_ntp(data, t1, t4)


def configured_ntp_servers(job):
    """Servers this Pi is set to use (chrony or systemd-timesyncd), best effort."""
    names = []
    if N.have('chronyc'):
        rc, out = command(job, ['chronyc', '-n', '-c', 'sources'], 4)
        if rc == 0:
            for line in out.splitlines():
                parts = line.split(',')
                if len(parts) > 2 and parts[0] == '^':
                    names.append(parts[2])
    if not names and N.have('timedatectl'):
        rc, out = command(job, ['timedatectl', 'show-timesync', '-p', 'ServerName',
                                '-p', 'LinkNTPServers', '-p', 'SystemNTPServers'], 4)
        if rc == 0:
            for line in out.splitlines():
                _, _, value = line.partition('=')
                names.extend(value.split())
    seen, out = set(), []
    for n in names:
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out[:3]


def local_sync(job):
    if not N.have('timedatectl'):
        return None
    rc, out = command(job, ['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'], 4)
    if rc != 0:
        return None
    return out.strip().lower() == 'yes'


def fmt_offset(seconds):
    a = abs(seconds)
    if a >= 120:
        return f'{seconds / 60:+.1f} min'
    if a >= 1:
        return f'{seconds:+.2f} s'
    return f'{seconds * 1000:+.1f} ms'


def ntp(job, iface, target):
    address = context(job, iface)
    if address is None:
        return
    sources = []                                       # (label, host)
    if target.strip():
        host, _ = split_host_port(target, 123)
        sources.append(('Your server', host))
    gateway = N.default_gateway(iface)
    if gateway:
        sources.append(('Gateway', gateway))
    for name in configured_ntp_servers(job):
        sources.append(('This Pi\'s server', name))
    for name in PUBLIC_NTP:
        sources.append(('Public', name))
    seen, unique = set(), []
    for label, host in sources:
        if host.lower() not in seen:
            seen.add(host.lower())
            unique.append((label, host))

    replies = []                                       # (label, host, ip, reply)
    sock = udp_socket(iface, address.ip)
    try:
        for label, host in unique:
            check_cancel(job)
            ip = lookup(job, host, address.ip)
            if not ip:
                result(job, f'{label}: {host}', 'Name not resolved', 'Check DNS', 'unknown')
                continue
            job.emit(f'NTP query to {host} ({ip}) UDP 123', T.DIM)
            reply = ntp_query(sock, ip)
            if reply is None and label in ('Public', 'Your server'):
                reply = ntp_query(sock, ip)             # one retry for distant servers
            replies.append((label, host, ip, reply))
    finally:
        sock.close()

    good = [r for r in replies if r[3] and r[3]['li'] != 3 and 1 <= r[3]['stratum'] <= 15]
    public_good = [r for r in good if r[0] == 'Public']
    consensus = None
    basis = public_good if len(public_good) >= 2 else good
    if len(basis) >= 2:
        consensus = statistics.median(r[3]['offset'] for r in basis)

    # This Pi's clock against the consensus of the servers that answered.
    synced = local_sync(job)
    if consensus is not None:
        a = abs(consensus)
        state = 'pass' if a < 0.5 else 'unknown' if a < 300 else 'fail'
        note = {'pass': 'Agrees with the time servers',
                'unknown': 'Off by more than half a second',
                'fail': 'More than 5 minutes out: Kerberos / AD sign-in would fail'}[state]
        result(job, 'This Pi\'s clock', fmt_offset(-consensus) + ' vs servers', note, state)
    if synced is not None:
        result(job, 'Pi time sync', 'Synchronised' if synced else 'Not synchronised',
               'systemd/chrony status', 'pass' if synced else 'unknown')

    for label, host, ip, reply in replies:
        title = f'{label}: {host}' if host != ip else f'{label}: {ip}'
        if reply is None:
            state = 'fail' if label in ('Public', 'Your server') else 'unknown'
            detail = ('No NTP service here (normal for many routers)' if label == 'Gateway'
                      else 'No reply on UDP 123: blocked, or not an NTP server')
            result(job, title, 'No reply', detail, state)
            continue
        if reply['stratum'] == 0 and reply['refid'] in KISS_CODES:
            result(job, title, KISS_CODES[reply['refid']], ip, 'fail')
            continue
        if reply['li'] == 3 or reply['stratum'] == 0 or reply['stratum'] >= 16:
            result(job, title, 'Not synchronised', f'Stratum {reply["stratum"]}; server has no good time source', 'fail')
            continue
        delay = f'{reply["delay"] * 1000:.0f} ms'
        detail = f'Stratum {reply["stratum"]} · ref {reply["refid"] or "?"} · delay {delay}'
        if consensus is None:
            result(job, title, fmt_offset(reply['offset']) + ' vs Pi', detail, 'pass')
            continue
        drift = reply['offset'] - consensus
        a = abs(drift)
        state = 'pass' if a < 0.1 else 'unknown' if a < 1 else 'fail'
        value = 'Agrees' if state == 'pass' else fmt_offset(drift) + ' vs others'
        result(job, title, value, detail, state)

    if replies and not any(r[3] for r in replies if r[0] == 'Public'):
        result(job, 'Public NTP', 'No public server answered',
               'Outbound UDP 123 looks blocked; devices need an internal time source', 'fail')


# --- STUN / NAT --------------------------------------------------------------------------------
STUN_MAGIC = 0x2112A442
STUN_SERVERS = ('stun.l.google.com:19302', 'stun1.l.google.com:19302', 'stun.cloudflare.com:3478')


def stun_request(tid, method=0x0001, attrs=b''):
    return struct.pack('!HHI', method, len(attrs), STUN_MAGIC) + tid + attrs


def parse_stun(data, tid):
    """(mapped_ip, mapped_port) from a STUN response with transaction `tid`.
    Returns ('', 0) for a matching response without an address (e.g. an error reply),
    or None if the datagram isn't a reply to `tid`."""
    if len(data) < 20:
        return None
    mtype, length, magic = struct.unpack('!HHI', data[:8])
    if magic != STUN_MAGIC or data[8:20] != tid or mtype & 0xC000:
        return None
    if mtype & 0x0110 not in (0x0100, 0x0110):      # only success / error responses
        return None
    pos, end = 20, min(len(data), 20 + length)
    found = None
    while pos + 4 <= end:
        atype, alen = struct.unpack('!HH', data[pos:pos + 4])
        value = data[pos + 4:pos + 4 + alen]
        if atype in (0x0020, 0x8020) and len(value) >= 8 and value[1] == 1:
            port = struct.unpack('!H', value[2:4])[0] ^ (STUN_MAGIC >> 16)
            ip = struct.unpack('!I', value[4:8])[0] ^ STUN_MAGIC
            return socket.inet_ntoa(struct.pack('!I', ip)), port
        if atype == 0x0001 and len(value) >= 8 and value[1] == 1 and found is None:
            found = (socket.inet_ntoa(value[4:8]), struct.unpack('!H', value[2:4])[0])
        pos += 4 + alen + (-alen % 4)
    return found or ('', 0)


def stun_exchange(sock, ip, port, timeout=1.5, tries=2, allocate=False):
    """Send STUN Binding (and optionally TURN Allocate) requests; return
    ((mapped_ip, mapped_port), rtt_ms) or None when nothing answered."""
    for _ in range(tries):
        packets = []
        tid = os.urandom(12)
        packets.append((tid, stun_request(tid)))
        if allocate:
            atid = os.urandom(12)
            # REQUESTED-TRANSPORT: UDP (17). An unauthenticated Allocate gets a 401 error
            # reply from a TURN relay, which still proves the UDP path works.
            packets.append((atid, stun_request(atid, 0x0003, struct.pack('!HHB3x', 0x0019, 4, 17))))
        t0 = time.monotonic()
        for _, pkt in packets:
            sock.sendto(pkt, (ip, port))
        deadline = t0 + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            try:
                data, peer = sock.recvfrom(2048)
            except socket.timeout:
                break
            if peer[0] != ip:
                continue
            for tid, _ in packets:
                mapped = parse_stun(data, tid)
                if mapped is not None:
                    return mapped, (time.monotonic() - t0) * 1000
    return None


def nat(job, iface, target):
    address = context(job, iface)
    if address is None:
        return
    specs = [target.strip()] if target.strip() else []
    specs += [s for s in STUN_SERVERS if s != target.strip()]
    servers, seen = [], set()
    for spec in specs:
        check_cancel(job)
        host, port = split_host_port(spec, 3478)
        ip = lookup(job, host, address.ip)
        if not ip:
            result(job, f'STUN {host}', 'Name not resolved', 'Check DNS', 'unknown')
            continue
        if ip not in seen:
            seen.add(ip)
            servers.append((host, ip, port))
    if not servers:
        result(job, 'STUN', 'No servers to test', 'DNS is needed to find public STUN servers', 'fail')
        return

    sock = udp_socket(iface, address.ip)
    local_port = sock.getsockname()[1]
    result(job, 'Local UDP socket', f'{address.ip}:{local_port}', iface, 'pass')
    mappings = []
    try:
        for host, ip, port in servers:
            check_cancel(job)
            job.emit(f'STUN binding to {host} ({ip}:{port}) from port {local_port}', T.DIM)
            got = stun_exchange(sock, ip, port)
            if got is None or not got[0][0]:
                result(job, f'STUN {host}', 'No reply', f'{ip} UDP {port}', 'unknown')
                continue
            (mip, mport), rtt = got
            mappings.append((host, mip, mport))
            result(job, f'Seen by {host}', f'{mip}:{mport}', f'{rtt:.0f} ms round trip', 'pass')
    finally:
        sock.close()

    if not mappings:
        result(job, 'UDP to the internet', 'No STUN replies',
               'Outbound UDP looks blocked or filtered. Teams media falls back to TCP 443 and '
               'Meraki AutoVPN cannot form direct tunnels.', 'fail')
        return
    try:
        if ipaddress.IPv4Address(str(address.ip)) in ipaddress.IPv4Network('100.64.0.0/10'):
            result(job, 'Carrier-grade NAT', 'This link uses 100.64/10',
                   'Another NAT layer at the ISP: inbound and peer-to-peer UDP are limited', 'unknown')
    except ValueError:
        pass
    ips = {m[1] for m in mappings}
    ports = {m[2] for m in mappings}
    if mappings[0][1] == str(address.ip):
        result(job, 'NAT', 'None', 'This interface has a public address', 'pass')
    elif len(mappings) < 2:
        result(job, 'NAT behaviour', 'Inconclusive', 'Only one STUN server answered; two are needed to compare')
    elif len(ips) > 1:
        result(job, 'NAT behaviour', 'Public address changes',
               'Different destinations saw different public IPs (load-balanced WAN or a '
               'carrier NAT pool). Peer-to-peer UDP and VPN hole-punching are unreliable.', 'fail')
    elif len(ports) > 1:
        result(job, 'NAT behaviour', 'Symmetric (unfriendly)',
               'The public port changes per destination. Meraki AutoVPN reports this as '
               '"Unfriendly" NAT; Teams and other peer-to-peer media must use relays. '
               'Fix with a static/1:1 NAT or a fixed source-port rule upstream.', 'fail')
    else:
        result(job, 'NAT behaviour', 'Endpoint-independent (friendly)',
               'Same public address and port for every destination: UDP hole-punching works '
               '(Meraki AutoVPN, Teams direct media).', 'pass')
        if mappings[0][2] == local_port:
            job.emit('The NAT kept the original source port (port preservation)', T.DIM)

    info = public_ip_info(job, iface)
    if info and info.get('ip'):
        same = info['ip'] in ips
        result(job, 'HTTPS (TCP) public IP', info['ip'],
               'Same as UDP' if same else 'Differs from UDP: TCP and UDP leave by different routes/WANs',
               'pass' if same else 'unknown')


# --- Microsoft 365 / Teams -----------------------------------------------------------------------
M365_HOSTS = (
    ('Sign-in (Entra ID)', 'login.microsoftonline.com'),
    ('Exchange Online', 'outlook.office365.com'),
    ('Teams', 'teams.microsoft.com'),
    ('Microsoft 365 portal', 'www.office.com'),
    ('Microsoft Graph', 'graph.microsoft.com'),
)
TEAMS_RELAY = 'worldaz.tr.teams.microsoft.com'
TEAMS_PORTS = ((3478, 'STUN / control'), (3479, 'Audio'), (3480, 'Video'), (3481, 'Screen sharing'))
MICROSOFT_ISSUERS = ('microsoft', 'digicert')


def tenant_name(target):
    """'contoso', 'contoso.onmicrosoft.com', 'contoso.sharepoint.com' or a URL -> 'contoso'."""
    t = target.strip().lower()
    t = re.sub(r'^https?://', '', t).split('/')[0]
    t = re.sub(r'(-my)?\.sharepoint\.com$', '', t)
    t = re.sub(r'\.(mail\.)?onmicrosoft\.com$', '', t)
    return t if re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', t) else ''


def issuer_of(der):
    try:
        out = subprocess.run(['openssl', 'x509', '-inform', 'der', '-noout', '-issuer'],
                             input=der, capture_output=True, timeout=5).stdout.decode(errors='replace')
    except (OSError, subprocess.SubprocessError):
        return ''
    m = re.search(r'O\s*=\s*([^,/\n]+)', out)
    return (m.group(1) if m else out.replace('issuer=', '')).strip()


def tls_probe(iface, source, ip, host, timeout=4):
    """TCP + TLS to ip:443 with SNI host. Returns dict(connect_ms, ok, issuer, error)."""
    info = dict(connect_ms=None, ok=False, issuer='', error='')

    def connect():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.setsockopt(socket.SOL_SOCKET, SO_BINDTODEVICE, iface.encode() + b'\0')
        except OSError:
            pass
        sock.bind((str(source), 0))
        t0 = time.monotonic()
        sock.connect((ip, 443))
        return sock, (time.monotonic() - t0) * 1000

    try:
        sock, info['connect_ms'] = connect()
    except OSError as e:
        info['error'] = str(e) or 'connection failed'
        return info
    ctx = ssl.create_default_context()
    try:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert()
            org = ''
            for rdn in cert.get('issuer', ()):
                for key, value in rdn:
                    if key == 'organizationName':
                        org = value
            info['issuer'] = org
            info['ok'] = True
            return info
    except ssl.SSLCertVerificationError as e:
        info['error'] = e.verify_message or 'certificate not trusted'
    except (ssl.SSLError, OSError) as e:
        info['error'] = str(e) or 'TLS handshake failed'
        return info
    # Not trusted: look at who signed it (an inspecting firewall re-signs with its own CA).
    try:
        sock, _ = connect()
        raw = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        raw.check_hostname = False
        raw.verify_mode = ssl.CERT_NONE
        with raw.wrap_socket(sock, server_hostname=host) as tls:
            info['issuer'] = issuer_of(tls.getpeercert(binary_form=True) or b'')
    except (ssl.SSLError, OSError):
        pass
    return info


def m365(job, iface, target):
    address = context(job, iface)
    if address is None:
        return
    hosts = list(M365_HOSTS)
    tenant = tenant_name(target)
    if target.strip() and not tenant:
        result(job, 'Tenant', 'Not recognised', 'Enter the tenant name, e.g. contoso', 'unknown')
    if tenant:
        hosts += [('SharePoint', f'{tenant}.sharepoint.com'), ('OneDrive', f'{tenant}-my.sharepoint.com')]
    inspected, slow = [], []
    for label, host in hosts:
        check_cancel(job)
        ip = resolve(job, host, address.ip)
        if not ip:
            result(job, label, 'DNS failed', host, 'fail')
            continue
        job.emit(f'TLS to {host} ({ip}:443)', T.DIM)
        info = tls_probe(iface, address.ip, ip, host)
        if info['connect_ms'] is None:
            result(job, label, 'No connection', f'{host}: {info["error"]}', 'fail')
            continue
        ms = info['connect_ms']
        if not info['ok']:
            if info['issuer']:
                inspected.append(info['issuer'])
                result(job, label, 'TLS inspected', f'Re-signed by {info["issuer"]} · {host}', 'fail')
            else:
                result(job, label, 'TLS failed', f'{host}: {info["error"]}', 'fail')
            continue
        if info['issuer'] and not any(k in info['issuer'].lower() for k in MICROSOFT_ISSUERS):
            inspected.append(info['issuer'])
            result(job, label, 'TLS inspected', f'Signed by {info["issuer"]} (trusted by this Pi) · {host}', 'fail')
            continue
        state = 'pass' if ms < 100 else 'unknown'
        if ms >= 100:
            slow.append(label)
        result(job, label, f'{ms:.0f} ms · TLS OK', f'{host} · {info["issuer"] or "certificate verified"}', state)

    # Teams media: UDP to the transport relay on each media port, then TCP 443 fallback.
    check_cancel(job)
    relay_ip = resolve(job, TEAMS_RELAY, address.ip)
    udp_ok = []
    if not relay_ip:
        result(job, 'Teams media relay', 'DNS failed', TEAMS_RELAY, 'fail')
    else:
        sock = udp_socket(iface, address.ip)
        try:
            for port, name in TEAMS_PORTS:
                check_cancel(job)
                job.emit(f'UDP {port} ({name}) to {TEAMS_RELAY} ({relay_ip})', T.DIM)
                got = stun_exchange(sock, relay_ip, port, timeout=1.5, tries=2, allocate=True)
                if got:
                    udp_ok.append(port)
                    result(job, f'Teams UDP {port}', f'Reply in {got[1]:.0f} ms', name, 'pass')
                else:
                    result(job, f'Teams UDP {port}', 'No reply', f'{name}: blocked, or the relay ignored the probe', 'unknown')
        finally:
            sock.close()
        info = tls_probe(iface, address.ip, relay_ip, TEAMS_RELAY)
        if info['connect_ms'] is not None:
            result(job, 'Teams relay TCP 443', f'{info["connect_ms"]:.0f} ms', 'Fallback path when UDP is blocked', 'pass')
        else:
            result(job, 'Teams relay TCP 443', 'No connection', info['error'], 'fail')

    # Summary first-line verdicts, in the order an engineer would act on them.
    if inspected:
        result(job, 'Verdict: TLS inspection', 'Bypass for Microsoft 365',
               f'Inspected by {inspected[0]}. Microsoft recommends excluding Optimize/Allow '
               'endpoints from SSL inspection.', 'fail')
    if relay_ip and not udp_ok:
        result(job, 'Verdict: Teams media', 'Will fall back to TCP',
               'No UDP replies on 3478-3481. Allow outbound UDP 3478-3481 to Microsoft '
               '(13.107.64.0/18, 52.112.0.0/14, 52.122.0.0/15) for good call quality.', 'unknown')
    if slow:
        result(job, 'Verdict: latency', 'Over 100 ms to ' + ', '.join(slow[:2]),
               'Check for a distant internet breakout, proxy or VPN hairpin', 'unknown')
    failed = [r for r in job.results if r['colour'] == T.BAD and not r['title'].startswith('Verdict')]
    if not any(r['title'].startswith('Verdict') for r in job.results) and not failed:
        result(job, 'Verdict', 'Ready for Microsoft 365',
               'Services reachable, TLS not inspected, Teams media has UDP', 'pass')
    # Verdicts lead the card view; the per-service evidence follows.
    verdicts = [r for r in job.results if r['title'].startswith('Verdict')]
    job.results = verdicts + [r for r in job.results if not r['title'].startswith('Verdict')]


# --- shared TCP probe -------------------------------------------------------------------------
def tcp_probe(iface, source, ip, port, timeout=3.0, send=None, read=0):
    """One TCP connection from `source` via `iface`.

    Returns dict(state, ms, reply, error); state is 'open', 'refused', 'timeout' or
    'error'. With `send`, those bytes are written after connecting and up to `read`
    bytes of the answer are kept in `reply`."""
    out = dict(state='error', ms=None, reply=b'', error='')
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        try:
            sock.setsockopt(socket.SOL_SOCKET, SO_BINDTODEVICE, iface.encode() + b'\0')
        except OSError:
            pass
        sock.bind((str(source), 0))
        t0 = time.monotonic()
        try:
            sock.connect((ip, port))
        except socket.timeout:
            out['state'] = 'timeout'
            return out
        except ConnectionRefusedError:
            out.update(state='refused', ms=(time.monotonic() - t0) * 1000)
            return out
        except OSError as e:
            out['error'] = e.strerror or str(e)
            return out
        out.update(state='open', ms=(time.monotonic() - t0) * 1000)
        if send:
            try:
                sock.sendall(send)
                sock.settimeout(2.5)
                data = b''
                while len(data) < read:
                    chunk = sock.recv(read - len(data))
                    if not chunk:
                        break
                    data += chunk
                out['reply'] = data
            except OSError:
                pass
        return out
    finally:
        sock.close()


def stun_nat_type(job, iface, address):
    """(verdict, detail, state) for the NAT on this path, from public STUN servers."""
    servers = []
    for spec in STUN_SERVERS:
        check_cancel(job)
        host, port = split_host_port(spec, 3478)
        ip = lookup(job, host, address.ip)
        if ip and ip not in [s[1] for s in servers]:
            servers.append((host, ip, port))
    sock = udp_socket(iface, address.ip)
    seen = []
    try:
        for host, ip, port in servers:
            check_cancel(job)
            job.emit(f'STUN binding to {host} ({ip}:{port})', T.DIM)
            got = stun_exchange(sock, ip, port)
            if got and got[0][0]:
                seen.append(got[0])
    finally:
        sock.close()
    if not seen:
        return 'No UDP replies', 'Outbound UDP looks blocked: AutoVPN cannot form direct tunnels', 'fail'
    if seen[0][0] == str(address.ip):
        return 'No NAT', 'This interface has a public address', 'pass'
    if len(seen) < 2:
        return 'Inconclusive', 'Only one STUN server answered', 'unknown'
    if len({s[0] for s in seen}) > 1:
        return 'Unfriendly', 'The public IP changes per destination (load-balanced WAN or carrier NAT pool)', 'fail'
    if len({s[1] for s in seen}) > 1:
        return 'Unfriendly', 'Symmetric NAT: the public port changes per destination. Use 1:1 NAT or a fixed source port upstream.', 'fail'
    return 'Friendly', f'Same public address and port for every destination ({seen[0][0]})', 'pass'


def lead_with_verdicts(job):
    verdicts = [r for r in job.results if r['title'].startswith('Verdict')]
    job.results = verdicts + [r for r in job.results if not r['title'].startswith('Verdict')]


# --- Meraki cloud ------------------------------------------------------------------------------
MERAKI_DASHBOARD = 'dashboard.meraki.com'
MERAKI_API = 'api.meraki.com'
# Published Meraki cloud ranges (Help > Firewall info lists the ones each organisation uses).
MERAKI_NETS = ('209.206.48.0/20', '216.157.128.0/20', '158.115.128.0/19',
               '108.161.147.0/24', '199.231.78.0/24', '64.62.142.0/24')
MERAKI_TCP = ((443, 'Cloud (HTTPS)'), (80, 'Backup cloud, firmware'),
              (7734, 'Backup cloud connection'), (7752, 'Backup firmware downloads'))


def in_meraki_range(ip):
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return any(a in ipaddress.IPv4Network(n) for n in MERAKI_NETS)


def meraki(job, iface, target):
    address = context(job, iface)
    if address is None:
        return
    problems = []
    check_cancel(job)
    dash_ip = resolve(job, MERAKI_DASHBOARD, address.ip)
    if not dash_ip:
        result(job, 'DNS', 'dashboard.meraki.com not resolved',
               'Meraki devices need DNS that resolves Meraki hostnames', 'fail')
        problems.append('DNS')
    else:
        where = 'Meraki-owned address' if in_meraki_range(dash_ip) else 'Outside the published Meraki ranges'
        result(job, 'DNS', dash_ip, f'{MERAKI_DASHBOARD} · {where}', 'pass')
        for host in (MERAKI_DASHBOARD, MERAKI_API):
            check_cancel(job)
            ip = dash_ip if host == MERAKI_DASHBOARD else resolve(job, host, address.ip)
            if not ip:
                result(job, host, 'DNS failed', '', 'fail')
                continue
            job.emit(f'TLS to {host} ({ip}:443)', T.DIM)
            info = tls_probe(iface, address.ip, ip, host)
            if info['connect_ms'] is None:
                result(job, host, 'No connection', info['error'], 'fail')
                problems.append('HTTPS')
            elif not info['ok']:
                if info['issuer']:
                    result(job, host, 'TLS inspected', f'Re-signed by {info["issuer"]}', 'fail')
                    problems.append('inspection')
                else:
                    result(job, host, 'TLS failed', info['error'], 'fail')
                    problems.append('HTTPS')
            else:
                result(job, host, f'{info["connect_ms"]:.0f} ms · TLS OK', info['issuer'] or 'certificate verified', 'pass')

    # Backup cloud ports: TCP to the given Meraki cloud address, else the dashboard's.
    spec = target.strip()
    port_ip = None
    if spec:
        port_ip = lookup(job, spec, address.ip)
        if not port_ip:
            result(job, 'Cloud address', 'Not resolved', spec, 'fail')
    else:
        port_ip = dash_ip
    blocked = []
    if port_ip:
        label = spec or MERAKI_DASHBOARD
        job.emit(f'TCP ports to {label} ({port_ip})', T.HEAD)
        for port, name in MERAKI_TCP:
            check_cancel(job)
            r = tcp_probe(iface, address.ip, port_ip, port)
            if r['state'] == 'open':
                result(job, f'TCP {port}', f'Open · {r["ms"]:.0f} ms', name, 'pass')
            elif r['state'] == 'refused':
                result(job, f'TCP {port}', 'Refused', f'{name}: the host or a firewall reset it', 'unknown')
            elif r['state'] == 'timeout':
                result(job, f'TCP {port}', 'No answer', f'{name}: likely blocked outbound', 'fail')
                blocked.append(port)
            else:
                result(job, f'TCP {port}', 'Failed', f'{name}: {r["error"]}', 'fail')
                blocked.append(port)
    job.emit('UDP 7351 (the main device tunnel) cannot be confirmed from a non-Meraki device. '
             'A device status of "using the backup cloud connection" means it is blocked.', T.DIM)

    # NTP: Meraki devices use pool.ntp.org.
    check_cancel(job)
    ntp_ip = resolve(job, 'pool.ntp.org', address.ip)
    if ntp_ip:
        sock = udp_socket(iface, address.ip)
        try:
            reply = ntp_query(sock, ntp_ip)
        finally:
            sock.close()
        if reply and reply['stratum'] != 0:
            result(job, 'NTP (pool.ntp.org)', 'Reply', f'UDP 123 · {ntp_ip} · stratum {reply["stratum"]}', 'pass')
        else:
            result(job, 'NTP (pool.ntp.org)', 'No reply', 'Meraki devices need UDP 123 to pool.ntp.org', 'fail')
            problems.append('NTP')
    else:
        result(job, 'NTP (pool.ntp.org)', 'DNS failed', '', 'fail')
        problems.append('NTP')

    # AutoVPN: direct tunnels need a NAT that keeps one public port.
    check_cancel(job)
    value, detail, state = stun_nat_type(job, iface, address)
    result(job, 'AutoVPN NAT', value, detail, state)

    if 'inspection' in problems:
        result(job, 'Verdict: TLS inspection', 'Bypass Meraki',
               'Exclude *.meraki.com and the Meraki cloud ranges from SSL inspection', 'fail')
    if blocked:
        result(job, 'Verdict: backup ports', 'Blocked: TCP ' + ', '.join(map(str, blocked)),
               'Allow TCP 80, 443, 7734, 7752 and UDP 7351 to the ranges in Help > Firewall info', 'fail')
    if state == 'fail':
        result(job, 'Verdict: AutoVPN', 'Unfriendly NAT', detail, 'fail')
    if not any(r['title'].startswith('Verdict') for r in job.results):
        if problems:
            result(job, 'Verdict', 'Problems found', ', '.join(dict.fromkeys(problems)), 'fail')
        else:
            result(job, 'Verdict', 'Ready for Meraki', 'Dashboard, backup ports, NTP and NAT all OK', 'pass')
    lead_with_verdicts(job)


# --- Proxy / captive portal / TLS inspection ----------------------------------------------------
CAPTIVE_PROBES = (('http://connectivitycheck.gstatic.com/generate_204', 204, ''),
                  ('http://www.msftconnecttest.com/connecttest.txt', 200, 'Microsoft Connect Test'))
PROXY_HEADERS = ('via', 'x-cache', 'x-cache-lookup', 'x-squid-error', 'proxy-connection',
                 'x-bluecoat-via', 'x-forwarded-for', 'x-proxy-id', 'x-zscaler-transaction-id',
                 'x-fortigate', 'x-iwsaas', 'x-websense')
TLS_SITES = ('www.google.com', 'www.microsoft.com', 'www.cloudflare.com', 'github.com', 'www.wikipedia.org')
PUBLIC_CAS = ('google trust', 'digicert', "let's encrypt", 'internet security research', 'sectigo',
              'comodo', 'usertrust', 'globalsign', 'amazon', 'microsoft', 'cloudflare', 'entrust',
              'godaddy', 'starfield', 'baltimore', 'zerossl', 'certum', 'unizeto', 'identrust',
              'ssl.com', 'buypass', 'apple', 'actalis', 'harica', 'telia', 'swisssign', 't-systems',
              'quovadis', 'geotrust', 'thawte', 'rapidssl', 'gts', 'isrg', 'wosign', 'trustasia',
              'gandi', 'network solutions', 'e-tugra', 'secom', 'izenpe', 'firmaprofesional')


def is_public_ca(issuer):
    i = issuer.lower()
    return any(k in i for k in PUBLIC_CAS)


def http_get(job, iface, url, timeout=6):
    """(status, headers{lower: value}, body) for a plain fetch without redirects or proxies."""
    rc, out = command(job, ['curl', '-4', '--interface', iface, '--noproxy', '*', '--silent',
                            '--show-error', '--include', '--max-time', str(timeout),
                            '--max-filesize', '65536', '--', url], timeout + 1)
    if rc != 0:
        return None, {}, ''
    head, _, body = out.replace('\r\n', '\n').partition('\n\n')
    lines = head.split('\n')
    m = re.match(r'HTTP/\S+\s+(\d{3})', lines[0] if lines else '')
    if not m:
        return None, {}, ''
    headers = {}
    for line in lines[1:]:
        k, sep, v = line.partition(':')
        if sep:
            headers[k.strip().lower()] = v.strip()
    return int(m.group(1)), headers, body


def trace_ip(body):
    m = re.search(r'^ip=(\S+)', body, re.M)
    return m.group(1) if m else ''


def proxy(job, iface, target):
    address = context(job, iface)
    if address is None:
        return
    findings = []

    # 1. Captive portal: these URLs answer with a fixed reply unless something intercepts.
    portal = None
    for url, code, text in CAPTIVE_PROBES:
        check_cancel(job)
        host = url.split('/')[2]
        status, headers, body = http_get(job, iface, url)
        if status is None:
            result(job, f'HTTP {host}', 'No response', 'TCP 80 blocked, or DNS failed', 'unknown')
            continue
        if 300 <= status < 400 and headers.get('location'):
            loc = headers['location']
            portal = re.sub(r'^https?://', '', loc).split('/')[0]
            result(job, f'HTTP {host}', f'Redirected ({status})', f'To {portal}: a captive portal', 'fail')
        elif status == code and (not text or text in body):
            result(job, f'HTTP {host}', 'Expected answer', f'HTTP {status}, not intercepted', 'pass')
        else:
            portal = portal or host
            result(job, f'HTTP {host}', f'Different answer (HTTP {status})',
                   'A portal or filter replied instead of the real server', 'fail')
        hits = [h for h in PROXY_HEADERS if h in headers]
        if hits:
            findings.append(('proxy', f'{hits[0]}: {headers[hits[0]]}'[:80]))
            result(job, 'Proxy headers', ', '.join(hits), f'Added on the way to {host}', 'unknown')
    if portal:
        findings.append(('portal', portal))

    # 2. Does plain HTTP leave by the same public address as HTTPS? A difference means a proxy.
    check_cancel(job)
    _, _, b1 = http_get(job, iface, 'http://www.cloudflare.com/cdn-cgi/trace')
    _, _, b2 = http_get(job, iface, 'https://www.cloudflare.com/cdn-cgi/trace')
    ip_http, ip_https = trace_ip(b1), trace_ip(b2)
    if ip_http and ip_https:
        if ip_http == ip_https:
            result(job, 'HTTP vs HTTPS egress', ip_https, 'Same public address for both', 'pass')
        else:
            findings.append(('proxy', f'HTTP leaves as {ip_http}'))
            result(job, 'HTTP vs HTTPS egress', 'Different addresses',
                   f'HTTP {ip_http}, HTTPS {ip_https}: web traffic goes through a proxy', 'unknown')
    else:
        result(job, 'HTTP vs HTTPS egress', 'Not compared', 'Cloudflare trace unavailable on one of them')

    # 3. WPAD: an automatic proxy published in DNS.
    check_cancel(job)
    rc, out = command(job, ['dig', '-4', '-b', str(address.ip), '+time=2', '+tries=1', '+short',
                            '+search', 'wpad', 'A'], 5)
    wpad = next((ln.strip() for ln in out.splitlines() if N.is_ip(ln.strip())), '') if rc == 0 else ''
    if wpad:
        _, _, pac = http_get(job, iface, f'http://{wpad}/wpad.dat', 4)
        prox = sorted(set(re.findall(r'PROXY\s+([\w.\-]+:\d+)', pac)))
        detail = ('Proxy ' + ', '.join(prox[:2])) if prox else 'wpad.dat had no PROXY entries'
        result(job, 'WPAD', f'Published at {wpad}', detail, 'unknown')
        if prox:
            findings.append(('proxy', 'WPAD ' + prox[0]))
    else:
        result(job, 'WPAD', 'Not published', 'No automatic proxy in DNS', 'pass')

    # 4. TLS inspection: who signed the certificates of well-known sites?
    sites = list(TLS_SITES)
    extra = re.sub(r'^https?://', '', target.strip()).split('/')[0]
    if extra and extra not in sites:
        sites.insert(0, extra)
    inspected = []
    for host in sites:
        check_cancel(job)
        ip = resolve(job, host, address.ip)
        if not ip:
            result(job, f'TLS {host}', 'DNS failed', '', 'unknown')
            continue
        info = tls_probe(iface, address.ip, ip, host)
        if info['connect_ms'] is None:
            result(job, f'TLS {host}', 'No connection', info['error'], 'unknown')
        elif not info['ok'] and info['issuer']:
            inspected.append(info['issuer'])
            result(job, f'TLS {host}', 'Inspected', f'Re-signed by {info["issuer"]} (not trusted by this Pi)', 'fail')
        elif not info['ok']:
            result(job, f'TLS {host}', 'TLS failed', info['error'], 'fail')
        elif info['issuer'] and not is_public_ca(info['issuer']):
            inspected.append(info['issuer'])
            result(job, f'TLS {host}', 'Inspected', f'Signed by {info["issuer"]}, not a public CA', 'fail')
        else:
            result(job, f'TLS {host}', 'Genuine', info['issuer'] or 'certificate verified', 'pass')
    if inspected:
        findings.append(('tls', inspected[0]))

    kinds = [k for k, _ in findings]
    if 'portal' in kinds:
        result(job, 'Verdict: captive portal', 'Sign-in page in the way',
               f'{dict(findings)["portal"]}: devices must accept it before they get internet', 'fail')
    if 'tls' in kinds:
        result(job, 'Verdict: TLS inspection', f'By {dict(findings)["tls"]}',
               'HTTPS is decrypted and re-signed. Pinned apps (Teams, Meraki, updates) may break.', 'fail')
    if 'proxy' in kinds:
        result(job, 'Verdict: proxy', 'Web traffic is proxied', dict(findings)['proxy'], 'unknown')
    if not findings:
        result(job, 'Verdict', 'Direct internet', 'No portal, proxy or TLS inspection detected', 'pass')
    lead_with_verdicts(job)


# --- Egress (outbound) port filtering -----------------------------------------------------------
PORTQUIZ = 'portquiz.net'
EGRESS_DEFAULT = (21, 22, 23, 25, 53, 80, 110, 143, 443, 445, 465, 587, 993, 995, 1194, 1433,
                  1723, 3306, 3389, 5060, 5222, 7734, 8080, 8443, 8883)
EGRESS_MAX = 128


def parse_ports(text):
    """'22,443,8000-8010' -> sorted unique ports, or None if it isn't a port list."""
    ports = set()
    for part in re.split(r'[,\s]+', text.strip()):
        if not part:
            continue
        m = re.fullmatch(r'(\d{1,5})(?:-(\d{1,5}))?', part)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if not (0 < a <= b < 65536):
            return None
        ports.update(range(a, b + 1))
        if len(ports) > EGRESS_MAX:
            break
    return sorted(ports)[:EGRESS_MAX] or None


def parse_egress_target(text):
    """'' | 'ports' | 'host' | 'host ports' | 'host:port' -> (host, ports)."""
    text = text.strip()
    if not text:
        return PORTQUIZ, list(EGRESS_DEFAULT)
    ports = parse_ports(text)
    if ports:
        return PORTQUIZ, ports
    host, _, rest = text.partition(' ')
    if not rest and re.fullmatch(r'[^:\s]+:\d{1,5}', host):
        host, _, rest = host.partition(':')
    return host, (parse_ports(rest) if rest.strip() else None) or list(EGRESS_DEFAULT)


def egress(job, iface, target):
    from .portscan import SERVICES
    address = context(job, iface)
    if address is None:
        return
    host, ports = parse_egress_target(target)
    quiz = host == PORTQUIZ
    ip = lookup(job, host, address.ip)
    if not ip:
        result(job, 'Test server', 'Not resolved', host, 'fail')
        return
    result(job, 'Test server', f'{host}', f'{ip} · {len(ports)} TCP ports', 'pass')
    request = f'GET / HTTP/1.0\r\nHost: {host}\r\n\r\n'.encode() if quiz else None

    def probe(port):
        if job.cancel:
            return port, dict(state='cancelled')
        return port, tcp_probe(iface, address.ip, ip, port, 3.0, request, 600 if quiz else 0)

    with ThreadPoolExecutor(16) as pool:
        probes = dict(pool.map(probe, ports))
    check_cancel(job)

    opened, blocked, odd = [], [], []
    for port in ports:
        r = probes[port]
        name = SERVICES.get(port, '')
        tag = f'{port} {name}'.strip()
        if r['state'] == 'open':
            reply = r['reply'].lower()
            if quiz and reply and b'port test' not in reply and b'portquiz' not in reply:
                odd.append(tag)
                job.emit(f'{tag}: connected, but another device answered', T.WARN)
            else:
                opened.append(tag)
                job.emit(f'{tag}: open ({r["ms"]:.0f} ms)', T.GOOD)
        else:
            blocked.append((tag, r['state']))
            how = {'refused': 'reset (rejected)', 'timeout': 'no answer (dropped)'}.get(r['state'], r.get('error') or r['state'])
            job.emit(f'{tag}: blocked, {how}', T.BAD)

    if quiz and not opened and not odd:
        result(job, 'Verdict', 'Test server unreachable',
               f'No port reached {host}. Internet may be down, or the server is; try "host ports" for your own.', 'fail')
    else:
        summary = f'{len(opened)} open · {len(blocked)} blocked' + (f' · {len(odd)} intercepted' if odd else '')
        state = 'pass' if not blocked and not odd else 'unknown'
        result(job, 'Verdict', summary, f'Outbound TCP from {address.ip} to {host}', state)
    if blocked:
        result(job, 'Blocked', ', '.join(t for t, _ in blocked[:12]) + (' …' if len(blocked) > 12 else ''),
               'Reset = firewall rejects; no answer = firewall drops', 'fail')
    if odd:
        result(job, 'Intercepted', ', '.join(odd[:12]),
               'A firewall, proxy or ISP answered instead of the test server', 'unknown')
    if opened:
        result(job, 'Open', ', '.join(opened[:16]) + (' …' if len(opened) > 16 else ''), '', 'pass')
