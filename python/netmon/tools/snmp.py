"""SNMP v1/v2c queries: system details, interfaces and MAC -> switch port.

A small self-contained client (BER encoding, GET / GETNEXT / GETBULK over UDP 161), so
nothing extra needs installing. Results are diagnostics cards. Read-only: only GET-type
requests are ever sent.
"""
import os
import re
import socket
import time

from .. import netutil as N, theme as T
from .diagnostics import Cancelled, context, resolve, result
from .cloud import udp_socket

# --- BER ------------------------------------------------------------------------------------
INT, OCTETS, NULL, OID, SEQ = 0x02, 0x04, 0x05, 0x06, 0x30
IPADDR, COUNTER32, GAUGE32, TICKS, OPAQUE, COUNTER64 = 0x40, 0x41, 0x42, 0x43, 0x44, 0x46
NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB = 0x80, 0x81, 0x82
GET, GETNEXT, RESPONSE, GETBULK = 0xA0, 0xA1, 0xA2, 0xA5
V1, V2C = 0, 1
SNMP_PORT = 161


def enc_len(n):
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(b)]) + b


def tlv(tag, value):
    return bytes([tag]) + enc_len(len(value)) + value


def enc_int(n):
    return tlv(INT, n.to_bytes(max(1, (n.bit_length() + 8) // 8), 'big', signed=True))


def enc_oid(oid):
    parts = [int(p) for p in oid.strip('.').split('.')]
    out = bytearray([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(reversed(chunk))
    return tlv(OID, bytes(out))


def dec_oid(b):
    if not b:
        return ''
    parts = [b[0] // 40, b[0] % 40] if b[0] < 80 else [2, b[0] - 80]
    n = 0
    for x in b[1:]:
        n = (n << 7) | (x & 0x7F)
        if not x & 0x80:
            parts.append(n)
            n = 0
    return '.'.join(map(str, parts))


def dec_tlv(data, pos):
    """(tag, value, next_pos)."""
    if pos + 2 > len(data):
        raise ValueError('truncated')
    tag, n = data[pos], data[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        if not 0 < k <= 4 or pos + k > len(data):
            raise ValueError('bad length')
        n = int.from_bytes(data[pos:pos + k], 'big')
        pos += k
    if pos + n > len(data):
        raise ValueError('truncated')
    return tag, data[pos:pos + n], pos + n


def dec_children(value):
    out, pos = [], 0
    while pos < len(value):
        tag, v, pos = dec_tlv(value, pos)
        out.append((tag, v))
    return out


def build(version, community, pdu_type, req_id, oids, non_rep=0, max_rep=0):
    binds = b''.join(tlv(SEQ, enc_oid(o) + tlv(NULL, b'')) for o in oids)
    pdu = tlv(pdu_type, enc_int(req_id) + enc_int(non_rep) + enc_int(max_rep) + tlv(SEQ, binds))
    return tlv(SEQ, enc_int(version) + tlv(OCTETS, community.encode()) + pdu)


def parse_response(data):
    """(req_id, error_status, error_index, [(oid, tag, raw_value)])."""
    tag, msg, _ = dec_tlv(data, 0)
    if tag != SEQ:
        raise ValueError('not SNMP')
    parts = dec_children(msg)
    if len(parts) < 3 or parts[2][0] != RESPONSE:
        raise ValueError('not a response')
    fields = dec_children(parts[2][1])
    req_id = int.from_bytes(fields[0][1], 'big', signed=True)
    err = int.from_bytes(fields[1][1], 'big', signed=True)
    idx = int.from_bytes(fields[2][1], 'big', signed=True)
    binds = []
    for _, vb in dec_children(fields[3][1]):
        kids = dec_children(vb)
        binds.append((dec_oid(kids[0][1]), kids[1][0], kids[1][1]))
    return req_id, err, idx, binds


def value_of(tag, raw):
    if tag in (INT,):
        return int.from_bytes(raw, 'big', signed=True) if raw else 0
    if tag in (COUNTER32, GAUGE32, TICKS, COUNTER64):
        return int.from_bytes(raw, 'big') if raw else 0
    if tag == IPADDR and len(raw) == 4:
        return socket.inet_ntoa(raw)
    if tag == OID:
        return dec_oid(raw)
    if tag in (NULL, NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB):
        return None
    return raw


def text(raw):
    if isinstance(raw, bytes):
        return raw.decode('utf-8', 'replace').replace('\r', ' ').replace('\n', ' ').strip('\0 ')
    return '' if raw is None else str(raw)


def oid_key(oid):
    return tuple(int(p) for p in oid.split('.') if p)


class Timeout(Exception):
    pass


class Client:
    def __init__(self, job, iface, source, ip, community, version=V2C, timeout=2.0, retries=1):
        self.job, self.ip, self.community, self.version = job, ip, community, version
        self.timeout, self.retries = timeout, retries
        self.sock = udp_socket(iface, source)
        self.req = int.from_bytes(os.urandom(3), 'big')

    def close(self):
        self.sock.close()

    def request(self, pdu_type, oids, non_rep=0, max_rep=0, community=None):
        for _ in range(self.retries + 1):
            if self.job.cancel:
                raise Cancelled()
            self.req = (self.req + 1) & 0x7FFFFFFF
            pkt = build(self.version, community or self.community, pdu_type, self.req, oids, non_rep, max_rep)
            self.sock.sendto(pkt, (self.ip, SNMP_PORT))
            deadline = time.monotonic() + self.timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.sock.settimeout(left)
                try:
                    data, peer = self.sock.recvfrom(65535)
                except socket.timeout:
                    break
                if peer[0] != self.ip:
                    continue
                try:
                    rid, err, idx, binds = parse_response(data)
                except (ValueError, IndexError):
                    continue
                if rid == self.req:
                    return err, binds
        raise Timeout()

    def get(self, oids, community=None):
        """{oid: (tag, raw)}; missing objects are left out."""
        err, binds = self.request(GET, oids, community=community)
        if err and self.version == V1:          # v1 fails the whole request: ask one by one
            out = {}
            for o in oids:
                e, b = self.request(GET, [o], community=community)
                if not e:
                    out.update({x: (t, v) for x, t, v in b})
            return {k: v for k, v in out.items() if v[0] not in (NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB, NULL)}
        return {o: (t, v) for o, t, v in binds if t not in (NO_SUCH_OBJECT, NO_SUCH_INSTANCE, END_OF_MIB, NULL)}

    def walk(self, base, limit=5000, community=None, deadline=None):
        """[(oid, tag, raw)] under base, in order (GETBULK on v2c)."""
        prefix = base.strip('.') + '.'
        out, cur, last = [], base.strip('.'), ()
        while len(out) < limit:
            if deadline and time.monotonic() > deadline:
                break
            if self.version == V2C:
                err, binds = self.request(GETBULK, [cur], 0, 40, community=community)
            else:
                err, binds = self.request(GETNEXT, [cur], community=community)
            if err or not binds:
                break
            done = False
            for oid, tag, raw in binds:
                if tag == END_OF_MIB or not oid.startswith(prefix) or oid_key(oid) <= last:
                    done = True
                    break
                out.append((oid, tag, raw))
                last, cur = oid_key(oid), oid
            if done:
                break
        return out


# --- MIB objects --------------------------------------------------------------------------------
SYS = {'descr': '1.3.6.1.2.1.1.1.0', 'object': '1.3.6.1.2.1.1.2.0', 'uptime': '1.3.6.1.2.1.1.3.0',
       'contact': '1.3.6.1.2.1.1.4.0', 'name': '1.3.6.1.2.1.1.5.0', 'location': '1.3.6.1.2.1.1.6.0'}
IF_DESCR = '1.3.6.1.2.1.2.2.1.2'
IF_OPER = '1.3.6.1.2.1.2.2.1.8'
IF_NAME = '1.3.6.1.2.1.31.1.1.1.1'
IF_SPEED = '1.3.6.1.2.1.31.1.1.1.15'
IF_ALIAS = '1.3.6.1.2.1.31.1.1.1.18'
BASE_PORT_IFINDEX = '1.3.6.1.2.1.17.1.4.1.2'
DOT1D_FDB_PORT = '1.3.6.1.2.1.17.4.3.1.2'
DOT1Q_FDB_PORT = '1.3.6.1.2.1.17.7.1.2.2.1.2'
ARP_PHYS = '1.3.6.1.2.1.4.22.1.2'
CISCO_VTP_VLANS = '1.3.6.1.4.1.9.9.46.1.3.1.1.2'
ENTERPRISES = {9: 'Cisco', 29671: 'Cisco Meraki', 11: 'HPE', 25506: 'HPE (H3C)', 47196: 'HPE Aruba',
               14823: 'Aruba', 2636: 'Juniper', 4526: 'Netgear', 171: 'D-Link', 6486: 'Alcatel-Lucent',
               1916: 'Extreme', 1991: 'Brocade', 12356: 'Fortinet', 25461: 'Palo Alto', 8072: 'Net-SNMP (Linux)',
               311: 'Microsoft', 2011: 'Huawei', 41112: 'Ubiquiti', 14988: 'MikroTik', 674: 'Dell',
               6027: 'Dell (Force10)', 11863: 'TP-Link', 3375: 'F5', 5596: 'Sophos', 2620: 'Check Point',
               6876: 'VMware', 24681: 'QNAP', 6574: 'Synology', 1588: 'Brocade', 30065: 'Arista',
               13464: 'Ruckus', 25053: 'Ruckus', 2: 'IBM', 232: 'HPE (Compaq)', 3076: 'Cisco (Altiga)',
               367: 'Ricoh', 1602: 'Canon', 2435: 'Brother', 1248: 'Epson', 253: 'Xerox', 641: 'Lexmark'}


def norm_mac(s):
    h = re.sub(r'[^0-9a-fA-F]', '', s or '')
    return ':'.join(h[i:i + 2] for i in range(0, 12, 2)).lower() if len(h) == 12 else ''


def mac_index(mac):
    return '.'.join(str(int(x, 16)) for x in mac.split(':'))


def mac_from_raw(raw):
    return ':'.join(f'{b:02x}' for b in raw) if isinstance(raw, bytes) and len(raw) == 6 else ''


def uptime_text(ticks):
    s = int(ticks) // 100
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    return (f'{d} d ' if d else '') + f'{h} h {s // 60} m'


def vendor_of(object_id):
    m = re.match(r'1\.3\.6\.1\.4\.1\.(\d+)', object_id or '')
    if not m:
        return ''
    n = int(m.group(1))
    return ENTERPRISES.get(n, f'Enterprise {n}')


def short(s, n=90):
    return s if len(s) <= n else s[:n - 1] + '…'


def run(job, iface, target, community, find):
    job.results = []
    try:
        _run(job, iface, target, community, find)
    except Cancelled:
        result(job, 'Test', 'Stopped', 'Partial results retained')


def _run(job, iface, target, community, find):
    address = context(job, iface)
    if address is None:
        return
    community = community or 'public'
    target = target.strip()
    if not target or target.lower() in ('gateway', 'gw'):
        target = N.gateway_for(iface) or ''
        if not target:
            result(job, 'Target', 'No gateway', 'Enter a switch or device IP', 'fail')
            return
    ip = resolve(job, target, address.ip)
    if not ip:
        result(job, 'Target', 'Not resolved', target, 'fail')
        return

    # Find a version that answers: v2c first (GETBULK is much faster), then v1.
    client, sysinfo = None, {}
    for version in (V2C, V1):
        job.emit(f'SNMP v{"2c" if version == V2C else "1"} GET system to {ip}:161', T.DIM)
        c = Client(job, iface, address.ip, ip, community, version)
        try:
            sysinfo = c.get(list(SYS.values()))
            client = c
            break
        except Timeout:
            c.close()
    if client is None:
        result(job, 'SNMP', 'No reply', f'{ip} UDP 161: wrong community, an ACL, or SNMP is off. '
               'v3 is not supported.', 'fail')
        return
    try:
        _report(job, client, iface, ip, community, find, sysinfo)
    finally:
        client.close()


def _report(job, client, iface, ip, community, find, sysinfo):
    v = {k: value_of(*sysinfo[o]) for k, o in SYS.items() if o in sysinfo}
    ver = 'v2c' if client.version == V2C else 'v1'
    result(job, 'SNMP', f'Answering ({ver})', f'{ip} · community accepted', 'pass')
    vendor = vendor_of(v.get('object'))
    result(job, 'Name', text(v.get('name')) or '(not set)', vendor, 'pass')
    if v.get('descr') is not None:
        result(job, 'Description', short(text(v['descr'])), '', 'pass')
    if v.get('uptime') is not None:
        result(job, 'Uptime', uptime_text(v['uptime']), 'Since the SNMP agent last restarted', 'pass')
    loc, con = text(v.get('location')), text(v.get('contact'))
    if loc or con:
        result(job, 'Location', loc or '(not set)', f'Contact: {con}' if con else '', 'pass')

    # Interfaces
    deadline = time.monotonic() + 25
    try:
        opers = {o.rsplit('.', 1)[1]: value_of(t, r) for o, t, r in client.walk(IF_OPER, 1000, deadline=deadline)}
    except Timeout:
        opers = {}
    names = {}
    if opers:
        try:
            names = {o.rsplit('.', 1)[1]: text(r) for o, t, r in client.walk(IF_NAME, 1000, deadline=deadline)}
            if not names:
                names = {o.rsplit('.', 1)[1]: text(r) for o, t, r in client.walk(IF_DESCR, 1000, deadline=deadline)}
            aliases = {o.rsplit('.', 1)[1]: text(r) for o, t, r in client.walk(IF_ALIAS, 1000, deadline=deadline)}
            speeds = {o.rsplit('.', 1)[1]: value_of(t, r) for o, t, r in client.walk(IF_SPEED, 1000, deadline=deadline)}
        except Timeout:
            aliases, speeds = {}, {}
        up = [i for i, s in opers.items() if s == 1]
        result(job, 'Interfaces', f'{len(up)} up of {len(opers)}', 'Full list in RAW', 'pass')
        job.emit('Interfaces (name · state · speed · description):', T.HEAD)
        for i in sorted(opers, key=int):
            state = {1: 'up', 2: 'down', 3: 'testing', 5: 'dormant', 6: 'not present', 7: 'lower down'}.get(opers[i], str(opers[i]))
            sp = speeds.get(i)
            sp = (f'{sp // 1000} G' if sp and sp >= 1000 else f'{sp} M') if sp else ''
            line = f'  {names.get(i, "if" + i)} · {state}' + (f' · {sp}' if sp else '') + (f' · {aliases[i]}' if aliases.get(i) else '')
            job.emit(line, T.GOOD if opers[i] == 1 else T.DIM)
    else:
        result(job, 'Interfaces', 'Not readable', 'The agent did not return IF-MIB', 'unknown')

    # MAC -> switch port
    _find_port(job, client, iface, ip, community, find, vendor, names)


def _target_mac(job, client, iface, find):
    """(mac, label) for the device to look for."""
    find = (find or '').strip()
    if not find:
        mac = norm_mac(N.link_info(iface).get('mac'))
        return mac, f'this Pi ({iface})'
    mac = norm_mac(find)
    if mac:
        return mac, mac
    if N.is_ip(find):
        N.sh(['ping', '-4', '-n', '-c', '1', '-W', '1', '-I', iface, find], 3)
        for n in N.ip_neigh(iface):
            if n['ip'] == find and norm_mac(n['mac']):
                return norm_mac(n['mac']), f'{find} (from this Pi\'s ARP)'
        try:
            for o, t, r in client.walk(ARP_PHYS, 4000, deadline=time.monotonic() + 15):
                if o.endswith('.' + find) and mac_from_raw(r):
                    return mac_from_raw(r), f'{find} (from the device\'s ARP)'
        except Timeout:
            pass
        return '', find
    return '', find


def _find_port(job, client, iface, ip, community, find, vendor, names):
    mac, label = _target_mac(job, client, iface, find)
    if not mac:
        result(job, 'Find', 'No MAC address', f'{label}: enter a MAC, or an IP on this subnet', 'unknown')
        return
    job.emit(f'Looking for {mac} in the forwarding tables', T.HEAD)
    idx = mac_index(mac)
    found = None                     # (bridge_port, vlan, community_used)
    port_macs = {}
    deadline = time.monotonic() + 30
    # 1. Q-BRIDGE (VLAN-aware, most non-Cisco switches): walk once, which also counts MACs per port.
    try:
        for o, t, r in client.walk(DOT1Q_FDB_PORT, 20000, deadline=deadline):
            port = value_of(t, r)
            port_macs[port] = port_macs.get(port, 0) + 1
            rest = o[len(DOT1Q_FDB_PORT) + 1:]
            vlan, _, m = rest.partition('.')
            if m == idx and port:
                found = (port, vlan, community)
    except Timeout:
        pass
    # 2. BRIDGE-MIB direct lookup.
    if not found:
        try:
            got = client.get([f'{DOT1D_FDB_PORT}.{idx}'])
            if got:
                port = value_of(*next(iter(got.values())))
                if port:
                    found = (port, '', community)
        except Timeout:
            pass
    # 3. Cisco IOS keeps one bridge table per VLAN, read with community@vlan.
    if not found and vendor.startswith('Cisco'):
        try:
            vlans = [o.rsplit('.', 1)[1] for o, t, r in client.walk(CISCO_VTP_VLANS, 512, deadline=deadline)]
        except Timeout:
            vlans = []
        vlans = [v for v in vlans if v.isdigit() and not 1002 <= int(v) <= 1005][:32]
        if vlans:
            job.emit(f'Cisco per-VLAN tables: {", ".join(vlans)}', T.DIM)
        for vlan in vlans:
            if job.cancel:
                raise Cancelled()
            try:
                got = client.get([f'{DOT1D_FDB_PORT}.{idx}'], community=f'{community}@{vlan}')
            except Timeout:
                continue
            if got:
                port = value_of(*next(iter(got.values())))
                if port:
                    found = (port, vlan, f'{community}@{vlan}')
                    break
    if not found:
        result(job, f'Find {label}', 'Not in the MAC table',
               'Not seen on this device (another switch, aged out, or tables not exposed)', 'unknown')
        return
    bport, vlan, comm = found
    ifindex = None
    try:
        got = client.get([f'{BASE_PORT_IFINDEX}.{bport}'], community=comm)
        if got:
            ifindex = str(value_of(*next(iter(got.values()))))
    except Timeout:
        pass
    name = alias = ''
    if ifindex:
        name = names.get(ifindex, '')
        try:
            got = client.get([f'{IF_NAME}.{ifindex}', f'{IF_ALIAS}.{ifindex}', f'{IF_DESCR}.{ifindex}'])
            name = name or text(got.get(f'{IF_NAME}.{ifindex}', (0, b''))[1]) or text(got.get(f'{IF_DESCR}.{ifindex}', (0, b''))[1])
            alias = text(got.get(f'{IF_ALIAS}.{ifindex}', (0, b''))[1])
        except Timeout:
            pass
    where = name or (f'ifIndex {ifindex}' if ifindex else f'bridge port {bport}')
    bits = [f'VLAN {vlan}' if vlan else '', f'"{alias}"' if alias else '', f'bridge port {bport}']
    result(job, f'Find {label}', where, ' · '.join(b for b in bits if b), 'pass')
    count = port_macs.get(bport, 0)
    if count > 4:
        result(job, 'Port carries', f'{count} MAC addresses',
               'Probably an uplink or another switch: query the next device down', 'unknown')
