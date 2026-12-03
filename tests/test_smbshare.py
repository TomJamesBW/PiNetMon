"""Device → Host SMB (runtime-only smbd) and the AutoTest 'Pass (with Unknown)' result."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pygame  # noqa: E402

pygame.font.init()
from netmon.app import App  # noqa: E402
from netmon.config import Config  # noqa: E402
from netmon.display import HeadlessDisplay  # noqa: E402
from netmon.screens.menu import MenuScreen  # noqa: E402
from netmon.screens.smbshare import SmbShareScreen  # noqa: E402
from netmon.tools import autotest as A, capture as C, smbshare as S, usbprep as U  # noqa: E402

DRIVE = {"path": "/dev/sda1", "label": "PiNetMonUSB", "fstype": "exfat", "size": 32 << 30, "mountpoint": None}


class FakeJob:
    def __init__(self):
        self.lines, self.cancel = [], False

    def emit(self, text, colour=None):
        self.lines.append(text)


class ValidationTests(unittest.TestCase):
    def test_usernames_and_passwords(self):
        self.assertEqual(S.validate_user(" tj.james "), "tj.james")
        for bad in ("", "-x", "root", "Pinetmon-SMB", "a b", "x" * 33, "tj;rm"):
            with self.assertRaises(ValueError, msg=bad):
                S.validate_user(bad)
        S.validate_password("correct-horse")
        for bad in (None, "short", "x" * 65, "line\nbreak"):
            with self.assertRaises(ValueError):
                S.validate_password(bad)

    def test_only_prepared_fat_drives_are_offered(self):
        parts = [DRIVE, dict(DRIVE, path="/dev/sdb1", label="PINETMONUSB", fstype="vfat"),
                 dict(DRIVE, path="/dev/sdc1", label="BACKUP"), dict(DRIVE, path="/dev/sdd1", fstype="ext4")]
        self.assertEqual([p["path"] for p in S.prepared_drives(parts)], ["/dev/sda1", "/dev/sdb1"])

    def test_config_is_runtime_only_and_respects_minimum_protocol(self):
        conf = S.smb_conf("SMB2_02", "/media/netmon-share/Share", "/run/netmon/smb", "FIELD-KIT-01")
        self.assertIn("server min protocol = SMB2_02", conf)
        self.assertIn("server max protocol = SMB3", conf)
        self.assertNotIn("smb encrypt", conf)
        self.assertIn("passdb backend = tdbsam:/run/netmon/smb/private/passdb.tdb", conf)
        self.assertIn("map to guest = never", conf)
        self.assertIn("path = /media/netmon-share/Share", conf)
        self.assertIn("force user = pinetmon-smb", conf)
        self.assertIn("disable netbios = yes", conf)
        conf3 = S.smb_conf("SMB3_00", "/x")
        self.assertIn("server min protocol = SMB3_00", conf3)
        self.assertIn("server smb encrypt = desired", conf3)
        with self.assertRaises(ValueError):
            S.smb_conf("NT1", "/x")
        self.assertEqual(S.netbios_name("Field Kit 01"), "FIELD-KIT-01")
        self.assertEqual(S.netbios_name(""), "PINETMON")


class StartStopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.calls = []
        mount = self.tmp / "mount"
        mount.mkdir()
        self.patches = [patch.object(S, "RUN_DIR", self.tmp / "run"), patch.object(S, "MOUNT", mount),
                        patch.object(S, "smbd", return_value="/usr/sbin/smbd"),
                        patch.object(S.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=999, pw_gid=999)),
                        patch.object(S.C, "usb_partitions", return_value=[DRIVE]),
                        patch.object(S, "run", side_effect=self.fake_run),
                        patch.object(S.os, "chown"),
                        patch.object(S.shutil, "which", side_effect=lambda n: "/usr/bin/" + n),
                        patch.object(S, "_unit_active", side_effect=lambda: (self.tmp / "run" / "state.json").exists())]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, cmd, timeout=30, input=None):
        self.calls.append((cmd, input))
        return 0, ""

    def commands(self):
        return [c[0][0] for c in self.calls]

    def test_start_mounts_writes_config_sets_password_and_starts_unit(self):
        job = FakeJob()
        with patch.object(S, "port_in_use", side_effect=[False, True, True]):
            S.start(job, DRIVE, "tj", "correct-horse", "SMB3_00", "Field Kit 01")
        self.assertTrue(job.ok)
        mount = next(c for c, _ in self.calls if c[0] == "mount")
        self.assertIn("uid=999,gid=999", mount[mount.index("-o") + 1])
        self.assertEqual(mount[-2:], ["/dev/sda1", str(S.MOUNT)])
        smbpasswd = next((c, i) for c, i in self.calls if c[0] == "smbpasswd")
        self.assertEqual(smbpasswd[1], "correct-horse\ncorrect-horse\n")       # stdin only
        self.assertIn("pinetmon-smb", smbpasswd[0])
        unit = next(c for c, _ in self.calls if c[0] == "systemd-run")
        self.assertIn("--unit=pinetmon-smb", unit)
        self.assertIn("--foreground", unit)
        self.assertLess(self.commands().index("mount"), self.commands().index("smbpasswd"))
        self.assertLess(self.commands().index("smbpasswd"), self.commands().index("systemd-run"))
        conf = (S.RUN_DIR / "smb.conf").read_text()
        self.assertIn("server min protocol = SMB3_00", conf)
        self.assertEqual((S.RUN_DIR / "users.map").read_text(), "pinetmon-smb = tj\n")
        self.assertTrue((S.MOUNT / "Share").is_dir())
        for path in S.RUN_DIR.rglob("*"):
            if path.is_file():
                self.assertNotIn("correct-horse", path.read_text())
        state = S.status()
        self.assertEqual((state["user"], state["protocol"], state["label"]), ("tj", "SMB3_00", "PiNetMonUSB"))

    def test_stop_removes_runtime_files_and_unmounts(self):
        with patch.object(S, "port_in_use", side_effect=[False, True, True]):
            S.start(FakeJob(), DRIVE, "tj", "correct-horse", "SMB2_02")
        self.calls.clear()
        job = FakeJob()
        with patch.object(S.os.path, "ismount", return_value=True):
            S.stop(job)
        self.assertFalse(S.RUN_DIR.exists())
        self.assertEqual(S.status(), {})
        self.assertIn(["systemctl", "stop", "pinetmon-smb"], [c for c, _ in self.calls])
        self.assertIn(["umount", str(S.MOUNT)], [c for c, _ in self.calls])
        self.assertIn("safe to remove", job.lines[-1])

    def test_refusals_leave_everything_untouched(self):
        with patch.object(S, "port_in_use", return_value=True):
            with self.assertRaises(OSError):
                S.start(FakeJob(), DRIVE, "tj", "correct-horse", "SMB2_02")
        with patch.object(S, "port_in_use", return_value=False), \
                patch.object(S.C, "usb_partitions", return_value=[dict(DRIVE, label="BACKUP")]):
            with self.assertRaises(OSError):
                S.start(FakeJob(), DRIVE, "tj", "correct-horse", "SMB2_02")
        with self.assertRaises(ValueError):
            S.start(FakeJob(), DRIVE, "root", "correct-horse", "SMB2_02")
        self.assertEqual(self.commands(), [])

    def test_failed_start_tears_down(self):
        with patch.object(S, "port_in_use", return_value=False), patch.object(S.time, "sleep"), \
                patch.object(S.time, "monotonic", side_effect=[0, 0, 100, 100, 100]):
            with self.assertRaises(OSError):
                S.start(FakeJob(), DRIVE, "tj", "correct-horse", "SMB2_02")
        self.assertFalse(S.RUN_DIR.exists())
        self.assertIn("systemd-run", self.commands())

    def test_other_tools_cannot_eject_or_erase_a_shared_drive(self):
        with patch.object(S, "active", return_value=True):
            ok, message = C.eject_drive(str(S.MOUNT))
            self.assertFalse(ok)
            self.assertIn("Host SMB", message)
            disk = {"path": "/dev/sda", "size": 1, "model": "USB",
                    "parts": [dict(path="/dev/sda1", label="PiNetMonUSB", fstype="exfat", mountpoint=str(S.MOUNT))]}
            with patch.object(U, "usb_disks", return_value=[disk]), \
                    patch.object(U, "filesystem", return_value=("exfat", "PiNetMonUSB")):
                with self.assertRaises(OSError):
                    U.prepare(FakeJob(), disk)
        self.assertNotIn("umount", self.commands())


class OverallResultTests(unittest.TestCase):
    def test_unknown_no_longer_hides_a_pass(self):
        self.assertEqual(A.overall(["pass", "unknown", "skipped"]), "pass")
        self.assertEqual(A.overall(["pass", "unknown", "warning"]), "warning")
        self.assertEqual(A.overall(["pass", "fail", "unknown"]), "fail")
        self.assertEqual(A.overall(["unknown", "skipped"]), "unknown")

    def test_labels_for_new_and_older_reports(self):
        checks = lambda *s: [dict(status=x) for x in s]
        self.assertEqual(A.status_label(dict(status="pass", checks=checks("pass", "unknown"))), "Pass (with Unknown)")
        self.assertEqual(A.status_label(dict(status="unknown", checks=checks("pass", "unknown"))), "Pass (with Unknown)")
        self.assertEqual(A.status_label(dict(status="pass", checks=checks("pass"))), "Pass")
        self.assertEqual(A.status_label(dict(status="warning", checks=checks("pass", "warning"))), "Warning")
        self.assertEqual(A.status_label(dict(status="cancelled", checks=checks("pass", "unknown"))), "Cancelled")

    def test_reader_applies_the_same_rule(self):
        page = Path(A.__file__).resolve().parents[1].joinpath("assets", "reportreader.html").read_text()
        self.assertIn("Pass (with Unknown)", page)
        self.assertIn("overallStatus(r) === status", page)


class ScreenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        status = patch.object(App, "_status_loop", lambda self: None)
        status.start()
        self.addCleanup(status.stop)
        self.app = App(Config(os.path.join(tmp.name, "c.json")), HeadlessDisplay((480, 320)))
        self.app.status = dict(iface="eth0", exists=True, up=True, ip="192.0.2.2/24")
        self.app.push(MenuScreen(self.app))

    def test_device_tab_has_host_smb(self):
        menu = self.app.stack[-1]
        menu.select_tab([t.label for t in menu.tabs].index("Device"))
        self.assertIn("Host SMB", [t.label for t in menu.tiles])

    def test_needs_username_and_password_before_starting(self):
        with patch.object(S, "prepared_drives", return_value=[DRIVE]), patch.object(S, "status", return_value={}), \
                patch("netmon.screens.smbshare.N.ThreadJob") as job:
            screen = SmbShareScreen(self.app)
            self.app.push(screen)
            self.app.render()
            self.assertEqual(screen.b_go.label, "Turn on sharing")
            screen.toggle()
            job.assert_not_called()
            self.assertIn("Username", screen.message[0])
            self.app.cfg.set("smb_user", "tj")
            self.app.smb_password = "correct-horse"
            self.app.cfg.set("smb_min_protocol", "SMB3_00")
            screen.toggle()
            args = job.call_args[0]
            self.assertEqual(args[0], S.start)
            self.assertEqual(args[1:5], (DRIVE, "tj", "correct-horse", "SMB3_00"))
        self.assertNotIn("correct-horse", json.dumps(self.app.cfg.data))

    def test_running_share_shows_addresses_and_turn_off(self):
        state = dict(drive="/dev/sda1", label="PiNetMonUSB", user="tj", protocol="SMB2_02", started_at="2026-12-03 12:00")
        with patch.object(S, "prepared_drives", return_value=[DRIVE]), patch.object(S, "status", return_value=state), \
                patch.object(S, "addresses", return_value=[("eth0", "192.0.2.2")]):
            screen = SmbShareScreen(self.app)
            self.app.push(screen)
            self.app.render()
            self.assertEqual(screen.b_go.label, "Turn off sharing")
            self.assertFalse(screen.b_user.enabled)
            self.assertTrue(any("\\\\192.0.2.2\\Share" in t for t, _ in screen.log.src))
            self.assertTrue(any("smb://192.0.2.2/Share" in t for t, _ in screen.log.src))


if __name__ == "__main__":
    unittest.main()
