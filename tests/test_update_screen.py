"""Device → Update: check output parsing, confirm-to-install, install tail, keep-awake."""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ["NETMON_CONFIG"] = os.path.join(tempfile.mkdtemp(), "netmon-update.json")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pygame  # noqa: E402

pygame.font.init()
from netmon.app import App  # noqa: E402
from netmon.config import Config  # noqa: E402
from netmon.display import HeadlessDisplay  # noqa: E402
from netmon.screens import update as U  # noqa: E402
from netmon.screens.menu import MenuScreen  # noqa: E402


def fake_updater(tmp, check_output, install_output="PiNetMon updated to 9.9.9.\n"):
    path = os.path.join(tmp, "netmon-update")
    with open(path, "w") as f:
        f.write("#!/bin/sh\nif [ \"$1\" = --check ]; then\ncat <<'X'\n" + check_output +
                "X\nelse\nsleep 0.3\nprintf '==> Running the package installer\\n'\n"
                "printf '%s' '" + install_output + "'\nfi\n")
    os.chmod(path, 0o755)
    return path


def run_until(app, screen, cond, limit=5):
    end = time.time() + limit
    while time.time() < end and not cond():
        app.step(0.02)
        if app.dirty:
            app.render()
    return cond()


class UpdateScreenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        U.LOG = os.path.join(self.tmp, "update.log")
        self._which = U.shutil.which
        # no systemd in the test sandbox: the Popen fallback is used
        U.shutil.which = lambda name: None if name == "systemd-run" else self._which(name)
        self.app = App(Config(), HeadlessDisplay((480, 320)))
        self.app.status = {"iface": "eth0", "ip": "10.0.0.2/24", "exists": True, "up": True}
        self.app.push(MenuScreen(self.app))

    def tearDown(self):
        U.shutil.which = self._which

    def open(self, check_output):
        upd = fake_updater(self.tmp, check_output)
        U.find_updater = lambda: upd
        screen = U.UpdateScreen(self.app)
        self.app.push(screen)
        return screen

    def test_device_tab_has_update_tile(self):
        menu = self.app.stack[0]
        menu.select_tab([t.label for t in menu.tabs].index("Device"))
        self.assertEqual([t.label for t in menu.tiles], ["Wake-on-LAN", "Interfaces", "Settings", "Update"])

    def test_update_available_then_install(self):
        s = self.open("==> Looking\n    Installed: 1.2.3   Package: 1.2.4\n"
                      "Check only: an update is available. Run sudo netmon-update to install it.\n")
        self.assertTrue(run_until(self.app, s, lambda: s.state == "available"))
        self.assertEqual(s.latest, "1.2.4")
        self.assertIn("1.2.4", s.status_line()[0])
        self.assertTrue(s.b_install.enabled)
        s.install()                                    # first tap only arms
        self.assertEqual(s.state, "available")
        self.assertEqual(s.b_install.label, "Tap again to install")
        s.install()
        self.assertEqual(s.state, "installing")
        self.assertTrue(s.keep_awake)
        # the screensaver must not start mid-install
        self.app.cfg.set("screensaver_minutes", 5)
        self.app.last_input -= 3600
        self.app.step(0.01)
        self.assertIs(self.app.stack[-1], s)
        self.assertTrue(run_until(self.app, s, lambda: s.state == "done"))
        text = "\n".join(t for t, _ in s.log.src)
        self.assertIn("Running the package installer", text)
        self.assertIn("updated to 9.9.9", text)

    def test_up_to_date_offers_reinstall(self):
        s = self.open("    Installed: 1.2.3   Package: 1.2.3\n"
                      "Check only: the installed PiNetMon already matches this package.\n")
        self.assertTrue(run_until(self.app, s, lambda: s.state == "current"))
        self.assertEqual(s.b_install.label, "Reinstall")

    def test_failed_check(self):
        s = self.open("No PiNetMon package found. Check the network\n")
        self.assertTrue(run_until(self.app, s, lambda: s.state == "failed"))
        self.assertTrue(s.b_check.enabled)

    def test_last_install_shown_on_open(self):
        with open(U.LOG, "w") as f:
            f.write("started\nPiNetMon updated to 1.2.3. Settings in /etc/netmon were kept.\n")
        s = self.open("    Installed: 1.2.3   Package: 1.2.3\nalready matches\n")
        text = "\n".join(t for t, _ in s.log.src)
        self.assertIn("Last install", text)
        self.assertIn("updated to 1.2.3", text)


if __name__ == "__main__":
    unittest.main()
