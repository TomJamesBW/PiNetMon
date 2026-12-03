"""Device → Host SMB: share the Share folder of a prepared USB drive over the network."""
import pygame

from .. import netutil as N
from .. import theme as T
from ..theme import P
from ..tools import smbshare as S
from ..tools.capture import human
from ..widgets import Button, LogView, text
from .base import Screen


class SmbShareScreen(Screen):
    title = "Host SMB"

    def build(self):
        m, W = P(6), self.W
        y = self.hdr + P(24)
        fh = P(32)
        self.b_drive = self.add(Button((m, y, W - 2 * m, fh), "", self.next_drive, style="field",
                                       align="left", font_size=13))
        y += fh + m
        half = (W - 3 * m) // 2
        self.b_user = self.add(Button((m, y, half, fh), "", self.edit_user, style="field", align="left", font_size=13))
        self.b_pass = self.add(Button((2 * m + half, y, W - 3 * m - half, fh), "", self.edit_password,
                                      style="field", align="left", font_size=13))
        y += fh + m
        self.b_proto = self.add(Button((m, y, W - 2 * m, fh), "", self.next_protocol, style="chip", font_size=13))
        y += fh + m
        bh = P(40)
        self.log = self.add(LogView((m, y, W - 2 * m, self.H - y - bh - 2 * m), size=11, cont_indent=4))
        by = self.H - bh - m
        bw = (W - 3 * m) // 3
        self.b_scan = self.add(Button((m, by, bw, bh), "Rescan", self.scan, font_size=15))
        self.b_go = self.add(Button((2 * m + bw, by, W - 3 * m - bw, bh), "", self.toggle, style="primary",
                                    font_size=15))
        self.drives, self.drive_i, self.job, self.shown = [], 0, None, 0
        self.state = S.status()
        self.message = ("", T.DIM)
        self.scan()
        if self.state:
            self.show_connection()
        else:
            self.intro()

    # --- data -------------------------------------------------------------
    @property
    def password(self):
        return getattr(self.app, "smb_password", None)

    def user(self):
        return self.cfg.get("smb_user") or ""

    def protocol(self):
        value = self.cfg.get("smb_min_protocol") or "SMB2_02"
        return value if value in S.PROTOCOLS else "SMB2_02"

    def drive(self):
        return self.drives[self.drive_i] if self.drives else None

    def busy(self):
        return bool(self.job and self.job.running)

    def scan(self):
        if self.busy():
            return
        chosen = self.drive()
        self.drives = S.prepared_drives()
        paths = [d["path"] for d in self.drives]
        self.drive_i = paths.index(chosen["path"]) if chosen and chosen["path"] in paths else 0
        self.state = S.status()
        self.refresh()

    # --- text ---------------------------------------------------------------
    def intro(self):
        self.log.append("Shares the Share folder of a USB drive prepared with Make USB ready.", T.FG)
        self.log.append("Stays on until you turn it off here or the unit restarts or shuts down. "
                        "The password is kept in memory only.", T.DIM)
        self.log.append("Anyone on this network with the username and password can read and change "
                        "files in Share.", T.WARN)

    def show_connection(self):
        st = self.state
        self.log.append("", None)
        self.log.append(f"── Sharing since {st.get('started_at', '?')} ──", T.HEAD)
        addresses = S.addresses()
        if not addresses:
            self.log.append("No IPv4 address yet: connect a network adapter.", T.WARN)
        for iface, ip in addresses:
            self.log.append(f"{iface}  Windows  \\\\{ip}\\{S.SHARE_NAME}", T.FG)
            self.log.append(f"{' ' * len(iface)}  macOS    smb://{ip}/{S.SHARE_NAME}", T.FG)
        self.log.append(f"User {st.get('user', '?')} · {S.PROTOCOLS.get(st.get('protocol'), '?')} · "
                        f"drive {st.get('label', '?')}", T.DIM)

    def refresh(self):
        on, busy = bool(self.state), self.busy()
        d = self.drive()
        if on:
            self.b_drive.label = f"USB  {self.state.get('label', '?')} · {self.state.get('drive', '')} (shared)"
        elif d:
            more = f"  ({self.drive_i + 1}/{len(self.drives)}) ▸" if len(self.drives) > 1 else ""
            self.b_drive.label = f"USB  {S.C.drive_label(d)} · {d['path']} · {human(d['size'])}{more}"
        else:
            self.b_drive.label = "USB  no prepared drive: use Make USB ready, then Rescan"
        self.b_user.label = "User: " + (self.user() or "tap to set")
        self.b_pass.label = "Password: " + ("•" * 8 if self.password else "tap to set")
        self.b_proto.label = "Minimum: " + S.PROTOCOLS[self.state.get("protocol") if on else self.protocol()] + " ▸"
        for b in (self.b_drive, self.b_user, self.b_pass, self.b_proto):
            b.enabled = not on and not busy
        self.b_scan.enabled = not busy
        self.b_go.label = "Working…" if busy else ("Turn off sharing" if on else "Turn on sharing")
        self.b_go.style = "danger" if on else "primary"
        self.b_go.enabled = not busy and (on or bool(d))
        if busy:
            pass
        elif on:
            self.message = ("Sharing  \\\\" + (S.addresses()[0][1] if S.addresses() else "?") + "\\" + S.SHARE_NAME, T.GOOD)
        elif not self.message[0] or self.message[1] == T.GOOD:
            self.message = ("Off", T.DIM)
        self.app.dirty = True

    # --- actions ------------------------------------------------------------
    def next_drive(self):
        if self.drives:
            self.drive_i = (self.drive_i + 1) % len(self.drives)
            self.refresh()

    def next_protocol(self):
        keys = list(S.PROTOCOLS)
        self.cfg.set("smb_min_protocol", keys[(keys.index(self.protocol()) + 1) % len(keys)])
        self.refresh()

    def edit_user(self):
        def done(value):
            try:
                self.cfg.set("smb_user", S.validate_user(value))
                self.message = ("", T.DIM)
            except ValueError as error:
                self.message = (str(error), T.BAD)
            self.refresh()
        self.keyboard("SMB username", self.user(), done, allow_empty=True)

    def edit_password(self):
        def done(value):
            try:
                self.app.smb_password = S.validate_password(value)
                self.message = ("", T.DIM)
            except ValueError as error:
                self.message = (str(error), T.BAD)
            self.refresh()
        self.keyboard("SMB password (8–64, memory only)", "", done, allow_empty=True, secret=True)

    def toggle(self):
        if self.busy():
            return
        if self.state:
            self.log.append("", None)
            self.job = N.ThreadJob(S.stop)
        else:
            try:
                S.validate_user(self.user())
                S.validate_password(self.password)
            except ValueError as error:
                self.message = (str(error), T.BAD)
                self.refresh()
                return
            d = self.drive()
            if not d:
                return
            self.log.append("", None)
            self.job = N.ThreadJob(S.start, dict(d), self.user(), self.password, self.protocol(),
                                   self.cfg.get("device_name") or "")
        self.shown = 0
        self.message = ("Working…", T.WARN)
        self.refresh()

    def update(self):
        if not self.job:
            return False
        changed = False
        while self.shown < len(self.job.lines):
            line, colour = self.job.lines[self.shown]
            self.log.append(line, colour or T.FG)
            self.shown += 1
            changed = True
        if not self.job.running:
            ok = getattr(self.job, "ok", False)
            self.job = None
            self.state = S.status()
            self.drives = S.prepared_drives()
            self.drive_i = min(self.drive_i, max(0, len(self.drives) - 1))
            if self.state:
                self.show_connection()
            self.message = ("", T.DIM) if ok else ("Not finished: see below", T.BAD)
            self.refresh()
            changed = True
        return changed

    def go_back(self):
        if self.busy():
            self.message = ("Still working: wait a moment", T.WARN)
            self.app.dirty = True
            return
        super().go_back()

    def draw_body(self, surface):
        msg, colour = self.message
        text(surface, msg, (P(6), self.hdr + P(4)), 13, colour, True, max_w=self.W - P(12))
