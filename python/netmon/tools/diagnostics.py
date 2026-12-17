"""Bounded IPv4 field diagnostics. No interface configuration is changed."""
import ipaddress
import os
import re
import shlex
import socket
import subprocess
import time

from .. import netutil as N, theme as T


class Cancelled(Exception):
    pass


def result(job, title, value, detail='', state='unknown'):
    colours = {'pass': T.GOOD, 'fail': T.BAD, 'unknown': T.WARN}
    job.results = getattr(job, 'results', []) + [dict(title=title, value=value, detail=detail,
                                                     colour=colours[state])]
    job.emit(f'{title}: {value}. {detail}', colours[state])


def command(job, args, timeout=8):
    """Capture original output; stop/Back terminates the current subprocess promptly."""
    if job.cancel:
        raise Cancelled()
    job.emit('$ ' + shlex.join(args), T.DIM)
    env = dict(os.environ, LC_ALL='C')
    try:
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, text=True, errors='replace', env=env) as proc:
            until = time.monotonic() + timeout
            while True:
                if job.cancel or time.monotonic() >= until:
                    proc.kill()
                    output, _ = proc.communicate()
                    job.emit(output.rstrip())
                    if job.cancel:
                        raise Cancelled()
                    job.emit('Command timed out', T.WARN)
                    return 124, output
                try:
                    output, _ = proc.communicate(timeout=.15)
                    job.emit(output.rstrip())
                    return proc.returncode, output
                except subprocess.TimeoutExpired:
                    pass
    except FileNotFoundError:
        job.emit(f'{args[0]} missing; rerun install.sh', T.BAD)
        return 127, ''


def context(job, iface):
    info = N.link_info(iface)
    if not info.get('exists') or not info.get('carrier'):
        result(job, 'Interface', 'No active link', iface, 'fail')
        return None
    try:
        address = ipaddress.IPv4Interface(N.ipv4_cidr(iface))
    except ValueError:
        result(job, 'Interface', 'IPv4 required', iface)
        return None
    job.emit(f'Interface {iface}, source {address}', T.HEAD)
    return address


def resolve(job, target, source, server=None):
    target = target.strip()
    try:
        return str(ipaddress.IPv4Address(target))
    except ValueError:
        pass
    if not re.fullmatch(r'(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?', target):
        result(job, 'Target', 'Enter an IPv4 address or hostname')
        return None
    args = ['dig', '-4', '-b', str(source), '+time=2', '+tries=1', '+short']
    if server:
        args.append('@' + server)
    rc, out = command(job, args + [target, 'A'], 5)
    if rc == 0:
        for line in out.splitlines():
            try:
                return str(ipaddress.IPv4Address(line.strip()))
            except ValueError:
                pass
    return None


def mtu(job, iface, target):
    address = context(job, iface)
    if address is None:
        return
    target = N.default_gateway(iface) if target.lower() in ('gateway', 'gw') else target
    ip = resolve(job, target or '', address.ip)
    if not ip:
        result(job, 'Destination', 'Could not resolve target')
        return
    try:
        ceiling = int(N.link_info(iface).get('mtu'))
        if not 68 <= ceiling <= 65535:
            raise ValueError()
    except (TypeError, ValueError):
        result(job, 'MTU', 'Local MTU unavailable')
        return
    result(job, 'Local interface MTU', f'{ceiling} bytes', iface, 'pass')
    def probe(size):
        rc, out = command(job, ['ping', '-4', '-n', '-I', iface, '-M', 'do', '-c', '2',
                                 '-W', '1', '-w', '3', '-s', str(size - 28), ip], 4)
        if rc == 0:
            return 'pass'
        low = out.lower()
        if 'message too long' in low or 'frag needed' in low or 'fragmentation needed' in low:
            return 'large'
        return 'unknown'
    low = 68
    if probe(low) != 'pass':
        result(job, 'Path MTU', 'Inconclusive', 'Small probe failed; ICMP may be blocked')
        return
    high = ceiling
    best = low
    while low <= high:
        mid = (low + high) // 2
        status = probe(mid)
        if status == 'unknown':
            result(job, 'Path MTU', 'Inconclusive', f'No definitive reply at {mid} bytes')
            result(job, 'Largest verified packet', f'{best} bytes', 'IPv4 + ICMP headers included', 'pass')
            return
        if status == 'pass':
            best, low = mid, mid + 1
        else:
            high = mid - 1
    if best == ceiling:
        result(job, 'Verified path MTU', f'At least {best} bytes', 'Search capped at local interface MTU', 'pass')
    else:
        result(job, 'Measured path MTU', f'{best} bytes', 'IPv4 + ICMP headers included; this destination', 'pass')


def duplicate(job, iface, target):
    address = context(job, iface)
    if address is None:
        return
    try:
        ip = ipaddress.IPv4Address(target.strip()) if target.strip() else address.ip
    except ValueError:
        result(job, 'Target', 'Enter a local IPv4 address')
        return
    if ip not in address.network or ip.is_multicast or ip.is_unspecified or ip in (
            address.network.network_address, address.network.broadcast_address):
        result(job, 'Target', 'Use a host address on this subnet', str(address.network))
        return
    own = N.link_info(iface).get('mac', '').lower()
    rc, output = command(job, ['arping', '-b', '-I', iface, '-s', '0.0.0.0', '-c', '3',
                               '-w', '4', str(ip)], 6)
    if rc not in (0, 1) or not re.search(r'Received\s+\d+\s+response', output):
        result(job, 'ARP probe', 'Inconclusive', 'See RAW for command error or missing summary')
        return
    macs = sorted({m.lower() for m in re.findall(r'\[([0-9A-Fa-f:]{17})\]', output)} - {own})
    job.emit('ARP responders: ' + (', '.join(macs) or 'none'), T.HEAD)
    for mac in macs:
        result(job, 'Responder', mac, str(ip), 'pass')
    if len(macs) > 1 or (ip == address.ip and macs):
        result(job, 'Address conflict', 'Possible duplicate IP', 'Proxy ARP can also produce replies', 'fail')
    elif macs:
        result(job, 'Address in use', 'One responder observed', 'No duplicate observed; not a guarantee', 'pass')
    else:
        result(job, 'ARP observation', 'No other responder', 'Sleeping/filtered hosts may not reply')


def connectivity(job, iface, target):
    target = target.strip()
    if N.is_ip(target):
        result(job, 'Target', 'Enter a hostname for DNS and HTTPS checks')
        return
    address = context(job, iface)
    if address is None:
        return
    gateway = N.default_gateway(iface)
    if gateway:
        rc, _ = command(job, ['ping', '-4', '-n', '-I', iface, '-c', '2', '-W', '1', '-w', '3', gateway], 4)
        result(job, 'Gateway ICMP', 'Replies received' if rc == 0 else 'No reply', gateway,
               'pass' if rc == 0 else 'unknown')
    else:
        result(job, 'Gateway', 'No default gateway on interface', iface)
    servers = N.dns_servers(iface)
    server = next((x for x in servers if N.is_ip(x) and ':' not in x), None)
    if not server:
        result(job, 'DNS', 'No IPv4 resolver available')
        return
    ip = resolve(job, target, address.ip, server)
    if not ip:
        result(job, 'DNS', 'No IPv4 answer', server, 'fail')
        return
    result(job, 'DNS / IPv4 target', ip, f'Resolver {server}', 'pass')
    if job.cancel:
        raise Cancelled()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.setsockopt(socket.SOL_SOCKET, getattr(socket, 'SO_BINDTODEVICE', 25), iface.encode() + b'\0')
            sock.bind((str(address.ip), 0))
            job.emit(f'TCP connect to {ip}:443 via {iface}', T.DIM)
            sock.connect((ip, 443))
        result(job, 'TCP 443', 'Connected', ip, 'pass')
    except OSError as e:
        result(job, 'TCP 443', 'Connection failed', str(e), 'fail')
    # Pin DNS result, ignore proxy environment, verify the TLS certificate, never follow redirects.
    rc, out = command(job, ['curl', '-4', '--interface', iface, '--noproxy', '*', '--proto', '=https',
                            '--connect-timeout', '3', '--max-time', '6', '--silent', '--show-error',
                            '--output', '/dev/null', '--write-out', '%{http_code}',
                            '--resolve', f'{target}:443:{ip}', '--', f'https://{target}/'], 7)
    code = out.strip()
    if rc == 0 and re.fullmatch('[1-5][0-9]{2}', code):
        result(job, 'HTTPS / TLS', f'HTTP {code}', 'Certificate verified; response received', 'pass')
    else:
        result(job, 'HTTPS / TLS', 'Request failed', 'See RAW; TLS, routing or server may be responsible', 'fail')
    public_ip(job, iface)


def public_ip_info(job, iface):
    """Public address and ISP as seen over HTTPS, or None (no result card)."""
    from . import publicip as PIP
    if job.cancel:
        raise Cancelled()
    rc, out = command(job, ['curl', '-4', '--interface', iface, '--noproxy', '*', '--proto', '=https',
                            '--connect-timeout', '3', '--max-time', '6', '--silent', '--show-error',
                            '-H', 'Referer: https://speed.cloudflare.com/', '--',
                            f'https://{PIP.META_HOST}{PIP.META_PATH}'], 7)
    return PIP.parse_meta(out.strip()) if rc == 0 else None


def public_ip(job, iface):
    """External address and ISP as seen from the internet (best-effort, informational)."""
    from . import publicip as PIP
    info = public_ip_info(job, iface)
    if info:
        place = PIP.place_text(info)
        if place:
            job.emit(f'Seen from {place}', T.DIM)
        result(job, 'Public IP / ISP', info['ip'], PIP.isp_text(info) or 'Provider not reported', 'pass')
    else:
        result(job, 'Public IP / ISP', 'Lookup unavailable',
               'Informational only; does not affect the checks above')


def run(job, kind, iface, target):
    job.results = []
    try:
        from . import cloud
        {'mtu': mtu, 'duplicate': duplicate, 'connectivity': connectivity,
         'ntp': cloud.ntp, 'nat': cloud.nat, 'm365': cloud.m365,
         'meraki': cloud.meraki, 'proxy': cloud.proxy, 'egress': cloud.egress}[kind](job, iface, target)
    except Cancelled:
        result(job, 'Test', 'Stopped', 'Partial results retained')
