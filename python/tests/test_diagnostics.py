"""Offline outcomes, interface binding, uncertainty and UI lifecycle checks."""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
import pygame
pygame.font.init()
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from netmon import theme as T
from netmon.tools import diagnostics as D


class Job:
    def __init__(self):
        self.cancel = False
        self.results = []
        self.lines = []
    def emit(self, text, colour=None):
        self.lines.append((text, colour))


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.job = Job()
        self.info = patch.object(D.N, 'link_info', return_value=dict(exists=True, carrier=True,
                                mtu='1500', mac='02:00:00:00:00:01'))
        self.ip = patch.object(D.N, 'ipv4_cidr', return_value='192.0.2.2/24')
        self.info.start(); self.ip.start()
        self.addCleanup(self.info.stop); self.addCleanup(self.ip.stop)

    def test_mtu_threshold_and_bound_interface(self):
        sizes = []
        def probe(job, args, timeout):
            self.assertEqual(args[args.index('-I') + 1], 'eth1')
            self.assertEqual(args[args.index('-M') + 1], 'do')
            size = int(args[args.index('-s') + 1]) + 28
            sizes.append(size)
            return (0, 'reply') if size <= 1492 else (1, 'Frag needed and DF set')
        with patch.object(D, 'command', side_effect=probe):
            D.run(self.job, 'mtu', 'eth1', '198.51.100.1')
        self.assertEqual(self.job.results[-1]['value'], '1492 bytes')
        self.assertLessEqual(len(sizes), 13)
        self.assertLessEqual(max(sizes), 1500)

    def test_mtu_local_ceiling_is_lower_bound(self):
        with patch.object(D, 'command', return_value=(0, 'reply')):
            D.mtu(self.job, 'eth0', '198.51.100.1')
        self.assertEqual(self.job.results[-1]['value'], 'At least 1500 bytes')

    def test_mtu_silent_small_probe_is_inconclusive(self):
        with patch.object(D, 'command', return_value=(1, '100% packet loss')) as cmd:
            D.mtu(self.job, 'eth0', '198.51.100.1')
        cmd.assert_called_once()
        self.assertEqual(self.job.results[-1]['value'], 'Inconclusive')

    def test_mtu_silent_larger_probe_never_becomes_limit(self):
        with patch.object(D, 'command', side_effect=[(0, 'reply'), (1, '100% packet loss')]):
            D.mtu(self.job, 'eth0', '198.51.100.1')
        self.assertEqual(self.job.results[-2]['value'], 'Inconclusive')
        self.assertEqual(self.job.results[-1]['value'], '68 bytes')

    def arp(self, target, output, rc=0):
        with patch.object(D, 'command', return_value=(rc, output)) as cmd:
            D.duplicate(self.job, 'eth1', target)
        return cmd

    def test_duplicate_current_ip_one_foreign_mac(self):
        cmd = self.arp('', 'Unicast reply from 192.0.2.2 [02:00:00:00:00:02]\nReceived 1 response(s)')
        self.assertEqual(self.job.results[-1]['value'], 'Possible duplicate IP')
        self.assertIn('-b', cmd.call_args.args[1])
        self.assertEqual(cmd.call_args.args[1][-1], '192.0.2.2')
        self.assertIn('eth1', cmd.call_args.args[1])

    def test_other_ip_one_owner_is_not_duplicate(self):
        self.arp('192.0.2.4', 'Unicast reply from 192.0.2.4 [02:00:00:00:00:02]\nReceived 3 response(s)')
        self.assertEqual(self.job.results[-1]['value'], 'One responder observed')

    def test_other_ip_multiple_owners_possible_conflict(self):
        self.arp('192.0.2.4', '[02:00:00:00:00:02]\n[02:00:00:00:00:03]\nReceived 2 response(s)')
        self.assertEqual(self.job.results[-1]['value'], 'Possible duplicate IP')

    def test_no_arp_response_does_not_guarantee_free(self):
        self.arp('', 'Received 0 response(s)', 1)
        self.assertEqual(self.job.results[-1]['colour'], T.WARN)
        self.assertEqual(self.job.results[-1]['value'], 'No other responder')

    def test_arp_errors_do_not_become_free(self):
        self.arp('', 'Permission denied', 1)
        self.assertEqual(self.job.results[-1]['value'], 'Inconclusive')

    def test_offsubnet_rejected_without_packets(self):
        cmd = self.arp('198.51.100.1', '')
        cmd.assert_not_called()

    def test_link_down_rejected_without_packets(self):
        with patch.object(D.N, 'link_info', return_value={'exists': True, 'carrier': False}), \
             patch.object(D, 'command') as cmd:
            D.mtu(self.job, 'eth0', '198.51.100.1')
        cmd.assert_not_called()

    def test_connectivity_continues_after_blocked_gateway_and_pins_https(self):
        def command(job, args, timeout):
            if args[0] == 'ping':
                return 1, '100% packet loss'
            if args[0] == 'dig':
                self.assertIn('@192.0.2.53', args)
                self.assertIn('192.0.2.2', args)
                return 0, '198.51.100.80\n'
            self.assertEqual(args[args.index('--interface') + 1], 'eth1')
            if args[-1] == 'https://speed.cloudflare.com/meta':
                return 0, '{"clientIp": "203.0.113.9", "asn": 64500, "asOrganization": "Example ISP", "city": "Kent", "country": "GB"}'
            self.assertIn('example.com:443:198.51.100.80', args)
            self.assertNotIn('-k', args)
            self.assertIn('--noproxy', args)
            return 0, '503'
        with patch.object(D.N, 'default_gateway', return_value='192.0.2.1'), \
             patch.object(D.N, 'dns_servers', return_value=['192.0.2.53']), \
             patch.object(D, 'command', side_effect=command), \
             patch.object(D.socket, 'socket') as sock:
            D.connectivity(self.job, 'eth1', 'example.com')
        s = sock.return_value.__enter__.return_value
        s.setsockopt.assert_called_once()
        s.bind.assert_called_once_with(('192.0.2.2', 0))
        s.connect.assert_called_once_with(('198.51.100.80', 443))
        self.assertEqual(self.job.results[0]['colour'], T.WARN)
        self.assertEqual(self.job.results[-2]['value'], 'HTTP 503')
        self.assertEqual(self.job.results[-1]['title'], 'Public IP / ISP')
        self.assertEqual(self.job.results[-1]['value'], '203.0.113.9')
        self.assertEqual(self.job.results[-1]['detail'], 'Example ISP (AS64500)')

    def test_public_ip_lookup_failure_is_informational(self):
        with patch.object(D, 'command', return_value=(28, 'timed out')):
            D.public_ip(self.job, 'eth0')
        r = self.job.results[-1]
        self.assertEqual(r['value'], 'Lookup unavailable')
        self.assertEqual(r['colour'], T.WARN)

    def test_dns_failure_does_not_fall_back_to_system_route(self):
        with patch.object(D.N, 'default_gateway', return_value=None), \
             patch.object(D.N, 'dns_servers', return_value=['192.0.2.53']), \
             patch.object(D, 'command', return_value=(9, 'timed out')), \
             patch.object(D.socket, 'socket') as sock:
            D.connectivity(self.job, 'eth1', 'example.com')
        sock.assert_not_called()
        self.assertEqual(self.job.results[-1]['value'], 'No IPv4 answer')

    def test_command_missing_and_cancelled(self):
        with patch.object(D.subprocess, 'Popen', side_effect=FileNotFoundError):
            self.assertEqual(D.command(self.job, ['missing'])[0], 127)
        self.job.cancel = True
        with patch.object(D.subprocess, 'Popen') as process:
            with self.assertRaises(D.Cancelled):
                D.command(self.job, ['ping'])
        process.assert_not_called()

    def test_stop_terminates_running_command(self):
        process = MagicMock()
        def launch(*args, **kwargs):
            self.job.cancel = True
            return process
        process.__enter__.return_value = process
        process.communicate.return_value = ('partial', None)
        with patch.object(D.subprocess, 'Popen', side_effect=launch):
            with self.assertRaises(D.Cancelled):
                D.command(self.job, ['ping'])
        process.kill.assert_called_once()

    def test_screens_both_sizes_and_view_preserves_job(self):
        from netmon.app import App
        from netmon.config import Config
        from netmon.display import HeadlessDisplay
        from netmon.screens.diagnostics import MtuScreen, DuplicateScreen, ConnectivityScreen
        with tempfile.TemporaryDirectory() as tmp, patch.object(App, '_status_loop', lambda self: None):
            for size in ((320, 480), (480, 320)):
                app = App(Config(tmp + '/config'), HeadlessDisplay(size))
                for cls in (MtuScreen, DuplicateScreen, ConnectivityScreen):
                    screen = cls(app)
                    job = SimpleNamespace(running=True, results=[dict(title='Check', value='Pass',
                         detail='Sample', colour=T.GOOD)], lines=[('retained RAW evidence', None)])
                    screen.job = job
                    app.push(screen); screen.update(); app.render()
                    screen.toggle_result_view(); app.render()
                    self.assertIs(screen.job, job)
                    self.assertIn('retained RAW evidence', screen._raw_snapshot)
                    self.assertTrue(job.running)
                    screen.job = None
                    app.pop()


if __name__ == '__main__':
    unittest.main()
