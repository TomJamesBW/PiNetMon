"""Settings > Console: leave PiNetMon for a tty1 login on the panel, and come back on exit."""
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pygame
pygame.font.init()
from netmon import console as C
from netmon import display as D
from netmon import device as DEV
from netmon import keys as K
from netmon.app import App
from netmon.config import Config
from netmon.screens.power import PowerScreen, SHELL_UNIT
from netmon.screens.settings import SettingsScreen

ROOT = Path(__file__).resolve().parents[2]


def capabilities(*bits, width=64):
    words = [0] * (768 // width)
    for bit in bits:
        words[bit // width] |= 1 << (bit % width)
    while len(words) > 1 and not words[-1]:
        words.pop()
    return ' '.join(f'{w:x}' for w in reversed(words))


class ShellConsoleTests(unittest.TestCase):
    def app(self, directory, size=(480, 320)):
        return App(Config(str(Path(directory) / 'config.json')), D.HeadlessDisplay(size))

    def test_unit_conflicts_with_the_app_and_brings_it_back(self):
        unit = (ROOT / 'netmon-shell.service').read_text()
        self.assertIn('Conflicts=netmon.service netmon-console.service getty@tty1.service', unit)
        self.assertIn('ExecStartPre=-/usr/local/bin/netmon --console-open', unit)
        self.assertIn('ExecStartPre=-/usr/local/bin/netmon --console-restore', unit)
        self.assertIn('TTYPath=/dev/tty1', unit)
        self.assertIn('-t 120', unit)                       # no login: back to PiNetMon
        stop = next(line for line in unit.splitlines() if line.startswith('ExecStopPost='))
        self.assertIn('start netmon.service', stop)
        self.assertIn('stopping', stop)                     # never during shutdown
        self.assertNotIn('[Install]', unit)                 # on demand only

    def test_installer_package_and_uninstaller_carry_the_unit(self):
        install = (ROOT / 'install.sh').read_text()
        self.assertIn('/etc/systemd/system/netmon-shell.service', install)
        self.assertIn('/etc/profile.d/netmon-shell.sh', install)
        self.assertNotIn('systemctl enable netmon-shell', install)
        package = (ROOT / 'tools' / 'make_package.sh').read_text()
        self.assertIn('netmon-shell.service', package)
        self.assertIn('tools/netmon-profile.sh', package)
        uninstall = (ROOT / 'uninstall.sh').read_text()
        self.assertIn('netmon-shell.service', uninstall)
        self.assertIn('/etc/profile.d/netmon-shell.sh', uninstall)

    def test_keyboard_detection_reads_sysfs_with_kernel_word_size(self):
        for machine, width in (('aarch64', 64), ('armv7l', 32)):
            with self.subTest(machine=machine), tempfile.TemporaryDirectory() as directory, \
                 patch('os.uname', return_value=SimpleNamespace(machine=machine)):
                root = Path(directory)
                touch = root / 'event0' / 'device' / 'capabilities'
                touch.mkdir(parents=True)
                (touch / 'key').write_text(capabilities(330, width=width) + '\n')   # BTN_TOUCH only
                self.assertFalse(K.keyboard_present(str(root)))
                board = root / 'event1' / 'device' / 'capabilities'
                board.mkdir(parents=True)
                (board / 'key').write_text(capabilities(28, 30, 103, width=width) + '\n')
                self.assertTrue(K.keyboard_present(str(root)))

    def test_console_tile_needs_a_keyboard_except_on_keyboard_units(self):
        for keyboard, present, shown in ((False, False, False), (False, True, True), (True, False, True)):
            with self.subTest(keyboard=keyboard, present=present), tempfile.TemporaryDirectory() as directory, \
                 patch.object(App, '_status_loop', lambda self: None), \
                 patch.object(SettingsScreen, 'bt_label', return_value='Auto'), \
                 patch('netmon.screens.settings.keyboard_present', return_value=present):
                app = self.app(directory)
                app.profile = DEV.Profile('test', 'Test', keyboard=keyboard)
                screen = SettingsScreen(app)
                self.assertEqual('shell' in screen.btns, shown)
                if shown:
                    self.assertEqual(screen.btns['shell'].sub, 'bash · exit returns')
                tiles = [b.rect for b in screen.btns.values()]
                for i, rect in enumerate(tiles):
                    self.assertTrue(pygame.Rect((0, app.hdr_h), (app.W, app.H - app.hdr_h)).contains(rect))
                    self.assertFalse(any(rect.colliderect(other) for other in tiles[i + 1:]))

    def test_shell_request_starts_the_unit_and_failure_is_recoverable(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(App, '_status_loop', lambda self: None):
            app = self.app(directory, (320, 480))
            screen = PowerScreen(app, 'shell')
            with patch('netmon.screens.power.N.sh', return_value=(0, '')) as request:
                screen.request(SimpleNamespace())
            request.assert_called_once_with(['systemctl', '--no-block', 'start', SHELL_UNIT], 8)
            self.assertIsNone(screen.error)
            surf = pygame.Surface((320, 480))
            screen.draw(surf)
            with patch('netmon.screens.power.N.sh', return_value=(5, 'Unit netmon-shell.service not found.')):
                screen.request(SimpleNamespace())
            self.assertIn('install.sh', screen.error)
            app.power_action = 'shell'
            self.assertTrue(screen.update())
            self.assertIsNone(app.power_action)
            self.assertTrue(screen.b_back.visible)
            screen.draw(surf)

    def test_open_moves_tty1_to_the_panel_and_switches_to_it(self):
        calls = []
        opened = {}

        def fake_open(path, flags):
            fd = 100 + len(opened)
            opened[fd] = path
            return fd

        def fake_ioctl(fd, request, arg):
            calls.append((opened[fd], request, arg))
            return 0

        with tempfile.TemporaryDirectory() as directory:
            guard = C.ConsoleGuard(Path(directory) / 'sys', Path(directory) / 'state')
            with patch('netmon.console.os.open', side_effect=fake_open), \
                 patch('netmon.console.os.close'), patch('netmon.console.os.write'), \
                 patch('netmon.console.fcntl.ioctl', side_effect=fake_ioctl):
                self.assertTrue(C.open_text_console(guard, fb='/dev/fb1'))
        self.assertIn(('/dev/fb1', C.FBIOPUT_CON2FBMAP, struct.pack('II', 1, 1)), calls)
        self.assertEqual(calls[-1][1:], (C.VT_ACTIVATE, 1))
        self.assertIn((C.KDSETMODE, C.KD_TEXT), [c[1:] for c in calls])
        self.assertFalse(C.map_console(1, 'not-a-framebuffer'))


if __name__ == '__main__':
    unittest.main()
