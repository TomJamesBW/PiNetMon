"""Meraki Cloud, Proxy / Captive, Egress Ports (Cloud tab) and SNMP (Discover tab).

The SNMP client runs against a small agent emulator on localhost; egress runs against a
fake portquiz server; verdict logic is driven with simulated probes.
"""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
import ipaddress
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pygame
pygame.font.init()

from netmon.tools import cloud as C
from netmon.tools import diagnostics as D
from netmon.tools import snmp as S

LOCAL = ipaddress.IPv4Interface('127.0.0.1/8')


def job():
    j = SimpleNamespace(cancel=False, results=[], lines=[])
    j.emit = lambda text, colour=None: j.lines.append(text)
    return j


def cards(j):
    return {r['title']: r for r in j.results}


# --- SNMP agent emulator ----------------------------------------------------------------------
class Agent:
    """Answers GET / GETNEXT / GETBULK from a dict {oid: (tag, raw)} for given communities."""

    def __init__(self, mib, communities=('public',), version=S.V2C):
        self.mib = dict(mib)
        self.keys = sorted(self.mib, key=S.oid_key)
        self.communities = communities
        self.version = version
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.port = self.sock.getsockname()[1]
        self.stop = False
        self.t = threading.Thread(target=self.loop, daemon=True)
        self.t.start()

    def next_after(self, oid):
        k = S.oid_key(oid)
        for o in self.keys:
            if S.oid_key(o) > k:
                return o
        return None

    def loop(self):
        self.sock.settimeout(.1)
        while not self.stop:
            try:
                data, peer = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                return
            tag, msg, _ = S.dec_tlv(data, 0)
            parts = S.dec_children(msg)
            version = int.from_bytes(parts[0][1], 'big')
            community = parts[1][1].decode()
            if community not in self.communities or version > self.version:
                continue
            ptype = parts[2][0]
            f = S.dec_children(parts[2][1])
            rid = int.from_bytes(f[0][1], 'big', signed=True)
            maxrep = int.from_bytes(f[2][1], 'big')
            oids = [S.dec_oid(S.dec_children(vb)[0][1]) for _, vb in S.dec_children(f[3][1])]
            binds = []
            if ptype == S.GET:
                for o in oids:
                    binds.append((o,) + self.mib.get(o, (S.NO_SUCH_OBJECT, b'')))
            elif ptype == S.GETNEXT:
                for o in oids:
                    n = self.next_after(o)
                    binds.append((n,) + self.mib[n] if n else (o, S.END_OF_MIB, b''))
            else:
                cur = oids[0]
                for _ in range(maxrep):
                    n = self.next_after(cur)
                    if not n:
                        binds.append((cur, S.END_OF_MIB, b''))
                        break
                    binds.append((n,) + self.mib[n])
                    cur = n
            body = b''.join(S.tlv(S.SEQ, S.enc_oid(o) + S.tlv(t, v)) for o, t, v in binds)
            pdu = S.tlv(S.RESPONSE, S.enc_int(rid) + S.enc_int(0) + S.enc_int(0) + S.tlv(S.SEQ, body))
            self.sock.sendto(S.tlv(S.SEQ, S.enc_int(version) + S.tlv(S.OCTETS, community.encode()) + pdu), peer)

    def close(self):
        self.stop = True
        self.t.join(1)
        self.sock.close()


def octets(s):
    return (S.OCTETS, s.encode() if isinstance(s, str) else s)


def num(tag, n):
    return (tag, n.to_bytes(4, 'big'))


PI_MAC = 'dc:a6:32:01:02:03'
SWITCH_MIB = {
    S.SYS['descr']: octets('HPE 2930F-48G Switch'),
    S.SYS['object']: (S.OID, S.enc_oid('1.3.6.1.4.1.11.2.3.7.11.181')[2:]),
    S.SYS['uptime']: num(S.TICKS, 100 * (86400 * 3 + 3600 * 4 + 60 * 5)),
    S.SYS['contact']: octets('IT'),
    S.SYS['name']: octets('kent-sw01'),
    S.SYS['location']: octets('Comms room'),
}
for i in (1, 2, 3, 49):
    SWITCH_MIB[f'{S.IF_OPER}.{i}'] = (S.INT, bytes([1 if i in (2, 49) else 2]))
    SWITCH_MIB[f'{S.IF_NAME}.{i}'] = octets(str(i))
    SWITCH_MIB[f'{S.IF_ALIAS}.{i}'] = octets({2: 'Desk 2.14', 49: 'Uplink core'}.get(i, ''))
    SWITCH_MIB[f'{S.IF_SPEED}.{i}'] = num(S.GAUGE32, 1000)
    SWITCH_MIB[f'{S.BASE_PORT_IFINDEX}.{i}'] = (S.INT, bytes([i]))
SWITCH_MIB[f'{S.DOT1Q_FDB_PORT}.20.{S.mac_index(PI_MAC)}'] = (S.INT, b'\x02')
for k in range(8):
    SWITCH_MIB[f'{S.DOT1Q_FDB_PORT}.1.0.1.2.3.4.{k}'] = (S.INT, bytes([49]))


class Ber(unittest.TestCase):
    def test_oid_and_length_round_trip(self):
        for oid in ('1.3.6.1.2.1.1.5.0', '1.3.6.1.4.1.29671.1', '1.3.6.1.2.1.17.7.1.2.2.1.2.4094.255.1.128.0.0.1'):
            self.assertEqual(S.dec_oid(S.enc_oid(oid)[2:]), oid)
        long = S.tlv(S.OCTETS, b'x' * 300)
        tag, value, end = S.dec_tlv(long, 0)
        self.assertEqual((tag, len(value), end), (S.OCTETS, 300, len(long)))
        self.assertEqual(S.dec_tlv(S.enc_int(-129), 0)[1], (-129).to_bytes(2, 'big', signed=True))

    def test_mac_parsing(self):
        for raw in ('DC-A6-32-01-02-03', 'dca6.3201.0203', 'dca632010203', 'dc:a6:32:01:02:03'):
            self.assertEqual(S.norm_mac(raw), PI_MAC)
        self.assertEqual(S.norm_mac('10.0.0.1'), '')
        self.assertEqual(S.mac_index(PI_MAC), '220.166.50.1.2.3')

    def test_uptime_and_vendor(self):
        self.assertEqual(S.uptime_text(100 * (86400 + 7200 + 180)), '1 d 2 h 3 m')
        self.assertEqual(S.vendor_of('1.3.6.1.4.1.29671.2.1'), 'Cisco Meraki')
        self.assertEqual(S.vendor_of('1.3.6.1.4.1.99999.1'), 'Enterprise 99999')


class SnmpAgainstAgent(unittest.TestCase):
    def run_snmp(self, agent, community='public', find=''):
        j = job()
        with patch.object(S, 'SNMP_PORT', agent.port), \
             patch.object(S, 'context', lambda job, iface: LOCAL), \
             patch.object(S.N, 'link_info', lambda iface: {'mac': PI_MAC}):
            S.run(j, 'lo', '127.0.0.1', community, find)
        return j

    def test_v2c_system_interfaces_and_port_of_this_pi(self):
        agent = Agent(SWITCH_MIB)
        try:
            j = self.run_snmp(agent)
        finally:
            agent.close()
        c = cards(j)
        self.assertEqual(c['SNMP']['value'], 'Answering (v2c)')
        self.assertEqual(c['Name']['value'], 'kent-sw01')
        self.assertEqual(c['Name']['detail'], 'HPE')
        self.assertEqual(c['Uptime']['value'], '3 d 4 h 5 m')
        self.assertEqual(c['Interfaces']['value'], '2 up of 4')
        found = c['Find this Pi (lo)']
        self.assertEqual(found['value'], '2')
        self.assertIn('VLAN 20', found['detail'])
        self.assertIn('Desk 2.14', found['detail'])
        self.assertNotIn('Port carries', c)
        self.assertTrue(any('Uplink core' in line for line in j.lines))

    def test_uplink_is_flagged(self):
        agent = Agent(SWITCH_MIB)
        try:
            j = self.run_snmp(agent, find='00:01:02:03:04:05')
        finally:
            agent.close()
        c = cards(j)
        self.assertEqual(c['Find 00:01:02:03:04:05']['value'], '49')
        self.assertIn('8 MAC', c['Port carries']['value'])

    def test_v1_only_agent_and_bridge_mib(self):
        mib = {k: v for k, v in SWITCH_MIB.items() if not k.startswith(S.DOT1Q_FDB_PORT)}
        mib[f'{S.DOT1D_FDB_PORT}.{S.mac_index(PI_MAC)}'] = (S.INT, b'\x03')
        agent = Agent(mib, version=S.V1)
        try:
            j = self.run_snmp(agent)
        finally:
            agent.close()
        c = cards(j)
        self.assertEqual(c['SNMP']['value'], 'Answering (v1)')
        self.assertEqual(c['Find this Pi (lo)']['value'], '3')

    def test_cisco_per_vlan_community(self):
        mib = {k: v for k, v in SWITCH_MIB.items() if not k.startswith(S.DOT1Q_FDB_PORT)}
        mib[S.SYS['object']] = (S.OID, S.enc_oid('1.3.6.1.4.1.9.1.2134')[2:])
        mib[f'{S.CISCO_VTP_VLANS}.1.1'] = (S.INT, b'\x01')
        mib[f'{S.CISCO_VTP_VLANS}.1.30'] = (S.INT, b'\x01')
        mib[f'{S.CISCO_VTP_VLANS}.1.1002'] = (S.INT, b'\x01')
        vlan30 = dict(mib)
        vlan30[f'{S.DOT1D_FDB_PORT}.{S.mac_index(PI_MAC)}'] = (S.INT, b'\x01')
        main = Agent(mib, communities=('secret',))
        per_vlan = Agent(vlan30, communities=('secret@30',))
        # Both agents share one port number by routing per-VLAN requests to the second agent.
        orig = S.Client.request

        def request(self, pdu_type, oids, non_rep=0, max_rep=0, community=None):
            port = per_vlan.port if community == 'secret@30' else main.port
            with patch.object(S, 'SNMP_PORT', port):
                return orig(self, pdu_type, oids, non_rep, max_rep, community)
        try:
            with patch.object(S.Client, 'request', request):
                j = self.run_snmp(main, community='secret')
        finally:
            main.close()
            per_vlan.close()
        found = cards(j)['Find this Pi (lo)']
        self.assertEqual(found['value'], '1')
        self.assertIn('VLAN 30', found['detail'])

    def test_wrong_community_reports_no_reply(self):
        agent = Agent(SWITCH_MIB, communities=('right',))
        try:
            orig = S.Client.__init__

            def fast(self, job_, iface, source, ip, community, version=S.V2C, timeout=2.0, retries=1):
                orig(self, job_, iface, source, ip, community, version, .2, 0)
            with patch.object(S.Client, '__init__', fast):
                j = self.run_snmp(agent, community='wrong')
        finally:
            agent.close()
        self.assertEqual(cards(j)['SNMP']['value'], 'No reply')


# --- Egress -------------------------------------------------------------------------------------
class Egress(unittest.TestCase):
    def test_target_parsing(self):
        self.assertEqual(C.parse_egress_target(''), (C.PORTQUIZ, list(C.EGRESS_DEFAULT)))
        self.assertEqual(C.parse_egress_target('443, 8000-8002'), (C.PORTQUIZ, [443, 8000, 8001, 8002]))
        self.assertEqual(C.parse_egress_target('vpn.example.com 443,1194'), ('vpn.example.com', [443, 1194]))
        self.assertEqual(C.parse_egress_target('vpn.example.com:4443'), ('vpn.example.com', [4443]))
        self.assertEqual(C.parse_egress_target('vpn.example.com'), ('vpn.example.com', list(C.EGRESS_DEFAULT)))
        self.assertEqual(len(C.parse_ports('1-60000')), C.EGRESS_MAX)
        self.assertIsNone(C.parse_ports('70000'))

    def test_tcp_probe_states(self):
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen()
        port = srv.getsockname()[1]

        def serve():
            conn, _ = srv.accept()
            conn.recv(100)
            conn.sendall(b'HTTP/1.0 200 OK\r\n\r\nPort test successful!')
            conn.close()
        threading.Thread(target=serve, daemon=True).start()
        r = C.tcp_probe('lo', '127.0.0.1', '127.0.0.1', port, 2, b'GET / HTTP/1.0\r\n\r\n', 600)
        srv.close()
        self.assertEqual(r['state'], 'open')
        self.assertIn(b'Port test successful', r['reply'])
        closed = socket.socket()
        closed.bind(('127.0.0.1', 0))
        cport = closed.getsockname()[1]
        closed.close()
        self.assertEqual(C.tcp_probe('lo', '127.0.0.1', '127.0.0.1', cport, 1)['state'], 'refused')

    def run_egress(self, probes, target=''):
        j = job()
        fake = lambda iface, src, ip, port, *a: probes(port)
        with patch.object(C, 'context', lambda job, iface: LOCAL), \
             patch.object(C, 'lookup', lambda job, host, src: '192.0.2.10'), \
             patch.object(C, 'tcp_probe', fake):
            C.egress(j, 'eth0', target)
        return j

    def test_verdicts(self):
        ok = dict(state='open', ms=12, reply=b'HTTP/1.1 200\r\n\r\nPort test successful!', error='')

        def mixed(port):
            if port == 25:
                return dict(state='timeout', ms=None, reply=b'', error='')
            if port == 445:
                return dict(state='refused', ms=3, reply=b'', error='')
            if port == 8080:
                return dict(ok, reply=b'HTTP/1.1 403 Forbidden\r\nServer: FortiGate')
            return ok
        c = cards(self.run_egress(mixed))
        self.assertEqual(c['Verdict']['value'], f'{len(C.EGRESS_DEFAULT) - 3} open · 2 blocked · 1 intercepted')
        self.assertIn('25 smtp', c['Blocked']['value'])
        self.assertIn('445', c['Blocked']['value'])
        self.assertIn('8080', c['Intercepted']['value'])

        nothing = cards(self.run_egress(lambda p: dict(state='timeout', ms=None, reply=b'', error='')))
        self.assertEqual(nothing['Verdict']['value'], 'Test server unreachable')

        own = cards(self.run_egress(lambda p: dict(state='open', ms=5, reply=b'', error=''), 'srv.example.com 22,443'))
        self.assertEqual(own['Verdict']['value'], '2 open · 0 blocked')
        self.assertEqual(own['Verdict']['colour'], D.T.GOOD)


# --- Proxy / captive -------------------------------------------------------------------------
class Proxy(unittest.TestCase):
    def run_proxy(self, http, tls, wpad=''):
        j = job()

        def command(job_, args, timeout=8):
            return (0, wpad) if args[0] == 'dig' else (1, '')
        with patch.object(C, 'context', lambda job, iface: LOCAL), \
             patch.object(C, 'http_get', lambda job, iface, url, timeout=6: http(url)), \
             patch.object(C, 'command', command), \
             patch.object(C, 'resolve', lambda job, host, src, server=None: '192.0.2.1'), \
             patch.object(C, 'tls_probe', lambda iface, src, ip, host: tls(host)):
            C.proxy(j, 'eth0', '')
        return j

    @staticmethod
    def clean_http(url):
        if 'generate_204' in url:
            return 204, {}, ''
        if 'connecttest' in url:
            return 200, {}, 'Microsoft Connect Test'
        return 200, {}, 'fl=1\nip=203.0.113.7\nts=1'

    def test_clean_path(self):
        good = lambda host: dict(connect_ms=20, ok=True, issuer='Google Trust Services', error='')
        c = cards(self.run_proxy(self.clean_http, good))
        self.assertEqual(c['Verdict']['value'], 'Direct internet')
        self.assertEqual(c['WPAD']['value'], 'Not published')
        self.assertEqual(j_first(self.run_proxy(self.clean_http, good)), 'Verdict')

    def test_captive_portal_proxy_and_inspection(self):
        def portal(url):
            if 'generate_204' in url:
                return 302, {'location': 'https://guest.example.net/login?x=1', 'via': '1.1 squid'}, ''
            if url.startswith('http://www.cloudflare.com'):
                return 200, {}, 'ip=198.51.100.9'
            return self.clean_http(url)
        resigned = lambda host: dict(connect_ms=20, ok=False, issuer='Fortinet', error='self-signed')
        c = cards(self.run_proxy(portal, resigned))
        self.assertEqual(c['Verdict: captive portal']['detail'].split(':')[0], 'guest.example.net')
        self.assertEqual(c['Verdict: TLS inspection']['value'], 'By Fortinet')
        self.assertIn('Verdict: proxy', c)
        self.assertEqual(c['HTTP vs HTTPS egress']['value'], 'Different addresses')

    def test_trusted_private_ca_counts_as_inspection(self):
        corp = lambda host: dict(connect_ms=20, ok=True, issuer='Contoso Issuing CA', error='')
        c = cards(self.run_proxy(self.clean_http, corp))
        self.assertEqual(c['Verdict: TLS inspection']['value'], 'By Contoso Issuing CA')


def j_first(j):
    return j.results[0]['title']


# --- Meraki ---------------------------------------------------------------------------------
class Meraki(unittest.TestCase):
    def run_meraki(self, ports, nat=('Friendly', 'same', 'pass'), ntp=True, tls_ok=True):
        j = job()
        tls = dict(connect_ms=30, ok=tls_ok, issuer='DigiCert Inc' if tls_ok else 'Sophos', error='')
        with patch.object(C, 'context', lambda job, iface: LOCAL), \
             patch.object(C, 'resolve', lambda job, host, src, server=None: '209.206.50.10'), \
             patch.object(C, 'tls_probe', lambda *a: tls), \
             patch.object(C, 'tcp_probe', lambda iface, src, ip, port, *a: ports(port)), \
             patch.object(C, 'udp_socket', lambda iface, src: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)), \
             patch.object(C, 'ntp_query', lambda sock, ip: dict(stratum=2) if ntp else None), \
             patch.object(C, 'stun_nat_type', lambda job, iface, address: nat):
            C.meraki(j, 'eth0', '')
        return j

    def test_ready(self):
        c = cards(self.run_meraki(lambda p: dict(state='open', ms=20, reply=b'', error='')))
        self.assertEqual(c['Verdict']['value'], 'Ready for Meraki')
        self.assertIn('Meraki-owned', c['DNS']['detail'])

    def test_blocked_ports_unfriendly_nat_and_inspection(self):
        def ports(p):
            return dict(state='timeout' if p in (7734, 7752) else 'open', ms=20, reply=b'', error='')
        j = self.run_meraki(ports, nat=('Unfriendly', 'Symmetric NAT', 'fail'), ntp=False, tls_ok=False)
        c = cards(j)
        self.assertEqual(c['Verdict: backup ports']['value'], 'Blocked: TCP 7734, 7752')
        self.assertEqual(c['Verdict: AutoVPN']['value'], 'Unfriendly NAT')
        self.assertIn('Verdict: TLS inspection', c)
        self.assertEqual(c['NTP (pool.ntp.org)']['value'], 'No reply')
        self.assertTrue(j.results[0]['title'].startswith('Verdict'))

    def test_ranges(self):
        self.assertTrue(C.in_meraki_range('216.157.130.4'))
        self.assertFalse(C.in_meraki_range('13.107.6.152'))


# --- Menu and screens -----------------------------------------------------------------------
class NewMenuItems(unittest.TestCase):
    def test_tabs_tiles_and_screens(self):
        import tempfile
        from netmon.app import App
        from netmon.config import Config
        from netmon.display import HeadlessDisplay
        from netmon.screens.menu import MenuScreen
        from netmon.screens.diagnostics import MerakiScreen, ProxyScreen, EgressScreen
        from netmon.screens.snmp import SnmpScreen
        for size in ((480, 320), (320, 480)):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as d:
                with patch.object(App, '_status_loop', lambda self: None):
                    app = App(Config(d + '/c.json'), HeadlessDisplay(size))
                menu = MenuScreen(app); app.push(menu)
                menu.select_tab(2)
                self.assertEqual([t.label for t in menu.tiles],
                                 ['365 / Teams', 'NAT / STUN', 'NTP Check', 'Meraki Cloud', 'Proxy / Captive', 'Egress Ports'])
                menu.select_tab(3)
                self.assertEqual([t.label for t in menu.tiles][-1], 'SNMP')
                self.assertEqual(len(menu.tiles), 6)
                app.render()
                for cls in (MerakiScreen, ProxyScreen, EgressScreen):
                    s = cls(app); app.push(s)
                    self.assertTrue(s.btn_target.label.endswith(')'), s.btn_target.label)
                    self.assertEqual(s.accent, D.T.VIOLET)
                    app.render(); app.pop()
                s = SnmpScreen(app); app.push(s)
                self.assertEqual(s.btn_target.label, 'Gateway (tap for a switch IP)')
                self.assertEqual([c.label for c in s.chips], ['Community: public', 'Find: this Pi'])
                app.cfg.set('snmp_community', 'k3ntsecret'); s._labels()
                self.assertNotIn('secret', s.chips[0].label)
                app.render(); app.pop()


if __name__ == '__main__':
    unittest.main()
