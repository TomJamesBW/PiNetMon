"""Framebuffer output: fast pixel conversion, changed-row spans, vsync fallback,
steady frame pacing for animated screens, and even spacing of the ping chart's bars."""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
import mmap
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
import pygame
pygame.font.init()

from netmon import display as D
from netmon import theme as T


def fake_fb(bpp=16, size=(64, 48), stride_pad=0):
    fb = D.FBDisplay.__new__(D.FBDisplay)
    fb.fbw, fb.fbh = size
    fb.bpp, fb.Bpp = bpp, bpp // 8
    fb.roff, fb.goff, fb.boff = (11, 5, 0) if bpp == 16 else (16, 8, 0)
    fb.rlen, fb.glen, fb.blen = (5, 6, 5) if bpp == 16 else (8, 8, 8)
    fb.toff = fb.tlen = 0
    fb.stride = fb.fbw * fb.Bpp + stride_pad
    fb.base, fb.rotation, fb.size = 0, 0, size
    fb.last, fb._target, fb.vsync, fb.fd, fb.dev = None, None, False, -1, "/dev/fb0"
    fb.mm = mmap.mmap(-1, fb.stride * fb.fbh)
    return fb


def scene(size=(64, 48)):
    s = pygame.Surface(size)
    for y in range(size[1]):
        for x in range(size[0]):
            s.set_at((x, y), ((x * 37) % 256, (y * 53) % 256, (x * y) % 256))
    return s


class DisplayTests(unittest.TestCase):
    def test_fast_conversion_matches_numpy_path(self):
        for bpp in (16, 32):
            with self.subTest(bpp=bpp):
                fb = fake_fb(bpp)
                s = scene()
                fast, ref = fb._convert(s), fb._convert_numpy(s)
                self.assertIsNot(fb._target, False, 'SDL conversion should be used')
                self.assertTrue((fast == ref).all())

    def test_show_writes_rows_with_padded_stride(self):
        fb = fake_fb(16, stride_pad=8)
        s = scene()
        fb.show(s)
        expected = fb._convert_numpy(s)
        for y in (0, 17, 47):
            row = fb.mm[y * fb.stride:y * fb.stride + fb.fbw * 2]
            self.assertEqual(row, expected[y].tobytes())

    def test_changed_rows_become_merged_spans(self):
        fb = fake_fb(16)
        s = scene()
        fb.show(s)
        s.fill((255, 0, 0), (0, 2, 5, 1))      # row 2
        s.fill((0, 255, 0), (0, 6, 5, 1))      # row 6: within SPAN_GAP, merged
        s.fill((0, 0, 255), (0, 40, 5, 2))     # rows 40-41: separate span
        self.assertEqual(fb._spans(fb._convert(s)), [(2, 7), (40, 42)])
        fb.show(s)
        self.assertEqual(fb._spans(fb._convert(s)), [])

    def test_vsync_waits_before_writing_and_turns_off_when_unsupported(self):
        fb = fake_fb(16)
        fb.vsync = True
        calls = []
        with patch.object(D.fcntl, 'ioctl', side_effect=lambda *a: calls.append(a[1])):
            fb.show(scene())
        self.assertEqual(calls, [D.FBIO_WAITFORVSYNC])
        self.assertAlmostEqual(fb.vsync_period, 1 / 60)
        fb.last = None
        with patch.object(D.fcntl, 'ioctl', side_effect=OSError(25, 'ENOTTY')):
            fb.show(scene())                     # SPI/fbtft: still draws, no vsync
        self.assertFalse(fb.vsync)
        self.assertIsNone(fb.vsync_period)
        self.assertIn('no vsync', fb.describe())

    def test_slow_vsync_is_abandoned(self):
        fb = fake_fb(16)
        fb.vsync = True
        with patch.object(D.fcntl, 'ioctl', side_effect=lambda *a: time.sleep(0.12)):
            fb.show(scene())
        self.assertFalse(fb.vsync)


class PacingTests(unittest.TestCase):
    def test_screensaver_runs_at_a_steady_rate(self):
        from unittest.mock import patch as p
        from netmon.app import App
        from netmon.config import Config
        from netmon.screens.menu import MenuScreen
        from netmon.screens.screensaver import ScreensaverScreen

        class Disp(D.HeadlessDisplay):
            vsync_period = None

            def __init__(self, size):
                super().__init__(size)
                self.times = []

            def show(self, surf):
                time.sleep(0.008)               # conversion + copy on the Pi
                self.times.append(time.monotonic())

        with tempfile.TemporaryDirectory() as d:
            with p.object(App, '_status_loop', lambda self: None):
                disp = Disp((480, 320))
                app = App(Config(d + '/c.json'), disp)
            app.push(MenuScreen(app))
            app.push(ScreensaverScreen(app))
            end = time.monotonic() + 1.0
            real_step = app.step

            def step(*a):
                real_step(*a)
                if time.monotonic() > end:
                    app.running = False
            app.step = step
            app.run()
        gaps = np.diff(disp.times[5:])
        self.assertGreater(len(gaps), 20)
        self.assertAlmostEqual(float(np.median(gaps)), 1 / 30, delta=0.006)


class PingChartSpacing(unittest.TestCase):
    def test_bars_sit_on_a_whole_pixel_pitch(self):
        from unittest.mock import patch as p
        from netmon.app import App
        from netmon.config import Config
        from netmon.screens.ping import PingScreen
        from types import SimpleNamespace
        for size in ((480, 320), (640, 480)):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as d:
                T.set_ui_scale(min(size) / 360 if size == (640, 480) else 1.0)
                with p.object(App, '_status_loop', lambda self: None):
                    app = App(Config(d + '/c.json'), D.HeadlessDisplay(size))
                screen = PingScreen(app)
                app.push(screen)
                screen.history = [5.0] * 37            # fewer than fill the chart: fractional step in the old code
                screen.rtts = [5.0]
                screen.max_seq = screen.recv = 37
                screen.running = lambda: False
                rects = []
                real = pygame.draw.rect

                def rec(surf, colour, rect, *a, **k):
                    if tuple(colour[:3]) == tuple(T.CAT[:3]):
                        rects.append(pygame.Rect(rect))
                    return real(surf, colour, rect, *a, **k)
                with p.object(pygame.draw, 'rect', rec):
                    screen.draw_chart(app.surf)
                xs = sorted(r.x for r in rects)
                self.assertGreater(len(xs), 20)
                self.assertEqual(len(set(np.diff(xs))), 1, 'bar pitch must be uniform')
                widths = {r.w for r in rects}
                self.assertEqual(len(widths), 1)
        T.set_ui_scale(1.0)


if __name__ == '__main__':
    unittest.main()
