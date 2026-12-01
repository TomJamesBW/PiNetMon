"""Regression checks for persisted settings, capture failures and ping accounting."""
import errno
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import Mock, patch

from netmon.config import Config
from netmon.tools.capture import Capture
from netmon.screens.ping import PingScreen


class ReliabilityTests(unittest.TestCase):
    def test_config_flushes_file_before_replace_and_directory_afterwards(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = Config(str(Path(directory) / 'config.json'))
            events = []
            fsync, replace = os.fsync, os.replace
            def sync(fd):
                events.append('directory' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
                fsync(fd)
            def commit(src, dst):
                # The JSON is complete before the atomic replacement happens.
                self.assertEqual(json.loads(Path(src).read_text())['device_name'], 'Kit 02')
                events.append('replace')
                replace(src, dst)
            cfg.set('device_name', 'Kit 02', save=False)
            with patch('netmon.config.os.fsync', side_effect=sync), \
                 patch('netmon.config.os.replace', side_effect=commit):
                self.assertTrue(cfg.save())
            self.assertEqual(events, ['file', 'replace', 'directory'])
            self.assertEqual(Config(cfg.path).get('device_name'), 'Kit 02')
            self.assertEqual(list(Path(directory).glob('.netmon-*')), [])

    def test_failed_flush_keeps_previous_config_and_removes_temporary_files(self):
        with tempfile.TemporaryDirectory() as directory:
            primary, fallback = (str(Path(directory) / name) for name in ('config.json', 'fallback.json'))
            cfg = Config(primary)
            cfg.set('device_name', 'Original')
            cfg.set('device_name', 'Unsaved', save=False)
            with patch('netmon.config.os.path.expanduser', return_value=fallback), \
                 patch('netmon.config.os.fsync', side_effect=OSError(errno.EIO, 'write failure')):
                self.assertFalse(cfg.save())
            self.assertEqual(json.loads(Path(primary).read_text())['device_name'], 'Original')
            self.assertFalse(Path(fallback).exists())
            self.assertEqual(list(Path(directory).glob('.netmon-*')), [])

    def test_relative_config_path_stays_in_requested_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            old_cwd = os.getcwd()
            try:
                os.chdir(directory)
                cfg = Config('settings.json')
                self.assertTrue(cfg.save())
                self.assertTrue(Path('settings.json').exists())
                self.assertEqual(cfg.path, 'settings.json')
            finally:
                os.chdir(old_cwd)

    def test_independent_config_writers_do_not_share_temporary_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / 'config.json')
            first, second = Config(path), Config(path)
            first.set('device_name', 'One', save=False)
            second.set('device_name', 'Two', save=False)
            ready = threading.Barrier(2)
            sources = []
            replace = os.replace
            def commit(src, dst):
                sources.append(src)
                ready.wait(timeout=5)
                replace(src, dst)
            with patch('netmon.config.os.replace', side_effect=commit), ThreadPoolExecutor(2) as executor:
                results = list(executor.map(lambda cfg: cfg.save(), (first, second)))
            self.assertEqual(results, [True, True])
            self.assertEqual(len(set(sources)), 2)
            self.assertIn(Config(path).get('device_name'), ('One', 'Two'))
            self.assertEqual(list(Path(directory).glob('.netmon-*')), [])

    def test_captures_in_same_second_have_distinct_paths(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch('netmon.tools.capture.time.strftime', return_value='20261129-120000'):
            first = Capture('eth0', dest_dir=directory)
            second = Capture('eth0', dest_dir=directory)
            self.assertNotEqual(first.path, second.path)

    def test_capture_reaps_both_children_after_usb_write_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            cap = Capture('eth0', dest_dir=directory)
            cap.p1, cap.p2 = Mock(), Mock()
            cap.p1.poll.return_value = cap.p2.poll.return_value = None
            with patch.object(cap, '_run', side_effect=OSError(errno.ENOSPC, 'disk full')):
                cap.run()
            self.assertTrue(cap.finished)
            self.assertIn('write failed', cap.error)
            cap.p1.send_signal.assert_called_once()
            cap.p1.wait.assert_called_once_with(timeout=2)
            cap.p2.wait.assert_called_once_with(timeout=2)
            cap.p2.stdin.close.assert_called_once()
            for process in (cap.p1, cap.p2):
                process.stdout.close.assert_called_once()
                process.stderr.close.assert_called_once()

    def test_cancelled_capture_does_not_start_tcpdump(self):
        with tempfile.TemporaryDirectory() as directory:
            cap = Capture('eth0', dest_dir=directory)
            cap.stop()
            with patch('netmon.tools.capture.subprocess.Popen') as launch:
                cap.run()
            launch.assert_not_called()
            self.assertTrue(cap.finished)
            self.assertFalse(Path(cap.path).exists())

    def test_existing_capture_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            cap = Capture('eth0', dest_dir=directory)
            Path(cap.path).write_bytes(b'previous capture')
            processes = [Mock(), Mock()]
            for process in processes:
                process.poll.return_value = None
            with patch('netmon.tools.capture.subprocess.Popen', side_effect=processes), \
                 patch.object(cap, '_read_decoded'), patch.object(cap, '_read_errors'):
                cap.run()
            self.assertTrue(cap.finished)
            self.assertIn('write failed', cap.error)
            self.assertEqual(Path(cap.path).read_bytes(), b'previous capture')
            processes[0].send_signal.assert_called_once()

    def ping(self):
        screen = PingScreen.__new__(PingScreen)
        screen.reset_stats()
        return screen

    def test_duplicate_reply_does_not_reduce_loss_or_inflate_average(self):
        screen = self.ping()
        reply = '64 bytes from 1.1.1.1: icmp_seq=1 time=4.2 ms'
        screen.on_line(reply)
        screen.on_line(reply + ' (DUP!)')
        self.assertEqual((screen.max_seq, screen.recv), (1, 1))
        self.assertEqual(screen.rtts, [4.2])
        self.assertEqual(screen.history, [4.2])

    def test_late_reply_repairs_loss_marker_in_sequence_order(self):
        screen = self.ping()
        screen.on_line('no answer yet for icmp_seq=1')
        screen.on_line('64 bytes from 1.1.1.1: icmp_seq=2 time=2.0 ms')
        screen.on_line('64 bytes from 1.1.1.1: icmp_seq=1 time=12.0 ms')
        self.assertEqual(screen.history, [12.0, 2.0])
        self.assertEqual((screen.max_seq, screen.recv), (2, 2))
        screen.on_line('no answer yet for icmp_seq=1')
        self.assertEqual(screen.history, [12.0, 2.0])

    def test_sequence_wrap_does_not_turn_successful_long_test_into_loss(self):
        screen = self.ping()
        for seq in (65535, 0, 1):
            screen.on_line(f'64 bytes from 1.1.1.1: icmp_seq={seq} time=1.0 ms')
        self.assertEqual(screen.max_seq, 65537)
        self.assertEqual(screen.recv, 3)
        self.assertEqual(screen.history, [1.0, 1.0, 1.0])


if __name__ == '__main__':
    unittest.main()
