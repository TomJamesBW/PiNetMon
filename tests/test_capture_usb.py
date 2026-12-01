"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    """Capture straight to a USB drive, results, files list, eject.
Pass a block device (e.g. a loop device of an ext4 image) as argv[1] for the live part."""
    import os, subprocess, sys, time
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["NETMON_CONFIG"] = "/tmp/netmon-capusb.json"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    if os.path.exists("/tmp/netmon-capusb.json"):
        os.remove("/tmp/netmon-capusb.json")
    import pygame
    pygame.font.init()
    from netmon.tools import capture as C

    LSBLK = {"blockdevices": [
        {"name": "mmcblk0", "path": "/dev/mmcblk0", "tran": None, "rm": False, "type": "disk", "size": 31914983424,
         "fstype": None, "label": None, "mountpoint": None, "children": [
            {"name": "mmcblk0p1", "path": "/dev/mmcblk0p1", "type": "part", "size": 536870912, "fstype": "vfat",
             "label": "bootfs", "mountpoint": "/boot/firmware"},
            {"name": "mmcblk0p2", "path": "/dev/mmcblk0p2", "type": "part", "size": 31370000000, "fstype": "ext4",
             "label": "rootfs", "mountpoint": "/"}]},
        {"name": "sda", "path": "/dev/sda", "tran": "usb", "rm": True, "type": "disk", "size": 32017047552,
         "fstype": None, "label": None, "mountpoint": None, "children": [
            {"name": "sda1", "path": "/dev/sda1", "type": "part", "size": 32015998976, "fstype": "exfat",
             "label": "USB-STICK", "mountpoint": None}]},
        {"name": "sdb", "path": "/dev/sdb", "tran": "usb", "rm": True, "type": "disk", "size": 8000000000,
         "fstype": "vfat", "label": "SUPERFLOPPY", "mountpoint": "/media/pi/SUPERFLOPPY"}]}
    parts = C.usb_partitions(LSBLK)
    assert [p["path"] for p in parts] == ["/dev/sda1", "/dev/sdb"]          # SD card never offered
    c = C.Capture("lo", dest_dir="/tmp/fattest", fstype="vfat", max_mb=10000)
    assert c.max_bytes == 4000 * 1024 * 1024                                 # FAT32 file limit enforced
    print("units: PASS")

    if len(sys.argv) < 2:
        sys.exit(0)
    dev = sys.argv[1]
    from netmon.config import Config
    from netmon.display import HeadlessDisplay
    from netmon.app import App
    from netmon.screens.capture import CaptureScreen, CaptureResultsScreen, CaptureFilesScreen

    drive = {"path": dev, "label": "USB-STICK", "fstype": "ext4", "size": 64 << 20, "mountpoint": None}
    C.usb_partitions = lambda *a: [dict(drive)]
    from netmon.screens.menu import MenuScreen
    app = App(Config(), HeadlessDisplay((480, 320)))
    app.push(MenuScreen(app))
    cs = CaptureScreen(app); app.push(cs)
    assert "USB-STICK" in cs.b_drive.label and cs.b_go.enabled
    cs.ifc = "lo"; cs.refresh()

    def tap(w):
        x, y = w.rect.center
        app.handle(("down", x, y, x, y)); app.handle(("up", x, y, x, y)); app.step(0.01)

    def until(cond, secs):
        end = time.time() + secs
        while time.time() < end and not cond():
            app.step(0.02)

    tap(cs.b_go); until(lambda: False, 1.0)
    assert cs.mount and os.path.ismount(C.MOUNT_POINT), "drive should be mounted when recording starts"
    subprocess.run(["ping", "-c", "5", "-i", "0.2", "127.0.0.1"], capture_output=True)
    subprocess.run(["dig", "+time=1", "+tries=1", "@127.0.0.1", "example.com"], capture_output=True)
    until(lambda: False, 1.0)
    app.render(); pygame.image.save(app.display.frame, "/tmp/capusb_recording.png")
    tap(cs.b_go)
    until(lambda: isinstance(app.stack[-1], CaptureResultsScreen), 10)
    res = app.stack[-1]
    assert isinstance(res, CaptureResultsScreen), "results should open automatically after stopping"
    until(lambda: res.shown, 20)
    shown = [t for t, _ in res.log.src]
    print("results:\n  " + "\n  ".join(shown[:14]))
    assert any("── Protocols ──" in t for t in shown) and any(t.startswith("ICMP") for t in shown)
    assert any("127.0.0.1" in t for t in shown) and any("echo request: 5" in t for t in shown)
    assert not any("200%" in t for t in shown)
    app.render(); pygame.image.save(app.display.frame, "/tmp/capusb_results.png")
    path = cs.cap.path
    assert path.startswith(C.MOUNT_POINT + "/netmon-captures/"), path
    app.pop()
    tap(cs.b_files)
    fl = app.stack[-1]; assert isinstance(fl, CaptureFilesScreen) and len(fl.list.items) == 1
    app.render(); pygame.image.save(app.display.frame, "/tmp/capusb_files.png")
    app.pop()
    tap(cs.b_eject)
    assert cs.mount is None and not os.path.ismount(C.MOUNT_POINT), "eject should unmount"
    assert any("safe to remove" in t for t, _ in cs.log.src)
    os.system(f"mount {dev} /tmp/nmt/mnt")
    got = os.listdir("/tmp/nmt/mnt/netmon-captures")
    os.system("umount /tmp/nmt/mnt")
    print("on stick after eject:", got)
    assert got == [os.path.basename(path)]
    # leaving the screen while we have it mounted must unmount it
    tap(cs.b_files); app.pop()
    assert os.path.ismount(C.MOUNT_POINT)
    app.pop()
    assert not os.path.ismount(C.MOUNT_POINT), "leaving the screen should eject a drive we mounted"
    print("capture usb: ALL PASS")


if __name__ == "__main__":
    main()
