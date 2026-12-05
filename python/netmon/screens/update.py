"""Device → Update: check for and install a new PiNetMon release from the touchscreen.

Runs the same updater as `sudo netmon-update`. The install is started as its own
transient systemd unit (pinetmon-update) so it survives install.sh restarting the
netmon service, which would otherwise kill it half way through.
"""
import os
import re
import shutil
import subprocess
import time

from .. import __version__, netutil as N
from .. import theme as T
from ..theme import P
from ..widgets import Button, LogView, text
from .base import Screen

LOG = "/var/log/pinetmon-update.log"
UNIT = "pinetmon-update"
VERSIONS = re.compile(r"Installed:\s*(\S+)\s+Package:\s*(\S+)")


def find_updater():
    """The installed netmon-update, or update.sh beside a source checkout."""
    path = shutil.which("netmon-update")
    if path:
        return path
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "update.sh")
    return here if os.path.isfile(here) else None


def line_colour(line):
    low = line.lower()
    if line.startswith("==>"):
        return T.FG
    if any(w in low for w in ("failed", "mismatch", "error", "refusing", "not found",
                              "no pinetmon package", "unsafe", "nothing was installed")):
        return T.BAD
    if "update is available" in low or "updated to" in low or "checksum verified" in low:
        return T.GOOD
    if "already matches" in low:
        return T.GOOD
    return T.DIM


class UpdateScreen(Screen):
    title = "Update"

    def build(self):
        m = P(6)
        bh = P(40)
        top = self.hdr + P(30)
        self.log = self.add(LogView((m, top, self.W - 2 * m, self.H - top - bh - 2 * m),
                                    size=11, cont_indent=4))
        bw = (self.W - 3 * m) // 2
        by = self.H - bh - m
        self.b_check = self.add(Button((m, by, bw, bh), "Check again", self.start_check,
                                       font_size=15))
        self.b_install = self.add(Button((2 * m + bw, by, self.W - 3 * m - bw, bh), "Install update",
                                         self.install, style="primary", font_size=15))
        self.updater = find_updater()
        self.job = None
        self.copied = 0
        self.state = "idle"          # idle | checking | available | current | failed | installing | done
        self.latest = None
        self.armed = 0
        self.tail_pos = 0
        self.next_poll = 0
        self.proc = None
        self.refresh_buttons()

    # Never start the screensaver over an install in progress.
    @property
    def keep_awake(self):
        return self.state == "installing"

    def on_enter(self):
        self.show_last_install()
        self.start_check()

    def on_exit(self):
        if self.job:
            self.job.stop()

    # --- status ---------------------------------------------------------------
    def status_line(self):
        if not self.updater:
            return "Updater not installed - reinstall with install.sh", T.BAD
        return {
            "idle": (f"Installed v{__version__}", T.DIM),
            "checking": ("Checking for updates…", T.WARN),
            "available": (f"Update available: v{__version__} → v{self.latest or '?'}", T.GOOD),
            "current": (f"Up to date (v{__version__})", T.GOOD),
            "failed": ("Couldn't check for updates - see below", T.BAD),
            "installing": ("Installing… the app restarts when it's done", T.WARN),
            "done": ("Updater finished - see below", T.DIM),
        }[self.state]

    def refresh_buttons(self):
        busy = self.state in ("checking", "installing")
        self.b_check.enabled = bool(self.updater) and not busy
        self.b_install.enabled = bool(self.updater) and not busy and self.state != "idle"
        armed = self.armed > time.time()
        if armed:
            self.b_install.label = "Tap again to install"
        elif self.state in ("current", "done"):
            self.b_install.label = "Reinstall"
        else:
            self.b_install.label = "Install update"
        self.b_install.style = "danger" if armed else "primary"

    # --- check ----------------------------------------------------------------
    def start_check(self):
        if not self.updater or self.state in ("checking", "installing"):
            return
        self.log.append("", None)
        self.log.append(f"── Check · {time.strftime('%H:%M')} ──", T.HEAD)
        self.state = "checking"
        self.latest = None
        self.copied = 0
        self.job = N.ThreadJob(self._check)
        self.refresh_buttons()
        self.app.dirty = True

    def _check(self, job):
        p = subprocess.Popen([self.updater, "--check"], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, errors="replace")
        with p.stdout:
            for line in p.stdout:
                if job.cancel:
                    p.kill()
                    break
                job.emit(line.rstrip(), line_colour(line))
        p.wait()

    def _check_finished(self):
        out = "\n".join(t for t, _ in self.job.lines)
        m = VERSIONS.search(out)
        if m:
            self.latest = m.group(2) if m.group(2) != "unknown" else None
        if "update is available" in out:
            self.state = "available"
        elif "already matches" in out:
            self.state = "current"
        else:
            self.state = "failed"
        self.job = None

    # --- install --------------------------------------------------------------
    def install(self):
        if self.state in ("checking", "installing", "idle") or not self.updater:
            return
        if self.armed <= time.time():
            self.armed = time.time() + 3
            self.refresh_buttons()
            return
        self.armed = 0
        args = [self.updater]
        if self.state in ("current", "done"):
            args.append("--force")
        try:
            with open(LOG, "w") as f:
                f.write(f"PiNetMon update started {time.strftime('%Y-%m-%d %H:%M')} "
                        f"from v{__version__}\n")
        except OSError as e:
            self.log.append(f"Can't write {LOG}: {e}", T.BAD)
            return
        shell = " ".join(f"'{a}'" for a in args)
        cmd = f"exec {shell} >>'{LOG}' 2>&1"
        self.log.append("", None)
        self.log.append(f"── Install · {time.strftime('%H:%M')} ──", T.HEAD)
        if shutil.which("systemd-run"):
            subprocess.run(["systemctl", "reset-failed", UNIT], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            rc, out = N.sh(["systemd-run", f"--unit={UNIT}", "--collect", "--quiet",
                            "--description=PiNetMon update", "/bin/sh", "-c", cmd], 15)
            if rc:
                self.log.append(out.strip() or f"systemd-run exited {rc}", T.BAD)
                if "already" in out.lower():
                    self.log.append("An update is already running.", T.WARN)
                return
        else:                         # not under systemd (development machine)
            self.proc = subprocess.Popen(["/bin/sh", "-c", cmd], start_new_session=True,
                                         stdin=subprocess.DEVNULL)
        self.state = "installing"
        self.tail_pos = 0
        self.next_poll = time.time() + 2
        self.refresh_buttons()

    def _running(self):
        if self.proc is not None:
            return self.proc.poll() is None
        _, out = N.sh(["systemctl", "is-active", UNIT], 3)
        return out.strip() in ("active", "activating")

    def _tail(self):
        try:
            with open(LOG, "rb") as f:
                f.seek(self.tail_pos)
                chunk = f.read()
        except OSError:
            return False
        end = chunk.rfind(b"\n") + 1          # whole lines only; the rest waits for next time
        if not end:
            return False
        self.tail_pos += end
        for line in chunk[:end].decode(errors="replace").splitlines():
            self.log.append(line, line_colour(line))
        return True

    def show_last_install(self):
        """An install ends with the app restarting, so show how the last one finished."""
        try:
            st = os.stat(LOG)
            with open(LOG, errors="replace") as f:
                lines = [l.rstrip() for l in f if l.strip()]
        except OSError:
            return
        if not lines:
            return
        self.log.append(f"── Last install · {time.strftime('%d %b %H:%M', time.localtime(st.st_mtime))} ──",
                        T.HEAD)
        for line in lines[-4:]:
            self.log.append(line, line_colour(line))

    # --- loop -----------------------------------------------------------------
    def update(self):
        changed = False
        if self.armed and self.armed <= time.time():
            self.armed = 0
            self.refresh_buttons()
            changed = True
        if self.job is not None:
            lines = self.job.lines[self.copied:]
            if lines:
                self.copied += len(lines)
                for t, c in lines:
                    self.log.append(t, c)
                changed = True
            if not self.job.running and self.copied == len(self.job.lines):
                self._check_finished()
                self.refresh_buttons()
                changed = True
        if self.state == "installing" and time.time() >= self.next_poll:
            self.next_poll = time.time() + 0.5
            changed = self._tail() or changed
            if not self._running():
                self._tail()
                self.state = "done"
                self.refresh_buttons()
                changed = True
        return changed

    def draw_body(self, s):
        msg, col = self.status_line()
        text(s, msg, (P(8), self.hdr + P(15)), 14, col, True, anchor="midleft", max_w=self.W - P(16))
