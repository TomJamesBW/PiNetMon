"""Ping's expanded view retains live work, controls and accurate final loss totals."""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pygame
pygame.font.init()
from netmon.app import App
from netmon.config import Config
from netmon.display import HeadlessDisplay
from netmon.screens.ping import PingScreen
from netmon.screens import ping as P


class PingChartTests(unittest.TestCase):
    def screen(self, size):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        with patch.object(App, '_status_loop', lambda self: None):
            app = App(Config(directory.name + '/config.json'), HeadlessDisplay(size))
        screen = PingScreen(app)
        app.push(screen)
        return app, screen

    def test_cycle_preserves_running_job_and_raw_page_and_stop(self):
        for size in ((480, 320), (320, 480)):
            with self.subTest(size=size):
                app, screen = self.screen(size)
                job = SimpleNamespace(running=True, stop=Mock(), lines=[])
                screen.begin(job, '$ ping 1.1.1.1')
                for seq in range(1, 30):
                    job.lines.append((f'64 bytes from 1.1.1.1: icmp_seq={seq} time=4.2 ms', None))
                screen.update()
                original_go = screen.btn_go.rect.copy()
                screen.b_view.on_tap()
                self.assertTrue(screen.raw_view)
                screen.result_raw.turn(1)
                raw_page = screen.result_raw.top
                screen.b_view.on_tap()
                self.assertTrue(screen.chart_view)
                self.assertFalse(screen.raw_view)
                self.assertFalse(screen.result_graph.visible)
                self.assertFalse(screen.result_raw.visible)
                self.assertTrue(screen.btn_go.visible)
                self.assertFalse(screen.btn_target.visible)
                self.assertFalse(screen.btn_go.rect.colliderect(screen.b_view.rect))
                job.lines.append(('no answer yet for icmp_seq=30', None))
                self.assertTrue(screen.update())
                self.assertEqual(screen.max_seq, 30)
                self.assertIsNone(screen.history[-1])
                app.render()
                self.assertIs(screen.job, job)
                screen.btn_go.on_tap()
                job.stop.assert_called_once()
                screen.b_view.on_tap()
                self.assertFalse(screen.chart_view)
                self.assertTrue(screen.result_graph.visible)
                self.assertTrue(screen.btn_target.visible)
                self.assertEqual(screen.btn_go.rect, original_go)
                screen.b_view.on_tap()
                self.assertEqual(screen.result_raw.top, raw_page)

    def test_empty_success_and_total_loss_chart_labels_fit(self):
        for size in ((480, 320), (320, 480)):
            for lines, expected in [([], ('—', 'Ready')),
                                   (['64 bytes from 1.1.1.1: icmp_seq=1 time=8.0 ms'], ('0.0%', '8.00 ms')),
                                   (['5 packets transmitted, 0 received, 100% packet loss'], ('100.0%', 'Stopped'))]:
                with self.subTest(size=size, lines=lines):
                    app, screen = self.screen(size)
                    for line in lines:
                        screen.on_line(line)
                    screen.toggle_result_view()
                    screen.toggle_result_view()
                    drawn = []
                    original = P.text
                    def capture(*args, **kwargs):
                        rect = original(*args, **kwargs)
                        drawn.append((str(args[1]), rect))
                        return rect
                    with patch.object(P, 'text', side_effect=capture):
                        app.render()
                    labels = ' '.join(value for value, _ in drawn)
                    for value in expected:
                        self.assertIn(value, labels)
                    for _, rect in drawn:
                        self.assertTrue(pygame.Rect((0, app.hdr_h), (app.W, app.H-app.hdr_h)).contains(rect))
                    for i, (_, rect) in enumerate(drawn):
                        self.assertFalse(any(rect.colliderect(other) for _, other in drawn[i+1:]))
                    if lines and '100%' in lines[-1]:
                        self.assertEqual(screen.history, [None]*5)
                        self.assertEqual(screen.recv, 0)


if __name__ == '__main__':
    unittest.main()
