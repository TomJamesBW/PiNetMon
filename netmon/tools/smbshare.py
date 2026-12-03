"""Device → Host SMB: share the Share folder of a prepared PiNetMon USB drive over SMB.

PiNetMon runs its own smbd as a transient systemd unit (pinetmon-smb). Its configuration,
password database and state live under /run/netmon/smb, which is a tmpfs: the share ends
at reboot or shutdown, or when it is turned off on the Device page. The always-on Samba
services are disabled by install.sh so they cannot hold port 445.

The login name the user picks is mapped (username map) to the locked system account
pinetmon-smb, which owns the mounted drive's files. Only drives prepared by Make USB ready
(label PiNetMonUSB) are offered, and only their Share folder is published. The password is
kept in memory on the unit and in Samba's runtime database; never in configuration.
"""
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

from .. import netutil as N
from ..storage import USB_IO_LOCK, EJECTED_PATHS
from . import capture as C

UNIT = "pinetmon-smb"
RUN_DIR = Path("/run/netmon/smb")
MOUNT = Path("/media/netmon-share")
SHARE_DIR = "Share"
SHARE_NAME = "Share"
SERVICE_USER = "pinetmon-smb"
PREPARED_LABELS = ("pinetmonusb",)
PROTOCOLS = {"SMB2_02": "SMB 2.0 or newer", "SMB3_00": "SMB 3.0 or newer"}
USER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
RESERVED_USERS = {"root", "nobody", "guest", "admin", "administrator", SERVICE_USER}
SMBD_PATHS = ("/usr/sbin/smbd", "/usr/local/sbin/smbd")


# ---------------------------------------------------------------- checks
def smbd():
    return next((p for p in SMBD_PATHS if os.path.exists(p)), None) or shutil.which("smbd")


def prepared(part):
    return (part.get("label") or "").lower() in PREPARED_LABELS and part.get("fstype") in ("exfat", "vfat")


def prepared_drives(parts=None):
    return [p for p in (C.usb_partitions() if parts is None else parts) if prepared(p)]


def validate_user(name):
    name = (name or "").strip()
    if not USER_RE.fullmatch(name):
        raise ValueError("Username: 1–32 letters, digits, dot, dash or underscore")
    if name.lower() in RESERVED_USERS:
        raise ValueError(f"'{name}' is reserved; choose another username")
    return name


def validate_password(password):
    if not isinstance(password, str) or not 8 <= len(password) <= 64:
        raise ValueError("Password: 8–64 characters")
    if any(c in password for c in "\r\n\0"):
        raise ValueError("Password cannot contain line breaks")
    return password


def netbios_name(device_name):
    name = re.sub(r"[^A-Za-z0-9-]", "", (device_name or "").replace(" ", "-"))[:15].strip("-")
    return (name or "PiNetMon").upper()


def smb_conf(min_protocol, path, run_dir=RUN_DIR, name="PINETMON"):
    if min_protocol not in PROTOCOLS:
        raise ValueError("Choose SMB 2.0 or SMB 3.0 minimum")
    r = Path(run_dir)
    lines = [
        "# Written by PiNetMon Host SMB. Runtime only: removed at reboot or when sharing stops.",
        "[global]",
        "server role = standalone server",
        "workgroup = WORKGROUP",
        f"netbios name = {name}",
        "server string = PiNetMon",
        "disable netbios = yes",
        "smb ports = 445",
        f"server min protocol = {min_protocol}",
        "server max protocol = SMB3",
        "security = user",
        "map to guest = never",
        "restrict anonymous = 2",
        f"passdb backend = tdbsam:{r / 'private' / 'passdb.tdb'}",
        f"private dir = {r / 'private'}",
        f"lock directory = {r / 'lock'}",
        f"state directory = {r / 'state'}",
        f"cache directory = {r / 'cache'}",
        f"pid directory = {r}",
        f"ncalrpc dir = {r / 'ncalrpc'}",
        f"username map = {r / 'users.map'}",
        f"log file = {r / 'smbd.log'}",
        "max log size = 256",
        "logging = file",
        "load printers = no",
        "printing = bsd",
        "printcap name = /dev/null",
        "disable spoolss = yes",
        "multicast dns register = no",
        "unix extensions = no",
        "wide links = no",
    ]
    if min_protocol == "SMB3_00":
        lines.append("server smb encrypt = desired")
    lines += [
        "",
        f"[{SHARE_NAME}]",
        f"path = {path}",
        "comment = PiNetMon USB Share folder",
        "read only = no",
        "browseable = yes",
        f"valid users = {SERVICE_USER}",
        f"force user = {SERVICE_USER}",
        "follow symlinks = no",
        "create mask = 0664",
        "directory mask = 0775",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- state
def _state_path():
    return RUN_DIR / "state.json"


def run(cmd, timeout=30, input=None):
    try:
        p = subprocess.run(cmd, input=input, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", timeout=timeout)
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]}: timed out"


def _unit_active():
    if shutil.which("systemctl"):
        rc, out = run(["systemctl", "is-active", UNIT], 5)
        return out.strip() in ("active", "activating")
    return False


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def status():
    """The running share's details ({} when off): drive, label, user, protocol, started_at."""
    try:
        state = json.loads(_state_path().read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(state, dict):
        return {}
    alive = _pid_alive(state["pid"]) if state.get("pid") else _unit_active()
    return state if alive else {}


def active():
    return bool(status())


def port_in_use(port=445, host="127.0.0.1"):
    with socket.socket() as s:
        s.settimeout(.5)
        return s.connect_ex((host, port)) == 0


def addresses():
    """[(iface, ip)] that clients can use to reach the share."""
    found = []
    for adapter in N.list_ifaces():
        cidr = N.ipv4_cidr(adapter["name"])
        if cidr:
            found.append((adapter["name"], cidr.split("/")[0]))
    return found


# ---------------------------------------------------------------- start / stop
def _step(job, label, cmd, timeout=30, input=None):
    job.emit("• " + label)
    rc, out = run(cmd, timeout, input)
    if rc:
        tail = out.strip().splitlines()[-1] if out.strip() else f"exit {rc}"
        raise OSError(f"{label} failed: {tail}")
    return out


def _prepare_run_dir():
    if RUN_DIR.exists():
        shutil.rmtree(RUN_DIR)
    for sub in ("", "private", "lock", "state", "cache", "ncalrpc"):
        (RUN_DIR / sub).mkdir(parents=True, exist_ok=True)
        os.chmod(RUN_DIR / sub, 0o700)


def _write(path, text, mode=0o600):
    with open(path, "w") as f:
        os.fchmod(f.fileno(), mode)
        f.write(text)


def start(job, part, user, password, protocol, device_name=""):
    """ThreadJob worker: mount the drive, write config, set the password and start smbd."""
    from .. import theme as T
    job.ok = False
    user, password = validate_user(user), validate_password(password)
    if protocol not in PROTOCOLS:
        raise ValueError("Choose SMB 2.0 or SMB 3.0 minimum")
    daemon = smbd()
    if not daemon:
        raise OSError("Samba is not installed: run the installer again (sudo netmon-update --force)")
    try:
        account = pwd.getpwnam(SERVICE_USER)
    except KeyError:
        raise OSError(f"Account {SERVICE_USER} is missing: run the installer again") from None
    if active():
        raise OSError("Host SMB is already on")
    if port_in_use():
        raise OSError("Another SMB server is using port 445 (sudo systemctl disable --now smbd)")
    with USB_IO_LOCK:
        current = next((p for p in C.usb_partitions() if p["path"] == part["path"]), None)
        if not current or not prepared(current):
            raise OSError("Choose a drive prepared with Make USB ready (label PiNetMonUSB)")
        if current.get("mountpoint"):
            _step(job, "Unmount " + current["mountpoint"], ["umount", current["mountpoint"]])
        MOUNT.mkdir(parents=True, exist_ok=True)
        if os.path.ismount(MOUNT):
            run(["umount", str(MOUNT)], 20)
        opts = f"uid={account.pw_uid},gid={account.pw_gid},fmask=0113,dmask=0002,nodev,nosuid,noexec"
        _step(job, f"Mount {C.drive_label(current)}", ["mount", "-t", current["fstype"], "-o", opts,
                                                        current["path"], str(MOUNT)])
        EJECTED_PATHS.discard(current["path"])
    try:
        share = MOUNT / SHARE_DIR
        if share.is_symlink():
            raise OSError("Share is a link on this drive; refusing to publish it")
        share.mkdir(exist_ok=True)
        try:                     # exFAT/FAT ownership comes from the mount options; ext* needs this
            os.chown(share, account.pw_uid, account.pw_gid)
        except OSError:
            pass
        _prepare_run_dir()
        conf = RUN_DIR / "smb.conf"
        _write(conf, smb_conf(protocol, share, RUN_DIR, netbios_name(device_name)), 0o644)
        _write(RUN_DIR / "users.map", f"{SERVICE_USER} = {user}\n")
        job.emit("• Set username and password")
        rc, out = run(["smbpasswd", "-c", str(conf), "-s", "-a", SERVICE_USER], 20, f"{password}\n{password}\n")
        if rc:
            raise OSError("Could not set the SMB password: " + (out.strip().splitlines() or ["?"])[-1])
        job.emit("• Start SMB server")
        cmd = [daemon, "--foreground", "--no-process-group", "-s", str(conf)]
        pid = None
        if shutil.which("systemd-run"):
            run(["systemctl", "stop", UNIT], 15)
            run(["systemctl", "reset-failed", UNIT], 5)
            _step(job, "Start pinetmon-smb", ["systemd-run", f"--unit={UNIT}", "--collect", "--quiet",
                                              "--description=PiNetMon Host SMB share"] + cmd, 15)
        else:                                       # not under systemd (development machine)
            pid = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True).pid
        end = time.monotonic() + 10
        while time.monotonic() < end and not port_in_use():
            time.sleep(.25)
        if not port_in_use():
            log = (RUN_DIR / "smbd.log")
            tail = log.read_text(errors="replace").strip().splitlines()[-1:] if log.exists() else []
            raise OSError("SMB server did not start" + (": " + tail[0] if tail else ""))
        state = dict(drive=current["path"], label=C.drive_label(current), user=user, protocol=protocol,
                     share=SHARE_NAME, mount=str(MOUNT), started_at=time.strftime("%Y-%m-%d %H:%M"))
        if pid:
            state["pid"] = pid
        _write(_state_path(), json.dumps(state), 0o644)
    except Exception:
        _teardown()
        raise
    job.ok = True
    job.emit(f"✓ Sharing {SHARE_DIR} on {C.drive_label(current)} as '{user}' ({PROTOCOLS[protocol]})", T.GOOD)


def _teardown():
    state = {}
    try:
        state = json.loads(_state_path().read_text())
    except (OSError, ValueError):
        pass
    if state.get("pid"):
        try:
            os.killpg(int(state["pid"]), 15)
        except (OSError, ValueError):
            pass
    if shutil.which("systemctl"):
        run(["systemctl", "stop", UNIT], 20)
    run(["sync"], 60)
    unmounted = True
    if os.path.ismount(MOUNT):
        rc, _ = run(["umount", str(MOUNT)], 20)
        if rc:
            rc, _ = run(["umount", "-l", str(MOUNT)], 20)
        unmounted = rc == 0
    if RUN_DIR.exists():
        shutil.rmtree(RUN_DIR, ignore_errors=True)        # removes the password database too
    if state.get("drive") and unmounted:
        EJECTED_PATHS.add(state["drive"])
    return unmounted


def stop(job):
    """ThreadJob worker: stop smbd, flush and unmount the drive, delete the runtime files."""
    from .. import theme as T
    job.ok = False
    job.emit("• Stop SMB server and unmount the drive")
    with USB_IO_LOCK:
        ok = _teardown()
    job.ok = True
    job.emit("✓ Host SMB is off. The drive is safe to remove." if ok else
             "Host SMB is off; the drive is still busy. Wait, then use Eject.", T.GOOD if ok else T.WARN)
