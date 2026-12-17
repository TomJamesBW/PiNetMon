"""Waveshare PocketTerm35 build: device profile, 640 x 480 scaling, keyboard and D-pad,
low-power warning, installer and updater wiring. Runs offline with no hardware."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
ROOT = Path(__file__).resolve().parents[2]   # repository root (installer, services, devices)
sys.path.insert(0, str(ROOT / "python"))
import pygame
pygame.font.init()

from netmon import device as DEV, display as D, keys as K, supply, theme as T
from netmon.app import App
from netmon.config import Config
from netmon.widgets import ListView

SIZE = (640, 480)


class PocketBase(unittest.TestCase):
    """Selects the PocketTerm35 profile and scale; always restores the standard build."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        DEV.set_current('pocketterm35')
        T.set_ui_scale(DEV.current().ui_scale(SIZE))
        self.status_patch = patch.object(App, '_status_loop', lambda self: None)
        self.status_patch.start()
        supply.reset()

    def tearDown(self):
        self.status_patch.stop()
        DEV.set_current('standard')
        T.set_ui_scale(1.0)
        self.tmp.cleanup()

    def app(self, size=SIZE):
        app = App(Config(str(Path(self.tmp.name) / 'config.json')), D.HeadlessDisplay(size))
        app.status = {'iface': 'eth0', 'auto': True, 'exists': True, 'up': True, 'speed': 1000,
                      'duplex': 'full', 'wireless': False, 'ip': '192.168.1.20/24'}
        app.refresh_status = lambda: None
        app.check_idle = lambda: None
        return app

    def key(self, app, name, char=''):
        app.handle(('key', name, char))


class ProfileTests(unittest.TestCase):
    def tearDown(self):
        DEV.set_current('standard')
        T.set_ui_scale(1.0)

    def test_profile_is_read_from_installer_file_and_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'device'
            self.assertEqual(DEV.read_name(str(path)), 'standard')
            path.write_text('pocketterm35\n')
            with patch.dict(os.environ, {'NETMON_DEVICE': ''}):
                self.assertEqual(DEV.read_name(str(path)), 'pocketterm35')
            path.write_text('something-else\n')
            self.assertEqual(DEV.read_name(str(path)), 'standard')
            with patch.dict(os.environ, {'NETMON_DEVICE': 'pocketterm35'}):
                self.assertEqual(DEV.read_name(str(path)), 'pocketterm35')
        with self.assertRaises(ValueError):
            DEV.set_current('nope')

    def test_profiles_describe_the_hardware_differences(self):
        std, pt = DEV.PROFILES['standard'], DEV.PROFILES['pocketterm35']
        self.assertTrue(std.rotate and std.calibrate and not std.keyboard)
        self.assertFalse(pt.rotate or pt.calibrate)
        self.assertTrue(pt.keyboard and pt.supply_monitor)
        self.assertEqual(pt.panel, (640, 480))
        self.assertAlmostEqual(pt.ui_scale((640, 480)), 4 / 3)
        self.assertEqual(std.ui_scale((480, 320)), 1.0)

    def test_scale_is_an_exact_no_op_on_the_standard_panel(self):
        T.set_ui_scale(1.0)
        self.assertIs(T.P(37), 37)
        self.assertEqual(T.P((4, 6)), (4, 6))
        small = T.font(12).get_height()
        T.set_ui_scale(4 / 3)
        self.assertEqual(T.P(36), 48)
        self.assertEqual(T.P((3, 6)), (4, 8))
        self.assertGreater(T.font(12).get_height(), small)
        self.assertAlmostEqual(T.U(48), 36)

    def test_framebuffer_choice_prefers_the_known_panel(self):
        fbs = [('/dev/fb0', 'vc4drmfb', 640, 480), ('/dev/fb1', 'other', 800, 600)]
        with patch.object(D, 'list_framebuffers', return_value=fbs):
            self.assertEqual(D.find_framebuffer(lcd_only=True, panel=(640, 480)), '/dev/fb0')
        drm_other_mode = [('/dev/fb0', 'vc4drmfb', 1280, 720)]
        with patch.object(D, 'list_framebuffers', return_value=drm_other_mode):
            self.assertEqual(D.find_framebuffer(lcd_only=True, panel=(640, 480)), '/dev/fb0')
        with patch.object(D, 'list_framebuffers', return_value=[('/dev/fb0', 'simple', 1920, 1080)]):
            self.assertIsNone(D.find_framebuffer(lcd_only=True, panel=(640, 480)))


class KeyTests(unittest.TestCase):
    def test_stock_pocketterm_keycodes(self):
        self.assertEqual(K.key_event('KEY_UP'), ('key', 'up', ''))
        self.assertEqual(K.key_event('KEY_PAUSE'), ('key', 'pause', ''))    # Start
        self.assertEqual(K.key_event('KEY_SYSRQ'), ('key', 'sysrq', ''))    # Select
        self.assertEqual(K.key_event('KEY_A'), ('key', 'a', 'a'))
        self.assertEqual(K.key_event('KEY_A', shift=True), ('key', 'a', 'A'))
        self.assertEqual(K.key_event('KEY_A', caps=True), ('key', 'a', 'A'))
        self.assertEqual(K.key_event('KEY_1', shift=True), ('key', '1', '!'))
        self.assertEqual(K.key_event('KEY_DOT'), ('key', '.', '.'))
        self.assertEqual(K.key_event('KEY_SPACE'), ('key', 'space', ' '))
        self.assertIsNone(K.key_event('KEY_LEFTSHIFT'))
        self.assertIsNone(K.key_event('KEY_F13'))

    def test_shift_caps_and_repeat(self):
        import queue
        q = queue.Queue()
        kb = K.KeyboardInput.__new__(K.KeyboardInput)
        kb.q, kb.shift, kb.caps = q, set(), False
        kb.feed('KEY_LEFTSHIFT', 1); kb.feed('KEY_S', 1); kb.feed('KEY_LEFTSHIFT', 0)
        kb.feed('KEY_S', 2)                      # auto-repeat types again
        kb.feed('KEY_S', 0)                      # release types nothing
        kb.feed('KEY_CAPSLOCK', 1); kb.feed('KEY_CAPSLOCK', 0); kb.feed('KEY_Q', 1)
        kb.feed(['KEY_MUTE', 'KEY_MIN_INTERESTING'], 1)
        out = [q.get_nowait()[2] for _ in range(q.qsize())]
        self.assertEqual(out, ['S', 's', 'Q'])


class NavigationTests(PocketBase):
    def test_dpad_moves_focus_and_start_opens_a_tool(self):
        from netmon.screens.menu import MenuScreen
        from netmon.screens.portinfo import PortInfoScreen
        app = self.app()
        menu = MenuScreen(app); app.push(menu)
        self.key(app, 'down')                    # first press only shows the focus ring
        self.assertTrue(app.focus.visible)
        first = app.focus.current()
        self.assertIs(first.widget, menu.tabs[0])
        self.key(app, 'right')                   # Link tab -> AutoTest tile
        self.key(app, 'right')                   # -> Port Info tile
        self.assertEqual(app.focus.current().widget.label, 'Port Info')
        app.render()
        with patch.object(PortInfoScreen, 'on_enter', lambda self: None):
            self.key(app, 'pause')               # Start presses
        self.assertIsInstance(app.stack[-1], PortInfoScreen)
        self.key(app, 'sysrq')                   # Select goes back
        self.assertIs(app.stack[-1], menu)
        self.key(app, 'b')                       # B on the menu does nothing
        self.assertIs(app.stack[-1], menu)
        # a touch hides the ring again
        app.handle(('down', 5, 5, 5, 5)); app.handle(('up', 5, 5, 5, 5))
        self.assertFalse(app.focus.visible)

    def test_tabs_and_tiles_are_all_reachable(self):
        from netmon.screens.menu import MenuScreen
        app = self.app()
        menu = MenuScreen(app); app.push(menu)
        self.key(app, 'down')
        for _ in range(4):
            self.key(app, 'down')
        self.assertIs(app.focus.current().widget, menu.tabs[4])
        self.key(app, 'a')                        # A presses: Device tab (fifth)
        self.assertEqual(menu.tab, 4)
        walk = []
        for k in ('right', 'right', 'left', 'up', 'right', 'up', 'left'):
            self.key(app, k)
            walk.append(app.focus.current().widget.label)
        # nearest tile first, then every Device tile is reachable around the grid
        self.assertEqual(walk, ['Make USB ready', 'Host SMB', 'Make USB ready', 'Settings', 'Update',
                                'Interfaces', 'Wake-on-LAN'])

    def test_list_rows_scroll_into_view_and_lr_pages(self):
        from netmon.screens.base import Screen

        class Rows(Screen):
            title = 'Rows'
            def build(self):
                self.picked = []
                self.list = self.add(ListView((10, self.hdr + 10, 300, 200), T.P(40),
                                              lambda *a: None, self.picked.append))
                self.list.set_items(range(30))

        app = self.app()
        app.push(Rows(app)); screen = app.stack[-1]
        self.key(app, 'down')
        self.assertEqual(app.focus.current().index, 0)
        for _ in range(12):
            self.key(app, 'down')
        cur = app.focus.current()
        self.assertEqual(cur.index, 12)
        self.assertGreater(screen.list.offset, 0)
        self.assertTrue(screen.list.rect.contains(cur.rect))
        self.key(app, 'x')                        # X presses as well
        self.assertEqual(screen.picked, [12])
        before = screen.list.offset
        self.key(app, 'r')
        self.assertGreater(screen.list.offset, before)
        for _ in range(15):
            self.key(app, 'l')
        self.assertEqual(screen.list.offset, 0)

    def test_result_pages_turn_with_l_and_r(self):
        from netmon.screens.ping import PingScreen
        app = self.app()
        ping = PingScreen(app); app.push(ping)
        ping.result_graph.set_items([dict(title=f'Card {i}', value=str(i), detail='', colour=T.FG)
                                     for i in range(12)])
        ping.result_graph.page = 0
        with patch.object(app.focus, 'current', return_value=None):
            self.key(app, 'r')
        self.assertEqual(ping.result_graph.page, 1)

    def test_physical_text_entry(self):
        from netmon.screens.settings import SettingsScreen
        from netmon.screens.keyboard import KeyboardScreen
        app = self.app()
        with patch.object(SettingsScreen, 'bt_label', return_value='Auto'):
            settings = SettingsScreen(app); app.push(settings)
            settings.btns['name'].on_tap()
            kb = app.stack[-1]
            self.assertIsInstance(kb, KeyboardScreen)
            self.assertFalse(kb.keys)            # no on-screen keys on this device
            for ch in 'Lab bx':
                self.key(app, 'space' if ch == ' ' else ch.lower(), ch)
            self.assertIs(app.stack[-1], kb)     # b and x typed, not back / press
            self.key(app, 'backspace')
            self.key(app, 'pause')               # Start saves
            self.assertIs(app.stack[-1], settings)
            self.assertEqual(app.cfg.get('device_name'), 'Lab b')
            settings.btns['name'].on_tap()
            self.key(app, 'z', 'z'); self.key(app, 'sysrq')   # Select cancels
            self.assertEqual(app.cfg.get('device_name'), 'Lab b')
            surf = pygame.Surface(SIZE)
            settings.btns['name'].on_tap(); app.stack[-1].draw(surf)

    def test_any_key_wakes_the_screensaver(self):
        from netmon.screens.menu import MenuScreen
        from netmon.screens.screensaver import ScreensaverScreen
        app = self.app()
        app.push(MenuScreen(app)); app.push(ScreensaverScreen(app))
        self.key(app, 'a', 'a')
        self.assertIsInstance(app.stack[-1], MenuScreen)

    def test_popup_buttons_take_focus_and_back_closes_it(self):
        from netmon.screens.menu import MenuScreen
        from netmon.popup import TextPopup
        app = self.app()
        menu = MenuScreen(app); app.push(menu)
        app.popup = TextPopup(app, 'A long switch name', None, menu)
        self.key(app, 'down')
        self.assertEqual(app.focus.current().key, ('popup', 'Close'))
        self.key(app, 'esc')
        self.assertIsNone(app.popup)


class LayoutTests(PocketBase):
    def screens(self, app):
        from netmon.screens.menu import MenuScreen
        menu = MenuScreen(app)
        out = [menu]
        for _, _, _, specs in menu.pages:
            for _, _, _, cls in specs:
                out.append(cls)
        return out

    def test_every_tool_lays_out_inside_the_panel(self):
        from netmon.screens.menu import MenuScreen
        from netmon.screens.bluetooth import BluetoothScreen
        from netmon.screens.wifi import WifiScreen
        app = self.app()
        menu = MenuScreen(app); app.push(menu)
        panel = pygame.Rect((0, 0), SIZE)
        surf = pygame.Surface(SIZE)
        for _, _, _, specs in menu.pages:
            for name, _, _, cls in specs:
                with self.subTest(tool=name), \
                     patch.object(BluetoothScreen, 'on_enter', lambda self: None), \
                     patch.object(WifiScreen, 'on_enter', lambda self: None):
                    screen = cls(app)
                    for w in screen.widgets:
                        if w.visible:
                            self.assertTrue(panel.contains(w.rect), (name, w, w.rect))
                    screen.draw(surf)
        self.assertEqual(app.hdr_h, 48)

    def test_settings_hides_rotate_and_calibrate_and_reports_the_battery(self):
        from netmon.screens.settings import SettingsScreen, supply_summary
        app = self.app()
        with patch.object(SettingsScreen, 'bt_label', return_value='Auto'):
            screen = SettingsScreen(app)
        self.assertNotIn('rot', screen.btns)
        self.assertNotIn('cal', screen.btns)
        self.assertIn('power', screen.btns)
        self.assertEqual(supply_summary({}), 'not reported')
        self.assertIn('low', supply_summary({'now': True, 'seen': True}))
        self.assertIn('LEDs', supply_summary({'now': False, 'seen': False}))
        DEV.set_current('standard'); T.set_ui_scale(1.0)
        std = App(Config(str(Path(self.tmp.name) / 'std.json')), D.HeadlessDisplay((480, 320)))
        with patch.object(SettingsScreen, 'bt_label', return_value='Auto'):
            screen = SettingsScreen(std)
        self.assertIn('rot', screen.btns)
        self.assertIn('cal', screen.btns)
        self.assertNotIn('power', screen.btns)

    def test_no_hold_to_recalibrate(self):
        from netmon.screens.menu import MenuScreen
        app = self.app()
        app.push(MenuScreen(app))
        app.touch = SimpleNamespace(raw_span=lambda: 640)
        app.handle(('down', 300, 300, 300, 300))
        self.assertIsNone(app._hold)

    def test_power_off_splash_names_the_power_button(self):
        from netmon.splash import render_splash
        surf = pygame.Surface(SIZE)
        seen = []
        real = T.UIFont.render
        def spy(self, txt, *a, **k):
            seen.append(str(txt))
            return real(self, txt, *a, **k)
        with patch.object(T.UIFont, 'render', spy):
            render_splash(surf, 'safe')
            render_splash(surf, 'stopping')
        self.assertIn('Safe to switch off', seen)
        self.assertIn('Double-press the power button to switch off.', seen)


class SupplyTests(PocketBase):
    def test_parse_throttled(self):
        self.assertEqual(supply.parse_throttled('throttled=0x50005'), (True, True))
        self.assertEqual(supply.parse_throttled('throttled=0x50000'), (False, True))
        self.assertEqual(supply.parse_throttled('throttled=0x0'), (False, False))
        self.assertIsNone(supply.parse_throttled('error'))

    def test_hwmon_alarm_with_hold(self):
        with tempfile.TemporaryDirectory() as sysfs:
            hw = Path(sysfs) / 'class/hwmon/hwmon3'
            hw.mkdir(parents=True)
            (hw / 'name').write_text('rpi_volt\n')
            alarm = hw / 'in1_lcrit_alarm'
            alarm.write_text('1\n')
            now = [100.0]
            clock = lambda: now[0]
            self.assertEqual(supply.read(sysfs, clock), {'now': True, 'seen': True, 'source': 'rpi_volt'})
            alarm.write_text('0\n')
            now[0] = 110.0
            self.assertTrue(supply.read(sysfs, clock)['now'])       # held to avoid flicker
            now[0] = 100.0 + supply.HOLD + 1
            state = supply.read(sysfs, clock)
            self.assertFalse(state['now']); self.assertTrue(state['seen'])

    def test_unavailable_supply_reports_nothing(self):
        with tempfile.TemporaryDirectory() as sysfs, \
             patch.object(supply.subprocess, 'run', side_effect=OSError):
            self.assertEqual(supply.read(sysfs), {})

    def test_low_power_marker_in_header(self):
        from netmon.screens.menu import MenuScreen
        from netmon.screens.ping import PingScreen
        app = self.app()
        self.assertEqual(app.supply_warning(), '')
        app.status['supply'] = {'now': True, 'seen': True}
        self.assertEqual(app.supply_warning(), 'Low power')
        surf = pygame.Surface(SIZE)
        MenuScreen(app).draw(surf)
        PingScreen(app).draw(surf)
        amber = sum(1 for x in range(SIZE[0] // 2, SIZE[0]) for y in range(0, app.hdr_h)
                    if surf.get_at((x, y))[:3] == T.WARN)
        self.assertGreater(amber, 100)

    def test_status_includes_supply_only_on_monitored_devices(self):
        app = App(Config(str(Path(self.tmp.name) / 'c.json')), D.HeadlessDisplay(SIZE))
        with patch.object(supply, 'read', return_value={'now': False, 'seen': False}), \
             patch('netmon.app.netutil.link_info', return_value={}), \
             patch('netmon.app.netutil.pick_auto', return_value='eth0'):
            app.refresh_status()
        self.assertIn('supply', app.status)


class InstallerTests(unittest.TestCase):
    def prefix(self):
        text = (ROOT / 'install.sh').read_text().split('echo "==> Installing packages"')[0]
        return text.replace('set -euo pipefail', 'set -euo pipefail\nid() { echo 0; }')

    def run_prefix(self, args, device_file):
        script = self.prefix() + '\nprintf "DEVICE=%s\\n" "$DEVICE"\n'
        env = dict(os.environ, NETMON_DEVICE_FILE=str(device_file),
                   NETMON_APP_FILE=str(device_file.parent / 'app'),
                   NETMON_DRIVER_CONF=str(device_file.parent / 'netmon-ethernet.conf'))
        return subprocess.run(['bash', '-c', script, 'install.sh'] + args, capture_output=True,
                              text=True, env=env)

    def test_device_option(self):
        with tempfile.TemporaryDirectory() as directory:
            device_file = Path(directory) / 'device'
            result = self.run_prefix([], device_file)
            self.assertIn('DEVICE=standard', result.stdout)
            for args in (['--device', 'pocketterm35'], ['--device=pocketterm35']):
                result = self.run_prefix(args + ['--drivers', 'standard'], device_file)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('DEVICE=pocketterm35', result.stdout)
            device_file.write_text('pocketterm35\n')            # kept on a plain re-run
            self.assertIn('DEVICE=pocketterm35', self.run_prefix(['--drivers', 'standard'], device_file).stdout)
            self.assertIn('DEVICE=standard',
                          self.run_prefix(['--device', 'standard', '--drivers', 'standard'], device_file).stdout)
            self.assertNotEqual(self.run_prefix(['--device', 'gameboy'], device_file).returncode, 0)
            bad = self.run_prefix(['--device', 'pocketterm35', '--piscreen'], device_file)
            self.assertNotEqual(bad.returncode, 0)

    def config_block(self, directory):
        text = (ROOT / 'install.sh').read_text()
        block = text[text.index('CFG=/boot/firmware/config.txt'):text.index('if [ "$PISCREEN" -eq 1 ]')]
        cfg = Path(directory) / 'config.txt'
        return block.replace('/boot/firmware/config.txt', str(cfg)), cfg

    def test_config_block_is_managed_idempotently(self):
        with tempfile.TemporaryDirectory() as directory:
            block, cfg = self.config_block(directory)
            cfg.write_text('[pi4]\narm_boost=1\n')
            env = dict(os.environ, SRC=str(ROOT), DEVICE='pocketterm35',
                       DEVICE_FILE=str(Path(directory) / 'netmon/device'))
            script = 'set -euo pipefail\n' + block + '\necho "REBOOT=${NEED_REBOOT:-0}"\n'
            first = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn('REBOOT=1', first.stdout)
            text = cfg.read_text()
            self.assertTrue(text.startswith('[pi4]\narm_boost=1\n'))
            for line in ('[all]', 'dtparam=i2c_arm=on', 'dtoverlay=waveshare-35dpi-4b',
                         'dtoverlay=dwc2,dr_mode=host'):
                self.assertIn(line, text)
            self.assertTrue((Path(directory) / 'overlays/waveshare-35dpi-4b.dtbo').exists())
            self.assertEqual((Path(directory) / 'netmon/device').read_text().strip(), 'pocketterm35')
            self.assertTrue((Path(directory) / 'config.txt.netmon.bak').exists())
            second = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
            self.assertIn('REBOOT=0', second.stdout)
            self.assertEqual(cfg.read_text(), text)                # no duplicate block
            env['DEVICE'] = 'standard'
            third = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
            self.assertIn('REBOOT=1', third.stdout)
            self.assertEqual(cfg.read_text(), '[pi4]\narm_boost=1\n')

    def test_overlay_is_packaged_and_updater_keeps_the_device(self):
        dtbo = ROOT / 'devices/pocketterm35/overlays/waveshare-35dpi-4b.dtbo'
        self.assertTrue(dtbo.exists())
        data = dtbo.read_bytes()
        self.assertEqual(data[:4], b'\xd0\x0d\xfe\xed')   # flattened device tree
        # The GT911 comes up at 0x14 or 0x5d; the overlay must declare both.
        self.assertIn(b'gt911@14\0', data)
        self.assertIn(b'gt911@5d\0', data)
        self.assertTrue((dtbo.parent / 'waveshare-35dpi-4b.dts').exists())
        self.assertIn(' devices ', (ROOT / 'tools/make_package.sh').read_text())
        update = (ROOT / 'update.sh').read_text()
        self.assertIn('--device "$DEVICE"', update)
        self.assertIn('/etc/netmon/device', update)
        self.assertIn('Waveshare PocketTerm35', (ROOT / 'THIRD_PARTY_NOTICES.md').read_text())


if __name__ == '__main__':
    unittest.main()
