"""Device → Make USB ready: erase a USB drive and lay it out for PiNetMon.

The drive gets one partition, formatted exFAT (FAT32 if exFAT tools are missing) and
labelled PiNetMonUSB, then:

    reportreader.html              AutoTest report reader
    heatmap.html                   Wi-Fi survey heat map viewer
    capturereader.html             packet capture reader
    AutoTest-ProfileCreator.html   build AutoTest profiles in a browser
    README.txt                     what goes where
    PiNetMon/reports/              AutoTest reports (JSON)
    PiNetMon/surveys/              Wi-Fi surveys (JSON)
    PiNetMon/profiles/             AutoTest profiles to import on the unit
    netmon-captures/               packet captures
    Share/                         shared over the network by Device → Host SMB

exFAT and FAT32 labels hold at most 11 characters, so "PiNetMon-USB" is written as
"PiNetMonUSB" (exFAT keeps the case; FAT32 stores "PINETMONUSB").
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .. import __version__, netutil as N
from .. import reports as R
from ..storage import USB_IO_LOCK, EJECTED_PATHS
from . import autotest as A, capreader as CR, heatmap as HM

LABEL_EXFAT = "PiNetMonUSB"
LABEL_FAT32 = "PINETMONUSB"
CREATOR = Path(__file__).resolve().parents[1] / "assets" / "AutoTest-ProfileCreator.html"
CREATOR_NAME = "AutoTest-ProfileCreator.html"
SHARE_DIR = Path("Share")
DIRECTORIES = (R.REPORT_DIR, HM.SURVEY_DIR, A.PROFILE_DIR, Path(CR.CAPTURE_SUBDIR), SHARE_DIR)
PREP_MOUNTS = Path("/run/netmon/usb-prep")
SYSTEM_MOUNTS = ("/", "/boot", "/boot/firmware", "[SWAP]")
MBR_LIMIT = 2 * 1024 ** 4           # MBR partitions stop at 2 TiB; larger drives get GPT
MS_BASIC_DATA = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"
README = """PiNetMon USB drive  (prepared by PiNetMon {version} on {date})

Open these in any web browser. Nothing is uploaded; no internet needed.
  reportreader.html              AutoTest reports
  heatmap.html                   Wi-Fi survey heat maps
  capturereader.html             packet captures
  AutoTest-ProfileCreator.html   make AutoTest profiles

Folders
  PiNetMon/reports/    AutoTest reports (JSON), written by the unit
  PiNetMon/surveys/    Wi-Fi surveys (JSON), written by the unit
  PiNetMon/profiles/   AutoTest profiles. Save from the Profile Creator here, then on the
                       unit: AutoTest -> Test profile -> Import from USB.
  netmon-captures/     packet captures (.pcap), written by the unit
  Share/               your own files. On the unit, Device -> Host SMB shares this
                       folder over the network (Windows \\\\<unit IP>\\Share,
                       macOS smb://<unit IP>/Share) until it is turned off or the
                       unit restarts.

The unit refreshes the readers each time this drive is plugged in.
"""


def run(cmd, timeout=60, input=None):
    """(rc, output). Separate from netutil.sh so sfdisk can be fed a script."""
    try:
        p = subprocess.run(cmd, input=input, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", timeout=timeout)
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]}: timed out"


def _mounts(node):
    found = [node.get("mountpoint")] + list(node.get("mountpoints") or [])
    for child in node.get("children") or []:
        found += _mounts(child)
    return [m for m in found if m]


def usb_disks(lsblk_json=None):
    """Whole USB disks that are safe to erase: [{path, size, model, parts, mounted}]."""
    if lsblk_json is None:
        rc, out = N.sh(["lsblk", "-J", "-b", "-o",
                        "NAME,PATH,TRAN,RM,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT,VENDOR,MODEL"], 5)
        try:
            lsblk_json = json.loads(out)
        except ValueError:
            return []
    disks = []
    for disk in lsblk_json.get("blockdevices", []):
        name = disk.get("name", "")
        if disk.get("type") != "disk" or name.startswith(("mmcblk", "zram", "loop", "nvme")):
            continue
        if not (disk.get("tran") == "usb" or disk.get("rm") in (True, "1", 1)):
            continue
        mounts = _mounts(disk)
        if any(m in SYSTEM_MOUNTS for m in mounts):
            continue                      # the drive this Pi is running from
        size = int(disk.get("size") or 0)
        if size <= 0:
            continue                      # card reader with no card
        parts = [dict(path=c.get("path") or "/dev/" + c["name"], label=c.get("label") or "",
                      fstype=c.get("fstype") or "", mountpoint=c.get("mountpoint"))
                 for c in disk.get("children") or []]
        model = " ".join(x.strip() for x in (disk.get("vendor") or "", disk.get("model") or "") if x and x.strip())
        disks.append(dict(path=disk.get("path") or "/dev/" + name, size=size, model=model or "USB drive",
                          parts=parts, mounted=[m for m in mounts]))
    return disks


def partition_path(disk_path):
    return disk_path + ("p1" if disk_path[-1:].isdigit() else "1")


def filesystem():
    """("exfat", label) when mkfs.exfat exists, else ("vfat", label), else None."""
    if N.have("mkfs.exfat"):
        return "exfat", LABEL_EXFAT
    if N.have("mkfs.vfat"):
        return "vfat", LABEL_FAT32
    return None


def sfdisk_script(size, fstype):
    if size > MBR_LIMIT:
        return f"label: gpt\n,,{MS_BASIC_DATA}\n"
    return "label: dos\n,,{}\n".format("7" if fstype == "exfat" else "c")


def mkfs_command(fstype, label, part):
    if fstype == "exfat":
        return ["mkfs.exfat", "-L", label, part]
    return ["mkfs.vfat", "-F", "32", "-n", label, part]


def populate(root, now=None):
    """Write the readers, the profile creator, README.txt and the folder layout."""
    root = Path(root)
    for directory in DIRECTORIES:
        R._inside(root, directory).mkdir(parents=True, exist_ok=True)
    written = [R.refresh_reader(root), HM.refresh_viewer(root), CR.refresh_reader(root)]
    target = R._inside(root, Path(CREATOR_NAME))
    R._atomic(target, CREATOR.read_bytes())
    written.append(target)
    readme = README.format(version=__version__, date=time.strftime("%Y-%m-%d", time.localtime(now)))
    target = R._inside(root, Path("README.txt"))
    R._atomic(target, readme.replace("\n", "\r\n").encode("utf-8"))   # CRLF: opens cleanly in Notepad
    written.append(target)
    return written


def _step(job, label, cmd, timeout=60, input=None):
    job.emit("• " + label)
    rc, out = run(cmd, timeout, input)
    if rc:
        tail = out.strip().splitlines()[-1] if out.strip() else f"exit {rc}"
        raise OSError(f"{label} failed: {tail}")
    return out


def _wait_for(path, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if os.path.exists(path):
            return True
        run(["udevadm", "settle", "--timeout=2"], 5)
        time.sleep(.3)
    return os.path.exists(path)


def prepare(job, disk):
    """ThreadJob worker. Erases disk["path"]; job.ok is True when the drive is ready."""
    from .. import theme as T
    job.ok = False
    fs = filesystem()
    if not fs:
        raise OSError("No exFAT or FAT32 tools: sudo apt install exfatprogs dosfstools")
    fstype, label = fs
    with USB_IO_LOCK:
        current = next((d for d in usb_disks() if d["path"] == disk["path"]), None)
        if not current or current["size"] != disk["size"] or current["model"] != disk["model"]:
            raise OSError("That drive changed or was removed. Choose it again.")
        from . import smbshare
        if smbshare.active() and any(p["mountpoint"] == str(smbshare.MOUNT) for p in current["parts"]):
            raise OSError("This drive is shared by Host SMB. Turn sharing off first.")
        for part in current["parts"]:
            if part["mountpoint"]:
                _step(job, "Unmount " + part["mountpoint"], ["umount", part["mountpoint"]], 30)
        if job.cancel:
            raise OSError("Cancelled before erasing; the drive is unchanged.")
        for part in current["parts"]:
            run(["wipefs", "-a", part["path"]], 30)
        _step(job, "Erase old partitions", ["wipefs", "-a", disk["path"]], 30)
        _step(job, "Create partition table", ["sfdisk", "--wipe", "always", "--wipe-partitions", "always",
                                              disk["path"]], 60, sfdisk_script(disk["size"], fstype))
        run(["blockdev", "--rereadpt", disk["path"]], 15)
        part = partition_path(disk["path"])
        if not _wait_for(part):
            raise OSError("The new partition did not appear. Unplug the drive and try again.")
        _step(job, f"Format {'exFAT' if fstype == 'exfat' else 'FAT32'} · label {label}",
              mkfs_command(fstype, label, part), 600)
        run(["udevadm", "settle", "--timeout=5"], 10)
        mount = PREP_MOUNTS / Path(part).name
        mount.mkdir(parents=True, exist_ok=True)
        if os.path.ismount(mount):
            run(["umount", str(mount)], 20)
        auto = next((p["mountpoint"] for d in usb_disks() if d["path"] == disk["path"]
                     for p in d["parts"] if p["path"] == part and p["mountpoint"]), None)
        if auto:
            root, ours = Path(auto), False
        else:
            _step(job, "Mount", ["mount", "-o", "nodev,nosuid,noexec", part, str(mount)], 30)
            root, ours = mount, True
        try:
            job.emit("• Copy readers, Profile Creator and folders")
            for path in populate(root):
                job.emit("    " + str(Path(path).relative_to(root)), T.DIM)
            for directory in DIRECTORIES:
                job.emit("    " + str(directory) + "/", T.DIM)
        finally:
            run(["sync"], 120)
            if ours or auto:
                rc, out = run(["umount", str(root)], 30)
                if rc:
                    job.emit("Could not unmount: wait, then use Eject before removing.", T.WARN)
        EJECTED_PATHS.add(part)
    job.ok = True
    job.emit(f"✓ {label} is ready. Safe to remove.", T.GOOD)
