"""Device → Make USB ready: erase a USB drive and set it up for PiNetMon."""
import time

import pygame

from .. import netutil as N
from .. import theme as T
from ..theme import P
from ..tools import usbprep as U
from ..tools.capture import human
from ..widgets import Button, ListView, LogView, text
from .base import Screen


class UsbPrepScreen(Screen):
    title = "Make USB ready"

    def build(self):
        m = P(6)
        bh = P(40)
        top = self.hdr + P(24)
        list_h = P(48) * 2 + P(4)
        self.list = self.add(ListView((m, top, self.W - 2 * m, list_h), P(48), self.row, self.pick,
                                      "Plug in a USB drive, then tap Rescan"))
        y = top + list_h + m
        self.log = self.add(LogView((m, y, self.W - 2 * m, self.H - y - bh - 2 * m), size=11, cont_indent=4))
        bw = (self.W - 3 * m) // 3
        by = self.H - bh - m
        self.b_scan = self.add(Button((m, by, bw, bh), "Rescan", self.scan, font_size=15))
        self.b_go = self.add(Button((2 * m + bw, by, self.W - 3 * m - bw, bh), "Make USB ready",
                                    self.go, style="primary", font_size=15))
        self.disks = []
        self.chosen = None
        self.armed = 0
        self.job = None
        self.shown = 0
        self.message = ("Erases the whole drive", T.WARN)
        fs = U.filesystem()
        self.log.append("Erases the chosen drive and sets it up for PiNetMon:", T.FG)
        self.log.append(f"{'exFAT' if fs and fs[0] == 'exfat' else 'FAT32'}, labelled "
                        f"{fs[1] if fs else U.LABEL_EXFAT}; report, heat map and capture readers; "
                        "AutoTest-ProfileCreator.html; PiNetMon/reports, surveys, profiles, "
                        "netmon-captures and Share (for Host SMB) folders.", T.DIM)
        if not fs:
            self.log.append("exFAT/FAT32 tools are missing: run the installer again "
                            "(sudo netmon-update --force).", T.BAD)
        self.scan()

    @property
    def keep_awake(self):
        return bool(self.job and self.job.running)

    def scan(self):
        if self.job and self.job.running:
            return
        self.disks = U.usb_disks()
        if self.chosen not in [d["path"] for d in self.disks]:
            self.chosen = self.disks[0]["path"] if len(self.disks) == 1 else None
        self.armed = 0
        self.list.set_items(self.disks)
        self.message = (("No USB drive found" if not self.disks else
                         "Tap the drive to erase" if not self.chosen else "Erases the whole drive"), T.WARN)
        self.refresh()

    def disk(self):
        return next((d for d in self.disks if d["path"] == self.chosen), None)

    def row(self, surface, rect, item, pressed):
        selected = item["path"] == self.chosen
        pygame.draw.rect(surface, T.PANEL2 if pressed or selected else T.PANEL, rect.inflate(0, -P(4)),
                         border_radius=P(6))
        if selected:
            pygame.draw.rect(surface, self.accent, rect.inflate(0, -P(4)), 2, border_radius=P(6))
        text(surface, f"{item['model']} · {human(item['size'])}", (rect.x + P(10), rect.y + P(6)), 14, T.FG, True,
             max_w=rect.w - P(20))
        labels = ", ".join(p["label"] or p["fstype"] or "unformatted" for p in item["parts"]) or "no partitions"
        text(surface, f"{item['path']} · {labels}", (rect.x + P(10), rect.y + P(27)), 11, T.DIM,
             max_w=rect.w - P(20))

    def pick(self, item):
        if self.job and self.job.running:
            return
        self.chosen = item["path"]
        self.armed = 0
        self.message = ("Erases the whole drive", T.WARN)
        self.refresh()

    def refresh(self):
        busy = bool(self.job and self.job.running)
        disk = self.disk()
        armed = self.armed > time.time()
        self.b_scan.enabled = not busy
        self.b_go.enabled = bool(disk) and not busy and bool(U.filesystem())
        self.b_go.label = ("Working…" if busy else
                           f"Tap again: erase {human(disk['size'])}" if armed and disk else "Make USB ready")
        self.b_go.style = "danger" if armed else "primary"
        self.app.dirty = True

    def go(self):
        disk = self.disk()
        if not disk or (self.job and self.job.running):
            return
        if self.armed <= time.time():
            self.armed = time.time() + 4
            self.message = (f"All data on {disk['model']} will be erased", T.BAD)
            self.refresh()
            return
        self.armed = 0
        self.log.append("", None)
        self.log.append(f"── {disk['model']} · {disk['path']} · {time.strftime('%H:%M')} ──", T.HEAD)
        self.shown = 0
        self.message = ("Preparing… don't remove the drive", T.WARN)
        self.job = N.ThreadJob(U.prepare, dict(disk))
        self.refresh()

    def update(self):
        changed = False
        if self.armed and self.armed <= time.time():
            self.armed = 0
            self.message = ("Erases the whole drive", T.WARN)
            self.refresh()
            changed = True
        if self.job:
            while self.shown < len(self.job.lines):
                line, colour = self.job.lines[self.shown]
                self.log.append(line, colour or T.FG)
                self.shown += 1
                changed = True
            if not self.job.running:
                ok = getattr(self.job, "ok", False)
                self.message = ("Ready: safe to remove" if ok else "Not finished: see below", T.GOOD if ok else T.BAD)
                self.job = None
                self.disks = U.usb_disks()
                self.list.set_items(self.disks)
                self.refresh()
                changed = True
        return changed

    def go_back(self):
        if self.job and self.job.running:
            self.message = ("Still working: wait until the drive is ready", T.WARN)
            self.app.dirty = True
            return
        super().go_back()

    def draw_body(self, surface):
        msg, colour = self.message
        text(surface, msg, (P(6), self.hdr + P(4)), 13, colour, True, max_w=self.W - P(12))
