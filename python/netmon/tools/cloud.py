"""Cloud checks: NTP time sources, NAT behaviour (STUN) and Microsoft 365 / Teams readiness.

All three run through diagnostics.run() and report result cards like the other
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
