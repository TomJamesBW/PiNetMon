"""Offline release checks: menu gestures and port blinking."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import subprocess

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import pygame
pygame.font.init()
from netmon import __version__
from netmon import theme as T
from netmon.app import App
from netmon.config import Config
from netmon.display import HeadlessDisplay
from netmon.screens.menu import MenuScreen
from netmon.screens.portinfo import PortInfoScreen
from netmon.screens.blink import BlinkScreen
from netmon.screens.settings import SystemScreen
from netmon.tools import blink as B

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.status = patch.object(App, "_status_loop", lambda self: None)
        self.status.start()
        self.addCleanup(self.status.stop)

    def app(self, size=(480, 320)):
        app = App(Config(os.path.join(self.tmp.name, "config.json")), HeadlessDisplay(size))
        app.status = dict(iface="eth0", exists=True, up=True, ip="192.0.2.2/24")
        return app

    def event(self, app, kind, x, y):
        app.handle((kind, x, y, x, y))

    def test_menu_tabs_and_navigation(self):
        for size in ((480,320),(320,480)):
            app=self.app(size)
            menu=MenuScreen(app);app.push(menu)
            names=[row[0] for page in menu.pages for row in page[3]]
            self.assertEqual(len(names),25)
            self.assertIn('Make USB ready',names)
            self.assertIn('Host SMB',names)
            self.assertIn('AutoTest',names)
            self.assertIn('Cable Test',names)
            self.assertEqual([t.label for t in menu.tabs],['Link','Tests','Cloud','Discover','Device'])
            for tab in range(len(menu.tabs)):
                x,y=menu.tabs[tab].rect.center
                self.event(app,'down',x,y);self.event(app,'up',x,y)
                self.assertEqual(menu.tab,tab)
                self.assertTrue(all(app.hdr_h<t.rect.top<t.rect.bottom<=size[1]-20 for t in menu.tiles))
                self.assertTrue(all(t.rect.left>=0 and t.rect.right<=size[0] for t in menu.tiles))
                app.render()
            menu.select_tab(1)
            tile=menu.tiles[0]
            x,y=tile.rect.center
            self.event(app,'down',x,y);self.event(app,'move',x,y-40);self.event(app,'up',x,y-40)
            self.assertIs(app.stack[-1],menu)
            self.event(app,'down',x,y);self.event(app,'up',x,y)
            from netmon.screens.ping import PingScreen
            self.assertIsInstance(app.stack[-1],PingScreen)
            app.pop()
            self.assertIs(app.stack[-1],menu)
            self.assertEqual(menu.tab,1)

    def test_blink_guards_and_interface_binding(self):
        job = SimpleNamespace(cancel=False, emit=MagicMock())
        with patch.object(B.N, "link_info", return_value={"exists": True, "carrier": False}), \
             patch.object(B.N, "is_wireless", return_value=False), \
             patch.object(B.socket, "socket") as sock:
            B.blink(job, "eth0")
            sock.assert_not_called()
        clock = iter(i * .05 for i in range(1000))
        with patch.object(B.N, "link_info", return_value={"exists": True, "carrier": True}), \
             patch.object(B.N, "is_wireless", return_value=False), \
             patch.object(B.N, "default_gateway", return_value="192.0.2.1") as gateway, \
             patch.object(B.N, "ipv4_cidr", return_value="192.0.2.2/24"), \
             patch.object(B.socket, "socket") as sock, \
             patch.object(B.time, "monotonic", side_effect=lambda: next(clock)), \
             patch.object(B.time, "sleep"):
            B.blink(job, "eth0", seconds=2)
            gateway.assert_called_once_with("eth0")
            s = sock.return_value.__enter__.return_value
            self.assertEqual(s.setsockopt.call_args.args[-1], b"eth0\0")
            self.assertTrue(s.sendto.called)
            self.assertEqual(s.sendto.call_args.args[1], ("192.0.2.1", 9))

    def test_port_info_blink_and_layout(self):
        for size in ((480, 320), (320, 480)):
            app = self.app(size)
            screen = PortInfoScreen(app)
            screen.scan = SimpleNamespace(iface="eth1")
            screen.blink()
            self.assertIsInstance(app.stack[-1], BlinkScreen)
            self.assertEqual(app.stack[-1].ifc, "eth1")
            self.assertFalse(screen.status_r.colliderect(screen.btn_blink.rect))
            self.assertGreater(screen.log.rect.h, 60)
            app.render()
            pygame.image.save(app.display.frame, f"/tmp/pinetmon-blink-{size[0]}.png")

    def test_version_and_optional_ookla(self):
        # One release number for both apps: the repository VERSION file.
        release = (Path(__file__).resolve().parents[2] / "VERSION").read_text().strip()
        self.assertEqual(__version__, release)
        app = self.app()
        with patch("netmon.screens.settings.netutil.have", return_value=True), \
             patch("netmon.screens.settings.netutil.sh", return_value=(1, "")), \
             patch("netmon.screens.settings.netutil.list_ifaces", return_value=[]), \
             patch("netmon.tools.bluetooth.list_adapters", return_value=[]), \
             patch("netmon.tools.speedtest.ookla_available", return_value=False):
            lines = [t for t, _ in SystemScreen(app).collect()]
        self.assertTrue(any("Cloudflare (built in)" in t for t in lines))
        self.assertTrue(any("not installed (optional)" in t for t in lines))
        missing = next(t for t in lines if t.startswith("Missing"))
        self.assertNotIn("speedtest", missing)
        self.assertTrue(any("Version" in t and __version__ in t for t in lines))


if __name__ == "__main__":
    unittest.main()
