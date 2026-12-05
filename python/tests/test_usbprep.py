"""Device → Make USB ready, AutoTest-ProfileCreator.html and AutoTest profile import."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pygame  # noqa: E402

pygame.font.init()
from netmon.app import App  # noqa: E402
from netmon.config import Config  # noqa: E402
from netmon.display import HeadlessDisplay  # noqa: E402
from netmon.screens import autotest as AS  # noqa: E402
from netmon.screens.menu import MenuScreen  # noqa: E402
from netmon.screens.usbprep import UsbPrepScreen  # noqa: E402
from netmon.tools import autotest as A, usbprep as U  # noqa: E402

GB = 1024 ** 3


def lsblk(*disks):
    return {"blockdevices": list(disks)}


def disk(name, size=16 * GB, tran="usb", children=(), model="SanDisk Ultra", mountpoint=None):
    return {"name": name, "path": "/dev/" + name, "tran": tran, "rm": tran == "usb", "type": "disk",
            "size": size, "vendor": "", "model": model, "mountpoint": mountpoint, "children": list(children)}


def part(name, label="", fstype="vfat", mountpoint=None):
    return {"name": name, "path": "/dev/" + name, "type": "part", "label": label, "fstype": fstype,
            "mountpoint": mountpoint}


def profile_doc(**changes):
    profile = dict(A.BASE, id="custom-0a1b2c3d4e", name="Kent floor 2", checks=["link", "address", "dns"])
    profile.update(changes)
    return {"schema": A.PROFILE_SCHEMA, "schema_version": 1, "profile": profile}


class FakeJob:
    def __init__(self):
        self.lines, self.cancel = [], False

    def emit(self, text, colour=None):
        self.lines.append((text, colour))


class UsbDiskTests(unittest.TestCase):
    def test_only_removable_usb_disks_that_are_not_the_system_drive(self):
        data = lsblk(disk("sda", children=[part("sda1", "OLDSTICK", mountpoint="/media/x")]),
                     disk("sdb", children=[part("sdb1", fstype="ext4", mountpoint="/")]),   # USB-booted Pi
                     disk("sdc", tran="sata"), disk("mmcblk0", tran=None),
                     disk("sdd", size=0))                                                   # empty card reader
        found = U.usb_disks(data)
        self.assertEqual([d["path"] for d in found], ["/dev/sda"])
        self.assertEqual(found[0]["parts"][0]["label"], "OLDSTICK")
        self.assertEqual(found[0]["model"], "SanDisk Ultra")

    def test_partition_table_filesystem_and_label(self):
        self.assertEqual(U.partition_path("/dev/sda"), "/dev/sda1")
        self.assertEqual(U.partition_path("/dev/nvme0n1"), "/dev/nvme0n1p1")
        self.assertIn(",,7", U.sfdisk_script(16 * GB, "exfat"))
        self.assertIn(",,c", U.sfdisk_script(16 * GB, "vfat"))
        self.assertIn("label: gpt", U.sfdisk_script(4 * 1024 * GB, "exfat"))
        self.assertEqual(U.mkfs_command("exfat", U.LABEL_EXFAT, "/dev/sda1"),
                         ["mkfs.exfat", "-L", "PiNetMonUSB", "/dev/sda1"])
        self.assertEqual(U.mkfs_command("vfat", U.LABEL_FAT32, "/dev/sda1")[-2:], ["PINETMONUSB", "/dev/sda1"])
        self.assertLessEqual(len(U.LABEL_EXFAT), 11)
        self.assertLessEqual(len(U.LABEL_FAT32), 11)

    def test_populate_writes_readers_creator_and_folders(self):
        with tempfile.TemporaryDirectory() as root:
            U.populate(root)
            for name in ("reportreader.html", "heatmap.html", "capturereader.html",
                         "AutoTest-ProfileCreator.html", "README.txt"):
                self.assertTrue(os.path.isfile(os.path.join(root, name)), name)
            for directory in ("PiNetMon/reports", "PiNetMon/surveys", "PiNetMon/profiles", "netmon-captures"):
                self.assertTrue(os.path.isdir(os.path.join(root, directory)), directory)
            self.assertEqual(Path(root, "AutoTest-ProfileCreator.html").read_bytes(), U.CREATOR.read_bytes())
            self.assertIn(b"\r\n", Path(root, "README.txt").read_bytes())
            U.populate(root)                      # running again on a prepared drive is harmless

    def test_prepare_erases_partitions_formats_and_fills_in_order(self):
        target = U.usb_disks(lsblk(disk("sda", children=[part("sda1", "OLD", mountpoint="/media/old")])))[0]
        after = U.usb_disks(lsblk(disk("sda", children=[part("sda1", "PiNetMonUSB", "exfat")])))
        calls = []

        def fake_run(cmd, timeout=60, input=None):
            calls.append((cmd, input))
            return 0, ""
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(U, "filesystem", return_value=("exfat", "PiNetMonUSB")), \
                patch.object(U, "usb_disks", side_effect=[[target], after]), \
                patch.object(U, "run", side_effect=fake_run), \
                patch.object(U, "_wait_for", return_value=True), \
                patch.object(U, "PREP_MOUNTS", Path(tmp)), \
                patch.object(U, "populate", return_value=[Path(tmp, "sda1", "README.txt")]) as populate:
            job = FakeJob()
            U.prepare(job, target)
        commands = [c[0][0] for c in calls]
        self.assertTrue(job.ok)
        self.assertLess(commands.index("umount"), commands.index("sfdisk"))
        self.assertLess(commands.index("sfdisk"), commands.index("mkfs.exfat"))
        self.assertLess(commands.index("mkfs.exfat"), commands.index("mount"))
        self.assertEqual(calls[commands.index("sfdisk")][1], "label: dos\n,,7\n")
        self.assertIn(["mkfs.exfat", "-L", "PiNetMonUSB", "/dev/sda1"], [c[0] for c in calls])
        populate.assert_called_once()
        self.assertEqual(commands[-1], "umount")

    def test_prepare_refuses_a_swapped_drive_without_touching_it(self):
        chosen = U.usb_disks(lsblk(disk("sda")))[0]
        swapped = U.usb_disks(lsblk(disk("sda", size=32 * GB)))
        with patch.object(U, "filesystem", return_value=("exfat", "PiNetMonUSB")), \
                patch.object(U, "usb_disks", return_value=swapped), patch.object(U, "run") as run:
            with self.assertRaises(OSError):
                U.prepare(FakeJob(), chosen)
            run.assert_not_called()


class ProfileFileTests(unittest.TestCase):
    def test_creator_file_round_trips(self):
        profile = A.parse_profile_file(json.dumps(profile_doc(subnet="10.20.30.77/24", vlan=20)))
        self.assertEqual(profile["id"], "custom-0a1b2c3d4e")
        self.assertEqual(profile["subnet"], "10.20.30.0/24")
        self.assertEqual(profile["vlan"], 20)

    def test_rejects_other_files_and_passwords(self):
        with self.assertRaises(ValueError):
            A.parse_profile_file(json.dumps({"schema": "pinetmon.report", "profile": {}}))
        with self.assertRaises(ValueError):
            A.parse_profile_file(json.dumps(profile_doc(wifi_password="hunter22")))
        with self.assertRaises(ValueError):
            A.parse_profile_file(json.dumps(profile_doc(checks=[])))

    def test_builtin_or_odd_ids_get_a_fresh_custom_id(self):
        for bad in ("quick", "custom-../x", ""):
            profile = A.parse_profile_file(json.dumps(profile_doc(id=bad)))
            self.assertRegex(profile["id"], r"^custom-[a-f0-9]{10}$")

    def test_usb_profiles_skips_appledouble_and_reports_bad_files(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root, "PiNetMon", "profiles")
            folder.mkdir(parents=True)
            (folder / "Kent_custom-0a1b2c3d4e.json").write_text(json.dumps(profile_doc()))
            (folder / "._Kent_custom-0a1b2c3d4e.json").write_bytes(b"\x00\x05\x16\x07")
            (folder / "broken.json").write_text("{")
            found, warnings = A.usb_profiles(root)
            self.assertEqual([name for name, _ in found], ["Kent_custom-0a1b2c3d4e.json"])
            self.assertEqual(len(warnings), 1)
            self.assertTrue(warnings[0].startswith("broken.json"))

    def test_import_adds_then_replaces_by_id_and_selects(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(os.path.join(tmp, "c.json"))
            profile = A.parse_profile_file(json.dumps(profile_doc()))
            self.assertFalse(A.import_profile(cfg, profile))
            self.assertTrue(A.import_profile(cfg, dict(profile, name="Kent floor 2 v2")))
            names = [p["name"] for p in A.profiles(cfg) if p["id"] == profile["id"]]
            self.assertEqual(names, ["Kent floor 2 v2"])
            self.assertEqual(cfg.get("autotest_profile"), profile["id"])


class CreatorPageTests(unittest.TestCase):
    def test_embedded_schema_matches_the_unit(self):
        page = U.CREATOR.read_text()
        data = json.loads(re.search(r'id="pinetmon-profile-schema" type="application/json">(.*?)</script>',
                                    page, re.S).group(1))
        self.assertEqual(data["schema"], A.PROFILE_SCHEMA)
        self.assertEqual(data["checks"], list(A.CHECKS))
        self.assertEqual(data["labels"], A.LABELS)
        self.assertEqual(data["base"], A.BASE)
        self.assertEqual(data["vlan_sources"], A.VLAN_SOURCES)
        self.assertEqual(data["templates"], [{k: v for k, v in p.items() if k != "id"} for p in A.PROFILES])
        for template in data["templates"]:
            A.validate_profile(dict(template, wifi_ssid="Office"))
        self.assertIn("connect-src 'none'", page)
        self.assertNotIn("http://", page.replace("http://www.w3.org", ""))


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        status = patch.object(App, "_status_loop", lambda self: None)
        status.start()
        self.addCleanup(status.stop)
        self.app = App(Config(os.path.join(self.tmp.name, "c.json")), HeadlessDisplay((480, 320)))
        self.app.status = dict(iface="eth0", exists=True, up=True, ip="192.0.2.2/24")
        self.app.push(MenuScreen(self.app))

    def test_device_tab_has_make_usb_ready(self):
        menu = self.app.stack[-1]
        menu.select_tab([t.label for t in menu.tabs].index("Device"))
        self.assertIn("Make USB ready", [t.label for t in menu.tiles])
        self.app.render()

    def test_first_tap_only_arms_then_second_tap_starts(self):
        disks = U.usb_disks(lsblk(disk("sda")))
        with patch.object(U, "usb_disks", return_value=disks), \
                patch.object(U, "filesystem", return_value=("exfat", "PiNetMonUSB")), \
                patch("netmon.screens.usbprep.N.ThreadJob") as job:
            screen = UsbPrepScreen(self.app)
            self.app.push(screen)
            self.app.render()
            self.assertEqual(screen.chosen, "/dev/sda")
            screen.go()
            job.assert_not_called()
            self.assertIn("erase", screen.b_go.label)
            screen.go()
            job.assert_called_once()
            self.assertEqual(job.call_args[0][1]["path"], "/dev/sda")

    def test_profile_import_screen_lists_and_imports(self):
        profile = A.parse_profile_file(json.dumps(profile_doc()))
        messages = []

        def scan(job):
            job.found, job.warnings = [("PiNetMonUSB", "Kent.json", profile)], []
        with patch.object(AS, "scan_usb_profiles", side_effect=scan):
            screen = AS.ProfileImportScreen(self.app, messages.append)
            self.app.push(screen)
            screen.on_enter()
            for _ in range(100):
                if screen.update():
                    break
                pygame.time.wait(10)
            self.assertEqual(screen.choices[0]["label"], "Kent floor 2")
            screen.select(screen.choices[0])
        self.assertEqual(self.app.cfg.get("autotest_profile"), profile["id"])
        self.assertIn("Imported", messages[0])


if __name__ == "__main__":
    unittest.main()
