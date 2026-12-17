"""Cloud tab: NTP, NAT / STUN and 365 / Teams checks.

Packet formats are exercised against real UDP servers on localhost; verdict logic is
driven with simulated networks so every outcome card is checked without internet access.
"""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
import ipaddress
import socket
import struct
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pygame
pygame.font.init()

from netmon.tools import cloud as C
from netmon.tools import diagnostics as D


def job():
    j = SimpleNamespace(cancel=False, results=[], lines=[])
    j.emit = lambda text, colour=None: j.lines.append(text)
    return j


def cards(j):
    return {r['title']: r for r in j.results}


class UdpServer:
    """One-shot-per-packet UDP responder on 127.0.0.1."""

    def __init__(self, handler):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.port = self.sock.getsockname()[1]
        self.handler = handler
        self.stop = False
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        self.sock.settimeout(.1)
        while not self.stop:
            try:
                data, peer = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            reply = self.handler(data, peer)
            if reply:
                self.sock.sendto(reply, peer)

    def close(self):
        self.stop = True
        self.thread.join(1)
        self.sock.close()


class Packets(unittest.TestCase):
    def test_ntp_round_trip_against_a_fake_server(self):
        skew = 2.5                                   # server is 2.5 s ahead of us

        def answer(data, peer):
            now = time.time() + skew
            out = bytearray(48)
            out[0] = (0 << 6) | (4 << 3) | 4         # server
            out[1] = 2
            out[12:16] = socket.inet_aton('10.0.0.1')
            out[24:32] = data[40:48]                 # originate = client's transmit
            out[32:40] = C.to_ntp(now)
            out[40:48] = C.to_ntp(now + .001)
            return bytes(out)
        srv = UdpServer(answer)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(('127.0.0.1', 0))
            reply = C.ntp_query(s, '127.0.0.1', timeout=2, port=srv.port)
            s.close()
        finally:
            srv.close()
        self.assertEqual(reply['stratum'], 2)
        self.assertEqual(reply['refid'], '10.0.0.1')
        self.assertAlmostEqual(reply['offset'], skew, delta=.05)
        self.assertLess(reply['delay'], .2)

    def test_stun_binding_round_trip_and_xor_mapping(self):
        def answer(data, peer):
            mtype, length, magic = struct.unpack('!HHI', data[:8])
            tid = data[8:20]
            xport = 61234 ^ (C.STUN_MAGIC >> 16)
            xip = struct.unpack('!I', socket.inet_aton('203.0.113.9'))[0] ^ C.STUN_MAGIC
            attr = struct.pack('!HHBBHI', 0x0020, 8, 0, 1, xport, xip)
            return struct.pack('!HHI', 0x0101, len(attr), C.STUN_MAGIC) + tid + attr
        srv = UdpServer(answer)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(('127.0.0.1', 0))
            got = C.stun_exchange(s, '127.0.0.1', srv.port, timeout=1, tries=1)
            s.close()
        finally:
            srv.close()
        self.assertEqual(got[0], ('203.0.113.9', 61234))

    def test_turn_error_reply_counts_as_reachable(self):
        def answer(data, peer):                      # 401 to Allocate, ignore Binding
            mtype = struct.unpack('!H', data[:2])[0]
            if mtype != 0x0003:
                return None
            return struct.pack('!HHI', 0x0113, 0, C.STUN_MAGIC) + data[8:20]
        srv = UdpServer(answer)
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(('127.0.0.1', 0))
            self.assertIsNone(C.stun_exchange(s, '127.0.0.1', srv.port, timeout=.5, tries=1))
            got = C.stun_exchange(s, '127.0.0.1', srv.port, timeout=1, tries=1, allocate=True)
            s.close()
        finally:
            srv.close()
        self.assertIsNotNone(got)
        self.assertEqual(got[0], ('', 0))

    def test_foreign_and_malformed_datagrams_are_ignored(self):
        tid = os.urandom(12)
        self.assertIsNone(C.parse_stun(b'short', tid))
        other = struct.pack('!HHI', 0x0101, 0, C.STUN_MAGIC) + os.urandom(12)
        self.assertIsNone(C.parse_stun(other, tid))
        request = struct.pack('!HHI', 0x0001, 0, C.STUN_MAGIC) + tid
        self.assertIsNone(C.parse_stun(request, tid))       # a request, not a response

    def test_tenant_names(self):
        for given, want in (('contoso', 'contoso'), ('Contoso.onmicrosoft.com', 'contoso'),
                            ('https://contoso-my.sharepoint.com/personal/x', 'contoso'),
                            ('contoso.sharepoint.com', 'contoso'), ('bad name!', ''), ('', '')):
            self.assertEqual(C.tenant_name(given), want, given)


ADDR = ipaddress.IPv4Interface('192.168.10.20/24')


class FakeSock:
    def getsockname(self):
        return ('192.168.10.20', 40000)

    def close(self):
        pass


class NatVerdicts(unittest.TestCase):
    def run_nat(self, mapping, https_ip='198.51.100.7', address=ADDR):
        ips = {'stun.l.google.com': '74.125.0.1', 'stun1.l.google.com': '74.125.0.2',
               'stun.cloudflare.com': '162.159.0.1'}
        j = job()
        with patch.object(C, 'context', return_value=address), \
             patch.object(C, 'lookup', side_effect=lambda j, h, s: ips.get(h, h)), \
             patch.object(C, 'udp_socket', return_value=FakeSock()), \
             patch.object(C, 'stun_exchange', side_effect=lambda s, ip, port, **k: mapping.get(ip)), \
             patch.object(C, 'public_ip_info', return_value={'ip': https_ip} if https_ip else None):
            C.nat(j, 'eth0', '')
        return cards(j)

    def test_friendly_nat(self):
        m = {ip: (('198.51.100.7', 40000), 20) for ip in ('74.125.0.1', '74.125.0.2', '162.159.0.1')}
        c = self.run_nat(m)
        self.assertIn('Endpoint-independent', c['NAT behaviour']['value'])
        self.assertEqual(c['HTTPS (TCP) public IP']['detail'], 'Same as UDP')

    def test_symmetric_nat_is_flagged_unfriendly(self):
        m = {'74.125.0.1': (('198.51.100.7', 50001), 20), '74.125.0.2': (('198.51.100.7', 50002), 20),
             '162.159.0.1': (('198.51.100.7', 50003), 20)}
        c = self.run_nat(m)
        self.assertIn('Symmetric', c['NAT behaviour']['value'])
        self.assertIn('Unfriendly', c['NAT behaviour']['detail'])

    def test_changing_public_address(self):
        m = {'74.125.0.1': (('198.51.100.7', 40000), 20), '74.125.0.2': (('198.51.100.8', 40000), 20)}
        c = self.run_nat(m)
        self.assertEqual(c['NAT behaviour']['value'], 'Public address changes')

    def test_udp_blocked(self):
        c = self.run_nat({})
        self.assertEqual(c['UDP to the internet']['value'], 'No STUN replies')

    def test_tcp_and_udp_leave_by_different_wans(self):
        m = {ip: (('198.51.100.7', 40000), 20) for ip in ('74.125.0.1', '74.125.0.2')}
        c = self.run_nat(m, https_ip='203.0.113.50')
        self.assertIn('Differs from UDP', c['HTTPS (TCP) public IP']['detail'])

    def test_no_nat_and_cgnat(self):
        pub = ipaddress.IPv4Interface('198.51.100.7/24')
        m = {ip: (('198.51.100.7', 40000), 20) for ip in ('74.125.0.1', '74.125.0.2')}
        self.assertEqual(self.run_nat(m, address=pub)['NAT']['value'], 'None')
        cg = ipaddress.IPv4Interface('100.70.1.2/24')
        self.assertIn('Carrier-grade NAT', self.run_nat(m, address=cg))


class NtpVerdicts(unittest.TestCase):
    def run_ntp(self, replies, target='', synced=True):
        hosts = {'time.cloudflare.com': '162.159.200.1', 'pool.ntp.org': '5.6.7.8',
                 'time.windows.com': '20.101.57.9', 'time.google.com': '216.239.35.0'}
        j = job()
        with patch.object(C, 'context', return_value=ADDR), \
             patch.object(C.N, 'default_gateway', return_value='192.168.10.1'), \
             patch.object(C, 'configured_ntp_servers', return_value=[]), \
             patch.object(C, 'local_sync', return_value=synced), \
             patch.object(C, 'lookup', side_effect=lambda j, h, s: hosts.get(h, h)), \
             patch.object(C, 'udp_socket', return_value=FakeSock()), \
             patch.object(C, 'ntp_query', side_effect=lambda s, ip, **k: replies.get(ip)):
            C.ntp(j, 'eth0', target)
        return cards(j)

    @staticmethod
    def r(offset, stratum=1, li=0, refid='GPS'):
        return dict(li=li, version=4, mode=4, stratum=stratum, refid=refid, offset=offset, delay=.02)

    def public(self, offset=0.0):
        return {ip: self.r(offset) for ip in ('162.159.200.1', '5.6.7.8', '20.101.57.9', '216.239.35.0')}

    def test_healthy(self):
        c = self.run_ntp(self.public(.002))
        self.assertEqual(c["This Pi's clock"]['colour'], D.T.GOOD)
        self.assertEqual(c['Gateway: 192.168.10.1']['value'], 'No reply')
        self.assertEqual(c['Gateway: 192.168.10.1']['colour'], D.T.WARN)   # normal for routers
        self.assertEqual(c['Public: pool.ntp.org']['value'], 'Agrees')

    def test_pi_clock_out_by_ten_minutes(self):
        c = self.run_ntp(self.public(600.0), synced=False)
        self.assertEqual(c["This Pi's clock"]['colour'], D.T.BAD)
        self.assertIn('Kerberos', c["This Pi's clock"]['detail'])
        self.assertEqual(c['Pi time sync']['value'], 'Not synchronised')

    def test_wrong_domain_controller_stands_out(self):
        replies = self.public(.01)
        replies['10.1.1.5'] = self.r(95.0, stratum=3, refid='10.1.1.1')
        c = self.run_ntp(replies, target='10.1.1.5')
        dc = c['Your server: 10.1.1.5']
        self.assertEqual(dc['colour'], D.T.BAD)
        self.assertIn('vs others', dc['value'])

    def test_unsynchronised_and_kiss_of_death(self):
        replies = self.public()
        replies['192.168.10.1'] = self.r(0, stratum=16, li=3, refid='INIT')
        replies['5.6.7.8'] = self.r(0, stratum=0, refid='RATE')
        c = self.run_ntp(replies)
        self.assertEqual(c['Gateway: 192.168.10.1']['value'], 'Not synchronised')
        self.assertIn('Rate limited', c['Public: pool.ntp.org']['value'])

    def test_udp_123_blocked(self):
        c = self.run_ntp({})
        self.assertEqual(c['Public NTP']['colour'], D.T.BAD)


class M365Verdicts(unittest.TestCase):
    def run_m365(self, tls, relay_udp, tenant=''):
        j = job()
        with patch.object(C, 'context', return_value=ADDR), \
             patch.object(C, 'resolve', side_effect=lambda j, h, s, server=None: '52.0.0.1'), \
             patch.object(C, 'tls_probe', side_effect=lambda i, s, ip, host: dict(tls(host))), \
             patch.object(C, 'udp_socket', return_value=FakeSock()), \
             patch.object(C, 'stun_exchange', side_effect=lambda s, ip, port, **k: relay_udp(port)):
            C.m365(j, 'eth0', tenant)
        return cards(j)

    ok = staticmethod(lambda host: dict(connect_ms=18, ok=True, issuer='Microsoft Corporation', error=''))

    def test_all_good_with_tenant(self):
        c = self.run_m365(self.ok, lambda port: (('', 0), 30), tenant='contoso')
        self.assertIn('TLS OK', c['SharePoint']['value'])
        self.assertIn('contoso-my.sharepoint.com', c['OneDrive']['detail'])
        self.assertEqual(c['Teams UDP 3481']['colour'], D.T.GOOD)
        self.assertEqual(c['Verdict']['value'], 'Ready for Microsoft 365')

    def test_tls_inspection_and_blocked_media(self):
        inspected = lambda host: dict(connect_ms=20, ok=False, issuer='Fortinet', error='self signed')
        c = self.run_m365(inspected, lambda port: None)
        self.assertEqual(c['Exchange Online']['value'], 'TLS inspected')
        self.assertIn('Fortinet', c['Verdict: TLS inspection']['detail'])
        self.assertEqual(c['Verdict: Teams media']['value'], 'Will fall back to TCP')
        self.assertTrue(list(c)[0].startswith('Verdict'), 'verdicts lead the cards')
        self.assertNotIn('Verdict', c)

    def test_trusted_inspection_ca_is_still_caught(self):
        resigned = lambda host: dict(connect_ms=20, ok=True, issuer='Contoso Proxy CA', error='')
        c = self.run_m365(resigned, lambda port: (('', 0), 30))
        self.assertEqual(c['Teams']['value'], 'TLS inspected')

    def test_slow_path(self):
        slow = lambda host: dict(connect_ms=180, ok=True, issuer='DigiCert Inc', error='')
        c = self.run_m365(slow, lambda port: (('', 0), 30))
        self.assertIn('Over 100 ms', c['Verdict: latency']['value'])


class CloudMenu(unittest.TestCase):
    def test_cloud_tab_and_screens(self):
        import tempfile
        from netmon.app import App
        from netmon.config import Config
        from netmon.display import HeadlessDisplay
        from netmon.screens.menu import MenuScreen
        from netmon.screens.diagnostics import NtpScreen, NatScreen, M365Screen
        for size in ((480, 320), (320, 480)):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as d:
                with patch.object(App, '_status_loop', lambda self: None):
                    app = App(Config(d + '/c.json'), HeadlessDisplay(size))
                menu = MenuScreen(app); app.push(menu)
                labels = [t.label for t in menu.tabs]
                self.assertEqual(labels, ['Link', 'Tests', 'Cloud', 'Discover', 'Device'])
                menu.select_tab(2)
                self.assertEqual([t.label for t in menu.tiles][:3], ['365 / Teams', 'NAT / STUN', 'NTP Check'])
                for cls in (NtpScreen, NatScreen, M365Screen):
                    s = cls(app); app.push(s)
                    self.assertTrue(s.btn_target.label.endswith(')'), s.btn_target.label)
                    self.assertEqual(s.accent, D.T.VIOLET)
                    app.render(); app.pop()


if __name__ == '__main__':
    unittest.main()
