"""Wi-Fi heat map survey: grid helpers, averaging, storage, the unit's screens and heatmap.html."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
import pygame
pygame.font.init()

from netmon import display as D
from netmon.app import App
from netmon.config import Config
from netmon.tools import heatmap as HM


def bss(bssid, ssid, signal, channel=36, band='5 GHz'):
    return dict(bssid=bssid, ssid=ssid, signal=signal, channel=channel, band=band, freq=5180,
                security='WPA2', std='Wi-Fi 6', width=80)


class Job:
    cancel = False


class GridTests(unittest.TestCase):
    def test_parse_grid(self):
        self.assertIsNone(HM.parse_grid(''))
        self.assertEqual(HM.parse_grid('4x6'), (4, 6))
        self.assertEqual(HM.parse_grid(' 3 × 5 '), (3, 5))
        self.assertEqual(HM.parse_grid('2*2'), (2, 2))
        for bad in ('4', 'axb', '0x5', '13x2', '1x1', '4x17'):
            with self.assertRaises(ValueError, msg=bad):
                HM.parse_grid(bad)

    def test_walk_order_and_next_cell(self):
        self.assertEqual(HM.walk_cells(2, 3, 'rows'), [[0, 0], [0, 1], [0, 2], [1, 0], [1, 1], [1, 2]])
        self.assertEqual(HM.walk_cells(2, 3, 'snake'), [[0, 0], [0, 1], [0, 2], [1, 2], [1, 1], [1, 0]])
        self.assertEqual(HM.cell_label([1, 2]), 'B3')
        s = HM.new_survey('t', '', 'wlan0', 3, (2, 2), 'snake')
        self.assertEqual(HM.next_cell(s), [0, 0])
        HM.add_point(s, dict(at='x', scans=1, connected=None, readings=[]), [0, 0])
        self.assertEqual(HM.next_cell(s, [0, 0]), [0, 1])
        self.assertEqual(HM.next_cell(s, [0, 1]), [1, 1])      # snake: row B runs right to left
        for cell in ([0, 1], [1, 1], [1, 0]):
            HM.add_point(s, dict(at='x', scans=1, connected=None, readings=[]), cell)
        self.assertIsNone(HM.next_cell(s))
        self.assertIsNone(HM.next_cell(HM.new_survey('t', '', 'wlan0')))


class MeasureTests(unittest.TestCase):
    def test_aggregate_averages_per_bssid(self):
        scans = [[bss('a', 'Office', -50), bss('b', '', -80)],
                 [bss('a', 'Office', -54), bss('b', 'Hidden2', -82)],
                 [bss('a', 'Office', -52), dict(bss('c', 'X', None))]]
        out = HM.aggregate(scans)
        self.assertEqual([r['bssid'] for r in out], ['a', 'b'])
        a, b = out
        self.assertEqual((a['signal'], a['signal_min'], a['signal_max'], a['seen']), (-52.0, -54, -50, 3))
        self.assertEqual((b['signal'], b['seen'], b['ssid']), (-81.0, 2, 'Hidden2'))

    def test_measure_scans_samples_times_and_records_link(self):
        calls = []

        def scan():
            calls.append(1)
            return [bss('a', 'Office', -60 - len(calls))], None
        job = Job()
        point = HM.measure(job, 'wlan0', 3, scan,
                           lambda: dict(connected=True, bssid='a', ssid='Office', signal=-61,
                                        freq=5180, tx_rate='200 MBit/s'), pause=0)
        self.assertEqual(len(calls), 3)
        self.assertEqual(job.progress, (3, 3))
        self.assertEqual(point['scans'], 3)
        self.assertEqual(point['readings'][0]['signal'], -62.0)
        self.assertEqual(point['connected']['ssid'], 'Office')

    def test_measure_tolerates_one_failed_scan_but_not_all(self):
        results = iter([([], 'busy'), ([bss('a', 'O', -50)], None)])
        point = HM.measure(Job(), 'wlan0', 2, lambda: next(results), lambda: {}, pause=0)
        self.assertEqual(point['scans'], 1)
        with self.assertRaises(OSError):
            HM.measure(Job(), 'wlan0', 2, lambda: ([], 'Device busy'), lambda: {}, pause=0)
        job = Job(); job.cancel = True
        with self.assertRaises(InterruptedError):
            HM.measure(job, 'wlan0', 2, lambda: ([], None), lambda: {}, pause=0)

    def test_points_replace_cells_and_undo(self):
        s = HM.new_survey('t', '', 'wlan0', 3, (2, 2))
        p = dict(at='x', scans=1, connected=None, readings=[bss('a', 'Office', -60)])
        HM.add_point(s, p, [0, 0])
        HM.add_point(s, dict(p, readings=[bss('a', 'Office', -50), bss('b', 'Guest', -70)]), [0, 0])
        self.assertEqual(len(s['points']), 1)
        self.assertEqual(s['points'][0]['n'], 2)
        self.assertEqual(HM.ssids(s), ['Office', 'Guest'])
        self.assertEqual(HM.best_signal(s['points'][0]), -50)
        self.assertEqual(HM.best_signal(s['points'][0], 'Guest'), -70)
        self.assertIsNone(HM.best_signal(s['points'][0], 'Nope'))
        HM.remove_last(s)
        self.assertEqual(s['points'], [])
        with self.assertRaises(ValueError):
            HM.new_survey('t', '', 'wlan0', samples=4)


class AdapterRecordTests(unittest.TestCase):
    ADAPTER = dict(iface='wlan0', mac='dc:a6:32:00:11:22', label='Onboard Wi-Fi', bus='onboard',
                   driver='brcmfmac', product='', std='Wi-Fi 5', bands='2.4/5 GHz', country='GB',
                   channels={'5 GHz': {'enabled': [36, 40, 132], 'disabled': [144, 149, 153, 157, 161, 165]}})

    def test_survey_records_the_scanning_adapter(self):
        s = HM.new_survey('t', '', 'wlan0', 3, adapter=self.ADAPTER)
        self.assertEqual(s['adapter']['mac'], 'dc:a6:32:00:11:22')
        self.assertEqual(s['adapter']['iface'], 'wlan0')
        self.assertEqual(HM.new_survey('t', '', 'wlan1')['adapter'], {'iface': 'wlan1'})
        HM.validate_survey(json.loads(json.dumps(s)))

    def test_scan_gap_note(self):
        note = HM.scan_gap_note(self.ADAPTER)
        self.assertIn('144, 149–165', note)
        self.assertIn('country GB', note)
        self.assertEqual(HM.scan_gap_note({'iface': 'wlan0'}), '')
        self.assertEqual(HM.scan_gap_note(None), '')
        fw = dict(self.ADAPTER, unscannable={'5 GHz': [149, 153, 157, 161, 165]}, unscannable_reason='firmware')
        self.assertIn('149–165 (radio firmware skips them)', HM.scan_gap_note(fw))
        usb = dict(self.ADAPTER, unscannable={'5 GHz': []})
        self.assertEqual(HM.scan_gap_note(usb), '')


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def survey(self, name='Floor 1 <b>'):
        s = HM.new_survey(name, 'Kit', 'wlan0', 3)
        HM.add_point(s, dict(at='2026-11-30T10:00:00Z', scans=3, connected=None,
                             readings=[bss('a', '</script><b>x', -55)]))
        return s

    def test_save_writes_json_and_viewer_and_replaces_on_resave(self):
        s = self.survey()
        path, viewer = HM.save_survey(self.root, s)
        self.assertTrue(path.name.endswith(s['id'] + '.json'))
        self.assertEqual(viewer.resolve(), (self.root / 'heatmap.html').resolve())
        html = viewer.read_text()
        self.assertNotIn('__PINETMON_SURVEYS__', html)
        self.assertNotIn('</script><b>x', html)              # "<" is escaped in the embed
        embedded = json.loads(html.split('id="embedded-surveys" type="application/json">')[1]
                              .split('</script>')[0])
        self.assertEqual(embedded['surveys'][0]['id'], s['id'])
        HM.add_point(s, dict(at='y', scans=3, connected=None, readings=[]))
        path2, _ = HM.save_survey(self.root, s)
        self.assertEqual(path2, path)                        # same file, updated
        self.assertEqual(len(json.loads(path.read_text())['points']), 2)
        other = self.survey('Floor 2')
        HM.save_survey(self.root, other)
        surveys, warnings = HM.load_surveys(self.root)
        self.assertEqual({x['id'] for x in surveys}, {s['id'], other['id']})
        self.assertTrue(HM.has_surveys(self.root))

    def test_bad_files_are_reported_not_embedded(self):
        directory = self.root / HM.SURVEY_DIR
        directory.mkdir(parents=True)
        (directory / 'broken.json').write_text('{"schema":"nope"}')
        HM.save_survey(self.root, self.survey())
        surveys, warnings = HM.load_surveys(self.root)
        self.assertEqual(len(surveys), 1)
        self.assertTrue(any('broken.json' in w for w in warnings))
        with self.assertRaises(ValueError):
            HM.validate_survey(dict(self.survey(), id='../x'))

    def test_local_destination_and_autosave(self):
        s = self.survey()
        with patch.object(HM.R, 'LOCAL_ROOT', self.root / 'lib'):
            path, viewer = HM.save_to_destination(s, dict(kind='local'))
        self.assertTrue(Path(path).exists() and Path(viewer).exists())
        with self.assertRaises(ValueError):
            HM.save_to_destination(s, dict(kind='cloud'))
        auto = self.root / 'auto.json'
        HM.autosave(s, auto)
        self.assertEqual(HM.load_autosave(auto)['id'], s['id'])
        HM.clear_autosave(auto)
        self.assertIsNone(HM.load_autosave(auto))

    def test_usb_watcher_refreshes_viewer_on_drives_with_surveys(self):
        from contextlib import contextmanager
        from netmon import reports as R
        HM.save_survey(self.root, self.survey())
        (self.root / 'heatmap.html').unlink()

        @contextmanager
        def volume(part):
            yield self.root
        part = dict(path='/dev/sda1', label='USB', size=1, fstype='vfat', mountpoint=None)
        with patch('netmon.tools.capture.usb_partitions', return_value=[part]), \
             patch.object(R, 'usb_volume', volume):
            R.USBReaderWatcher().poll()
        self.assertTrue((self.root / 'heatmap.html').exists())
        self.assertTrue((self.root / 'reportreader.html').exists())


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [patch.object(App, '_status_loop', lambda self: None),
                        patch.object(HM, 'AUTOSAVE', Path(self.tmp.name) / 'auto.json'),
                        patch('netmon.screens.heatmap.W.wireless_ifaces', return_value=['wlan0'])]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def app(self, size=(480, 320)):
        app = App(Config(str(Path(self.tmp.name) / 'c.json')), D.HeadlessDisplay(size))
        app.status = {'iface': 'eth0', 'exists': True, 'up': True, 'ip': '10.0.0.2/24'}
        return app

    def wait(self, screen):
        for _ in range(200):
            screen.update()
            if not (screen.job and screen.job.running) and not (screen.save_job and screen.save_job.running):
                return
            time.sleep(0.01)
        self.fail('job did not finish')

    def fake_measure(self, signals):
        it = iter(signals)

        def measure(job, iface, samples):
            job.progress = (samples, samples)
            return dict(at='2026-11-30T10:00:00Z', scans=samples,
                        connected=dict(ssid='Office', bssid='a', signal=-50),
                        readings=[bss('a', 'Office', next(it)), bss('b', 'Guest', -80)])
        return measure

    def test_wifi_screen_opens_setup_and_setup_validates_grid(self):
        from netmon.screens.wifi import WifiScreen
        from netmon.screens.heatmap import HeatmapSetupScreen, SurveyScreen
        app = self.app()
        with patch.object(WifiScreen, 'on_enter', lambda self: None):
            wifi = WifiScreen(app); app.push(wifi)
            wifi.btns['Heat map'].on_tap()
        setup = app.stack[-1]
        self.assertIsInstance(setup, HeatmapSetupScreen)
        setup.edit_grid(); app.stack[-1].value = '30x30'; app.stack[-1].ok()
        self.assertIn('Use up to', setup.message)
        setup.edit_grid(); app.stack[-1].value = '2x3'; app.stack[-1].ok()
        self.assertEqual(app.cfg.get('survey_grid'), '2x3')
        setup.cycle_samples()
        self.assertEqual(app.cfg.get('survey_samples'), 5)
        setup.start()
        survey_screen = app.stack[-1]
        self.assertIsInstance(survey_screen, SurveyScreen)
        self.assertEqual(survey_screen.survey['grid'], dict(rows=2, cols=3))
        self.assertEqual(len(survey_screen.cells), 6)
        surf = pygame.Surface((480, 320)); setup.draw(surf); survey_screen.draw(surf)

    def test_grid_survey_records_advances_undoes_and_saves(self):
        from netmon.screens.heatmap import SurveyScreen
        app = self.app()
        survey = HM.new_survey('Lab', '', 'wlan0', 2, (2, 2), 'snake')
        screen = SurveyScreen(app, survey, 'wlan0'); app.push(screen)
        self.assertEqual(screen.target, [0, 0])
        with patch.object(HM, 'measure', self.fake_measure([-55, -70, -60])):
            screen.record(); self.wait(screen)
            self.assertEqual(survey['points'][0]['cell'], [0, 0])
            self.assertEqual(screen.target, [0, 1])
            self.assertEqual(screen.shown, 'Office')            # follows the connected network
            self.assertTrue(HM.load_autosave())
            screen.pick([1, 1])
            screen.record(); self.wait(screen)
            self.assertEqual(survey['points'][-1]['cell'], [1, 1])
            self.assertEqual(screen.target, [1, 0])
            screen.pick([0, 0])                                  # re-record replaces A1
            self.assertIn('replaces', screen.message[0])
            screen.record(); self.wait(screen)
        self.assertEqual(len(survey['points']), 2)
        self.assertEqual(HM.best_signal(screen.point_at([0, 0]), 'Office'), -60)
        screen.undo()
        self.assertEqual(len(survey['points']), 1)
        self.assertEqual(screen.target, [0, 0])
        saved = {}
        with patch.object(HM, 'save_to_destination',
                          lambda s, d: saved.update(s=s, d=d) or ('a.json', 'heatmap.html')):
            screen.save(); self.wait(screen)
        self.assertEqual(saved['d'], {'kind': 'local'})
        self.assertIn('Saved on the unit', screen.message[0])
        self.assertIsNone(HM.load_autosave())
        surf = pygame.Surface((480, 320)); screen.draw(surf)

    def test_numbered_survey_with_keys_and_detail(self):
        from netmon import device as DEV, theme as T
        from netmon.screens.heatmap import SurveyScreen, SurveyPointScreen
        DEV.set_current('pocketterm35'); T.set_ui_scale(4 / 3)
        try:
            app = self.app((640, 480))
            survey = HM.new_survey('Lab', '', 'wlan0', 1)
            screen = SurveyScreen(app, survey, 'wlan0'); app.push(screen)
            self.assertEqual(screen.cells, [])
            with patch.object(HM, 'measure', self.fake_measure([-50, -60])):
                app.handle(('key', 'down', ''))                  # shows focus: Record
                self.assertIs(app.focus.current().widget, screen.btn['rec'])
                app.handle(('key', 'pause', '')); self.wait(screen)
                app.handle(('key', 'pause', '')); self.wait(screen)
            self.assertEqual([p['n'] for p in survey['points']], [1, 2])
            self.assertEqual(screen.list.items[0]['n'], 2)       # newest first
            screen.open_point(survey['points'][0])
            self.assertIsInstance(app.stack[-1], SurveyPointScreen)
            surf = pygame.Surface((640, 480)); app.stack[-1].draw(surf); screen.draw(surf)
        finally:
            DEV.set_current('standard'); T.set_ui_scale(1.0)

    def test_failed_scan_and_cancel_are_reported(self):
        from netmon.screens.heatmap import SurveyScreen
        app = self.app()
        screen = SurveyScreen(app, HM.new_survey('Lab', '', 'wlan0', 1), 'wlan0'); app.push(screen)

        def fail(job, iface, samples):
            raise OSError('Wi-Fi scan failed: Device busy')
        with patch.object(HM, 'measure', fail):
            screen.record(); self.wait(screen)
        self.assertIn('Device busy', screen.message[0])
        self.assertEqual(screen.survey['points'], [])

        def slow(job, iface, samples):
            while not job.cancel:
                time.sleep(0.01)
            raise InterruptedError('cancelled')
        with patch.object(HM, 'measure', slow):
            screen.record(); screen.record(); self.wait(screen)
        self.assertIn('cancelled', screen.message[0].lower())


@unittest.skipUnless(shutil.which('google-chrome') or shutil.which('chromium'), 'no Chrome for viewer test')
class ViewerTests(unittest.TestCase):
    def test_viewer_places_points_moves_them_and_exports(self):
        try:
            import asyncio
            from playwright.async_api import async_playwright
        except ImportError:
            self.skipTest('playwright not installed')
        import make_heatmap_example as EX
        with tempfile.TemporaryDirectory() as directory:
            EX.main(directory)
            chrome = shutil.which('google-chrome') or shutil.which('chromium')

            async def run():
                async with async_playwright() as p:
                    browser = await p.chromium.launch(executable_path=chrome)
                    page = await browser.new_page(viewport={'width': 1300, 'height': 1200})
                    errors = []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    await page.goto(Path(directory, 'heatmap.html').as_uri())
                    await page.set_input_files('#plan', str(Path(directory, 'example-floor-plan.png')))
                    await page.wait_for_timeout(300)
                    out = {'hint': await page.text_content('#placement-hint'),
                           'title': await page.text_content('#title'),
                           'rows': await page.locator('#raw tr.point').count()}
                    out['first'] = await page.evaluate('placements().placed[0].cell')
                    # Drag point 1 (A1) onto A2: the two swap.
                    box = await page.locator('#map').bounding_box()
                    g = await page.evaluate('(() => { const G = geometry(document.getElementById("map"));'
                                            ' const c = document.getElementById("map");'
                                            ' return [G.pad, G.cw, G.ch, c.width]; })()')
                    k = box['width'] / g[3]
                    x0, y0 = box['x'] + (g[0] + g[1] * .5) * k, box['y'] + (g[0] + g[2] * .5) * k
                    await page.mouse.move(x0, y0); await page.mouse.down()
                    await page.mouse.move(x0 + g[1] * k, y0, steps=5); await page.mouse.up()
                    out['moves'] = await page.evaluate('layout.moves')
                    await page.select_option('#band', '2.4 GHz')
                    out['band_values'] = await page.evaluate(
                        'current.points.map(valueAt).filter(Boolean).every(r => r.band === "2.4 GHz")')
                    async with page.expect_download() as dl:
                        await page.click('#export-csv')
                    csv = Path(await (await dl.value).path()).read_text()
                    async with page.expect_download() as dl:
                        await page.click('#export-png')
                    png = Path(await (await dl.value).path()).read_bytes()[:8]
                    async with page.expect_download() as dl:
                        await page.click('#export-pdf')
                    download = await dl.value
                    out['pdf_name'] = download.suggested_filename
                    pdf = Path(await download.path()).read_bytes()
                    out['message'] = await page.text_content('#messages')
                    await browser.close()
                    return out, errors, csv, png, pdf
            out, errors, csv, png, pdf = asyncio.run(run())
        self.assertEqual(errors, [])
        self.assertEqual(out['title'], 'Example office, first floor')
        self.assertIn('24 point(s) placed on 24 cells', out['hint'])
        self.assertEqual(out['rows'], 24)
        self.assertEqual(out['first'], [0, 0])
        self.assertEqual(out['moves'], {'1': [0, 1], '2': [0, 0]})
        self.assertTrue(out['band_values'])
        self.assertTrue(csv.startswith('point,cell,time_utc,ssid,bssid'))
        self.assertIn('OfficeNet', csv)
        self.assertEqual(png, b'\x89PNG\r\n\x1a\n')
        self.assertEqual(out['message'], '')
        self.assertEqual(out['pdf_name'], 'Example-office-first-floor-report.pdf')
        self.assertTrue(pdf.startswith(b'%PDF-1.4') and pdf.rstrip().endswith(b'%%EOF'))
        self.assertIn(b'/Subtype /Image', pdf)
        if shutil.which('pdftotext'):
            import subprocess
            with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
                f.write(pdf); f.flush()
                text = subprocess.run(['pdftotext', '-layout', f.name, '-'], capture_output=True,
                                      text=True, check=True).stdout
            for expected in ('Example office, first floor', 'Raw data', 'Point details',
                             'Point 24', '20:00:00:00:00:31', 'on 2.4 GHz', 'Page 1 of'):
                self.assertIn(expected, text)


if __name__ == '__main__':
    unittest.main()
