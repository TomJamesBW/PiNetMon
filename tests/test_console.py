"""Framebuffer console protection without opening real Linux devices or sysfs."""
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import os
import tempfile
import unittest
os.environ['SDL_VIDEODRIVER'] = 'dummy'
import pygame
pygame.font.init()
from netmon.console import ConsoleGuard
from netmon import display as D
from netmon.app import App


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.sys = self.root / 'sys'
        self.state = self.root / 'run' / 'console-bindings'
        self.guard = ConsoleGuard(self.sys, self.state)

    def driver(self, number, name, bound=1):
        path = self.sys / ('vtcon' + str(number))
        path.mkdir(parents=True)
        (path / 'name').write_text(name)
        (path / 'bind').write_text(str(bound) + '\n')
        return path / 'bind'

    def test_only_framebuffer_console_detached(self):
        dummy = self.driver(0, '(S) dummy device')
        framebuffer = self.driver(1, '(M) frame buffer device')
        self.assertTrue(self.guard.hold())
        self.assertTrue(self.guard.detached)
        self.assertEqual(framebuffer.read_text(), '0\n')
        self.assertEqual(dummy.read_text(), '1\n')
        self.assertEqual(self.state.read_text(), 'vtcon1\n')
        self.assertFalse(self.guard.hold())

    def test_handover_and_restore_original_bindings_only(self):
        active = self.driver(1, '(M) frame buffer device')
        disabled = self.driver(2, '(M) framebuffer device', 0)
        self.guard.hold()
        other = ConsoleGuard(self.sys, self.state)
        self.assertFalse(other.hold())
        self.assertTrue(other.restore())
        self.assertEqual(active.read_text(), '1\n')
        self.assertEqual(disabled.read_text(), '0\n')
        self.assertFalse(self.state.exists())

    def test_late_registration_and_rebinding_detected(self):
        self.guard.hold()
        framebuffer = self.driver(1, 'frame buffer device')
        self.assertTrue(self.guard.hold())
        revision = self.guard.revision
        framebuffer.write_text('1\n')
        other = ConsoleGuard(self.sys, self.state)
        self.assertTrue(other.hold())
        self.assertNotEqual(self.guard.revision, revision)
        self.assertTrue(self.guard.restore())
        self.assertEqual(framebuffer.read_text(), '1\n')

    def test_failure_is_visible_and_recoverable(self):
        self.driver(1, 'frame buffer device')
        original = Path.write_text
        def write(path, text, *a, **kw):
            if path.name == 'bind' and text == '0\n':
                raise PermissionError('denied')
            return original(path, text, *a, **kw)
        with patch.object(Path, 'write_text', write), patch('builtins.print') as warning:
            self.assertFalse(self.guard.hold())
            self.assertFalse(self.guard.detached)
            warning.assert_called_once()
        self.assertTrue(self.guard.hold())

    def test_restore_validates_saved_names_and_driver_identity(self):
        dummy = self.driver(0, 'dummy device')
        fb = self.driver(1, 'frame buffer device', 0)
        self.state.parent.mkdir()
        self.state.write_text('vtcon0\nvtcon1\n../../etc/passwd\n')
        self.assertFalse(self.guard.restore())
        self.assertEqual(dummy.read_text(), '1\n')
        self.assertEqual(fb.read_text(), '1\n')
        self.assertEqual(self.state.read_text(), 'vtcon0\n')

    def test_rebind_from_watcher_invalidates_cached_frame(self):
        fb = D.FBDisplay.__new__(D.FBDisplay)
        fb.console_guard = SimpleNamespace(hold=lambda: False, revision=2)
        fb._console_revision = 1
        fb._console_check_at = 0
        fb.last = 'cached pixels'
        queue = Queue()
        fb.poll(queue)
        self.assertIsNone(fb.last)
        self.assertEqual(queue.get_nowait(), ('redraw',))
        self.assertEqual(fb._console_revision, 2)

    def test_redraw_preserves_idle_and_touch_state(self):
        app = SimpleNamespace(dirty=False, last_input=123, _track_hold=MagicMock(), stack=[])
        App.handle(app, ('redraw',))
        self.assertTrue(app.dirty)
        self.assertEqual(app.last_input, 123)
        app._track_hold.assert_not_called()

    def test_failed_console_ioctl_does_not_leak_file_descriptor(self):
        fb = D.FBDisplay.__new__(D.FBDisplay)
        with patch.object(D.os, 'open', side_effect=[8, 9]), \
             patch.object(D.os, 'write'), patch.object(D.fcntl, 'ioctl', side_effect=OSError), \
             patch.object(D.os, 'close') as close:
            fb._console(D.KD_GRAPHICS)
        self.assertEqual([c.args[0] for c in close.call_args_list], [8, 9])

    def test_guard_stops_after_other_services_and_keeps_journal_output(self):
        root = Path(__file__).resolve().parents[1]
        service = (root / 'netmon-console.service').read_text()
        self.assertIn('DefaultDependencies=no', service)
        self.assertIn('Before=sysinit.target netmon-splash.service netmon.service shutdown.target', service)
        self.assertIn('StandardOutput=journal', service)
        self.assertNotIn('ExecStop=', service)
        uninstall = (root / 'uninstall.sh').read_text()
        self.assertLess(uninstall.index('disable --now netmon-console'), uninstall.index('netmon.console --restore'))


if __name__ == '__main__':
    unittest.main()
