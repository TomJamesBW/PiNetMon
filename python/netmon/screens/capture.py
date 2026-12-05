from ..widgets import clipped_text
from .resultviews import ResultViews
import os
import threading
import time

import pygame

from .. import netutil
from .. import theme as T
from ..theme import P
from ..tools import capture as C
from ..widgets import Button, ListView, LogView, ellipsize, text
from .base import Screen

MIRROR_TIP = ("Tip: a switch only sends this port traffic to/from the Pi plus broadcasts. "
              "To see other devices, set up a mirror (SPAN) session on the switch with this "
              "port as the destination.")
from ..tools.capreader import CAPTURE_SUBDIR as SUBDIR


class CaptureScreen(ResultViews, Screen):
    result_kind = "capture"
    """Records straight onto a chosen USB drive, then shows a results summary."""
    title = "Packet Capture"

    def build(self):
        m, W = self.m, self.W
        y = self.hdr + m
        self.ifaces = [d["name"] for d in netutil.list_ifaces()] + ["any"]
        self.ifc = self.app.iface if self.app.iface in self.ifaces else self.ifaces[0]
        self.expr = self.cfg.get("capture_filter") or ""
        self.cap = None
        self.drives = []
        self.drive = None            # selected partition dict
        self.mount = None            # (mountpoint, mounted_by_us) while mounted
        self.idx = 0
        self.msg = None
        iw = P(96)
        self.b_iface = self.add(Button((m, y, iw, P(32)), "", self.cycle_iface, style="chip", font_size=14))
        self.b_filter = self.add(Button((2 * m + iw, y, W - 3 * m - iw, P(32)), "", self.edit_filter,
                                        style="field", align="left", font_size=14))
        y += P(32) + m
        ew = P(92)
        self.b_drive = self.add(Button((m, y, W - 3 * m - ew, P(32)), "", self.cycle_drive, style="chip",
                                       align="left", font_size=13))
        self.b_eject = self.add(Button((W - m - ew, y, ew, P(32)), "⏏ Eject", self.eject, font_size=14))
        y += P(32) + m
        fw = P(104)
        self.b_go = self.add(Button((m, y, W - 3 * m - fw, P(34)), "● Record to USB", self.toggle,
                                    style="primary", font_size=15))
        self.b_files = self.add(Button((W - m - fw, y, fw, P(34)), "Files", self.files, font_size=14))
        y += P(34) + m
        self.stat_r = pygame.Rect(m, y, W - 2 * m, P(18))
        y += P(18) + m
        self.log = self.add(LogView((m, y, W - 2 * m, self.H - y - m), size=11, cont_indent=2))
        self.log.append(MIRROR_TIP, T.WARN)
        self.log.append("Captures are written straight to the USB drive (not the SD card) and "
                        "summarised when you stop.", T.DIM)
        self.scan_drives()
        self.refresh()

    # ---------------------------------------------------------------- drives
    def scan_drives(self):
        self.drives = C.usb_partitions()
        want = self.cfg.get("capture_drive")
        cur = self.drive["path"] if self.drive else None
        self.drive = next((d for d in self.drives if d["path"] == cur), None) or \
            next((d for d in self.drives if C.drive_label(d) == want), None) or \
            (self.drives[0] if self.drives else None)

    def cycle_drive(self):
        if self.busy():
            return
        if self.mount:
            self.log.append("Eject the current drive before switching.", T.WARN)
            return
        self.scan_drives()
        if len(self.drives) > 1 and self.drive in self.drives:
            self.drive = self.drives[(self.drives.index(self.drive) + 1) % len(self.drives)]
        if self.drive:
            self.cfg.set("capture_drive", C.drive_label(self.drive))
        self.msg = None
        self.refresh()

    def ensure_mounted(self):
        if self.mount and (os.path.ismount(self.mount[0]) or not self.mount[1]):
            return self.mount[0]
        if not self.drive:
            raise OSError("no USB drive selected")
        self.mount = C.mount_drive(self.drive)
        return self.mount[0]

    def eject(self):
        if self.busy():
            self.log.append("Stop the recording first.", T.WARN)
            return
        if not self.mount:
            self.scan_drives()
            if self.drive and self.drive.get("mountpoint"):
                self.mount = (self.drive["mountpoint"], False)
            else:
                self.msg = ("Nothing mounted: safe to remove.", T.GOOD)
                self.refresh()
                return
        ok, msg = C.eject_drive(self.mount[0])
        self.log.append(("✓ " if ok else "! ") + msg, T.GOOD if ok else T.WARN)
        if ok:
            self.mount = None
            self.msg = (msg, T.GOOD)
            self.scan_drives()
        self.refresh()

    def on_exit(self):
        if self.cap:
            self.cap.stop("left screen")
            self.cap.join(5)
        if self.mount and self.mount[1]:          # we mounted it: never leave it mounted
            C.eject_drive(self.mount[0])
            self.mount = None

    def dest_dir(self):
        return os.path.join(self.mount[0], SUBDIR) if self.mount else None

    # ---------------------------------------------------------------- options
    def refresh(self):
        self.b_iface.label = f"{self.ifc} ▸"
        self.b_filter.label = f"Filter: {self.expr}" if self.expr else "Filter: everything"
        if self.drive:
            free = C.free_bytes(self.mount[0]) if self.mount else self.drive.get("size", 0)
            what = "free" if self.mount else "drive"
            n = f" · 1 of {len(self.drives)}" if len(self.drives) > 1 else ""
            self.b_drive.label = (f"USB: {C.drive_label(self.drive)} · {self.drive['fstype']} · "
                                  f"{C.human(free)} {what}{n} ▸")
        else:
            self.b_drive.label = "No USB drive found: insert one, then tap to rescan ▸"
        self.b_go.enabled = self.drive is not None or self.busy()
        self.b_eject.enabled = self.drive is not None and not self.busy()
        self.b_files.enabled = self.drive is not None

    def cycle_iface(self):
        if not self.busy():
            self.ifc = self.ifaces[(self.ifaces.index(self.ifc) + 1) % len(self.ifaces)]
            self.refresh()

    def edit_filter(self):
        if self.busy():
            return

        def done(v):
            v = v.strip()
            err = C.check_filter(self.ifc, v) if v else None
            if err:
                self.log.append(f"✗ Filter rejected: {err}", T.BAD)
                return
            self.expr = v
            self.cfg.set("capture_filter", v)
            self.refresh()
        self.keyboard("Capture filter (blank = everything)", self.expr, done, allow_empty=True)

    # ---------------------------------------------------------------- record
    def busy(self):
        return self.cap is not None and not self.cap.finished

    def toggle(self):
        if self.busy():
            self.cap.stop()
            return
        if not self.drive:
            self.scan_drives()
            self.refresh()
            if not self.drive:
                self.log.append("Insert a USB drive (FAT32, exFAT, ext4 or NTFS) to record.", T.BAD)
                return
        try:
            self.ensure_mounted()
        except OSError as e:
            self.log.append(f"✗ {e}", T.BAD)
            return
        if C.free_bytes(self.mount[0]) < 64 << 20:
            self.log.append("✗ The USB drive is full (under 64 MB free).", T.BAD)
            return
        self.log.clear()
        self.log.append(MIRROR_TIP, T.WARN)
        self.log.append(f"Recording {self.ifc}" + (f" · filter: {self.expr}" if self.expr else
                                                   " · everything") +
                        f" → {C.drive_label(self.drive)}:/{SUBDIR}", T.HEAD)
        self.cap = C.Capture(self.ifc, self.expr, self.cfg.get("capture_max_mb"),
                             dest_dir=self.dest_dir(), fstype=self.drive["fstype"])
        self.idx = 0
        self.msg = None
        self.cap.start()

    def files(self):
        if self.busy() or not self.drive:
            return
        try:
            self.ensure_mounted()
        except OSError as e:
            self.log.append(f"✗ {e}", T.BAD)
            return
        self.app.push(CaptureFilesScreen(self.app, self.dest_dir(), C.drive_label(self.drive)))

    def update(self):
        changed = False
        busy = self.busy()
        lbl, st = ("■ Stop", "stop") if busy else ("● Record to USB", "primary")
        if lbl != self.b_go.label:
            self.b_go.label, self.b_go.style = lbl, st
            changed = True
            self.refresh()
            if not busy and self.cap:
                c = self.cap
                netutil.sh(["sync"], 30)
                if c.error:
                    self.log.append(f"✗ {c.error}", T.BAD)
                self.log.append(f"Saved {c.packets} packets ({C.human(c.bytes)}) to "
                                f"{C.drive_label(self.drive)}:/{SUBDIR}/{os.path.basename(c.path)}" +
                                (f": {c.stop_reason}" if c.stop_reason else ""), T.GOOD)
                if c.packets and os.path.exists(c.path):
                    self.app.push(CaptureResultsScreen(self.app, c.path, C.drive_label(self.drive),
                                                       c.iface, c.expr))
        if self.cap:
            new = self.cap.lines[self.idx:] if self.idx <= len(self.cap.lines) else self.cap.lines
            if new:
                self.idx = len(self.cap.lines)
                for line in new[-300:]:
                    self.log.append(line, self._color(line))
                changed = True
            if busy and int(time.time() * 2) != getattr(self, "_tick", 0):
                self._tick = int(time.time() * 2)
                changed = True
        return changed

    def on_resume(self):
        self.refresh()

    @staticmethod
    def _color(line):
        l = line.lower()
        if l.startswith("arp") or "who-has" in l:
            return T.WARN
        if "icmp" in l:
            return T.HEAD
        if ".53:" in l or ".53 " in l or " domain" in l:
            return T.GOOD
        if l.startswith(("stp", "lldp", "cdp", "802.1")) or "llc" in l:
            return T.ACCENT
        return None

    def draw_body(self, s):
        r = self.stat_r
        c = self.cap
        if self.msg and not self.busy():
            text(s, self.msg[0], (r.x + P(2), r.y + P(1)), 12, self.msg[1], True, max_w=r.w - P(4))
            return
        if c is None:
            where = f"{self.mount[0]}/{SUBDIR}" if self.mount else "USB drive (mounted when you record)"
            text(s, f"Saves to {where}", (r.x + P(2), r.y + P(1)), 11, T.DIM, max_w=r.w - P(4))
            return
        el = int(c.elapsed())
        pps = c.packets / max(1, c.elapsed())
        if self.busy():
            on = int(time.time() * 2) % 2 == 0
            pygame.draw.circle(s, T.BAD if on else T.PANEL2, (r.x + P(7), r.centery), P(5))
            free = C.free_bytes(self.mount[0]) if self.mount else 0
            msg = f"{c.packets} pkts · {C.human(c.bytes)} · {el // 60}:{el % 60:02d} · {pps:.0f}/s · " \
                  f"{C.human(free)} free"
            text(s, msg, (r.x + P(18), r.y + P(1)), 12, T.FG, True, max_w=r.w - P(20))
        else:
            text(s, f"Last: {c.packets} pkts · {C.human(c.bytes)} · {el}s", (r.x + P(2), r.y + P(1)),
                 12, T.DIM, True, max_w=r.w - P(4))


class CaptureFilesScreen(Screen):
    """Captures on the USB drive; tap one to see its results."""
    title = "Captures on USB"

    def __init__(self, app, directory, label):
        self.dir = directory
        self.label = label
        super().__init__(app)

    def build(self):
        m = self.m
        self.list = self.add(ListView((m, self.hdr + m, self.W - 2 * m, self.H - self.hdr - 2 * m),
                                      P(40), self.render_row, self.open, "No captures on this drive yet"))
        self.list.set_items(sorted(C.list_captures(self.dir), key=lambda f: -f["mtime"]))

    def render_row(self, s, r, f, pressed):
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(5))
        f1, f2 = T.font(13, True), T.font(11)
        clipped_text(s,f1,f["name"],(r.x+P(8),r.y+P(4)),T.FG,r.w-P(16))
        sub = f"{C.human(f['size'])} · {time.strftime('%Y-%m-%d %H:%M', time.localtime(f['mtime']))} · " \
              f"{self.label}:/{SUBDIR}"
        clipped_text(s,f2,sub,(r.x+P(8),r.y+P(22)),T.DIM,r.w-P(16))

    def open(self, f):
        self.app.push(CaptureResultsScreen(self.app, f["path"], self.label))


def bar(frac, width=10):
    full = int(round(frac * width))
    return "█" * full + "·" * (width - full)


class CaptureResultsScreen(ResultViews, Screen):
    result_kind = "capture_results"
    """Summary of a recorded capture: protocols, talkers, conversations, services, DNS, L2."""
    title = "Capture results"

    def __init__(self, app, path, label="", iface="", expr=""):
        self.path = path
        self.label = label
        self.cap_iface = iface        # (Screen.iface is the app-wide interface property)
        self.expr = expr
        super().__init__(app)

    def build(self):
        m = self.m
        self.log = self.add(LogView((m, self.hdr + m, self.W - 2 * m, self.H - self.hdr - 2 * m),
                                    size=11, cont_indent=4))
        self.res = None
        self.reader = None
        self.progress = 0.0
        self.cancel = False
        self.log.append(f"Analysing {os.path.basename(self.path)}…", T.DIM)
        threading.Thread(target=self._work, daemon=True).start()
        self.shown = False

    def _work(self):
        def prog(f):
            self.progress = f
        res = C.analyze(self.path, progress=prog, cancel=lambda: self.cancel)
        self.reader = None
        if not self.cancel and not res["error"] and res["packets"]:
            # Summary beside the .pcap + capturereader.html at the drive root.
            from ..storage import USB_IO_LOCK
            from ..tools import capreader as CR
            try:
                with USB_IO_LOCK:
                    self.reader = CR.save_summary(self.path, res, self.cap_iface, self.expr,
                                                  self.cfg.get("device_name") or "")
            except (OSError, ValueError) as e:
                self.reader = e
        self.res = res

    def on_exit(self):
        self.cancel = True

    def update(self):
        if self.res is not None and not self.shown:
            self.shown = True
            self.log.set_lines(self.lines(self.res), keep_scroll=False)
            return True
        if self.res is None and int(time.time() * 4) != getattr(self, "_t", 0):
            self._t = int(time.time() * 4)       # animate the progress bar
            return True
        return False

    def lines(self, r):
        L = []
        add = lambda t, c=None: L.append((t, c))
        head = lambda t: (add(""), add(f"── {t} ──", T.HEAD))
        if r["error"]:
            add(f"✗ {r['error']}", T.BAD)
            return L
        dur = (r["last"] - r["first"]) if r["first"] is not None else 0
        add(os.path.basename(self.path), T.HEAD)
        if self.label:
            add(f"on {self.label}:/{SUBDIR}" + (f" · {self.cap_iface}" if self.cap_iface else "") +
                (f" · filter '{self.expr}'" if self.expr else ""), T.DIM)
        rate = r["bytes"] * 8 / dur / 1e6 if dur > 0 else 0
        add(f"{r['packets']:,} packets · {C.human(r['bytes'])} · {dur:.1f} s · "
            f"avg {rate:.2f} Mbps · {r['packets'] / dur if dur > 0 else 0:.0f} pkt/s")
        if r["truncated"]:
            add(f"(summary covers the first {r['packets']:,} packets)", T.WARN)
        total = max(1, r["packets"])
        # warnings first: what an engineer should look at
        warn = []
        if r["packets"] > 500 and r["bcast"] / total > 0.2:
            warn.append(f"⚠ {100 * r['bcast'] / total:.0f}% broadcast traffic: check for a loop or broadcast storm")
        if r["tcp"] > 50 and r["tcp_rst"] / r["tcp"] > 0.05:
            warn.append(f"⚠ {r['tcp_rst']} TCP resets ({100 * r['tcp_rst'] / r['tcp']:.0f}% of TCP): refused or blocked connections")
        if r["tcp_syn"] > 200 and r["tcp_syn"] > r["tcp"] * 0.5:
            warn.append(f"⚠ {r['tcp_syn']} connection attempts: scanning or a failing service?")
        if r["proto"].get("malformed"):
            warn.append(f"⚠ {r['proto']['malformed']} malformed/truncated frames")
        for w in warn:
            add(w, T.BAD)
        head("Protocols")
        for name, n in r["proto"].most_common(8):
            add(f"{name:<9}{bar(n / total)} {100 * n / total:5.1f}%  {n:,} · {C.human(r['proto_bytes'][name])}")
        if r["ipver"]:
            add("   " + " · ".join(f"{k} {v:,}" for k, v in r["ipver"].most_common()), T.DIM)
        if r["talkers"]:
            head("Top talkers (bytes sent + received)")
            for ip, b in r["talkers"].most_common(6):           # share of all captured bytes
                add(f"{ip:<16} {C.human(b):>9}  {100 * b / max(1, r['bytes']):4.0f}%")
        if r["convs"]:
            head("Top conversations")
            for (a, b), byts in r["convs"].most_common(5):
                add(f"{a} ↔ {b}")
                add(f"    {r['conv_pkts'][(a, b)]:,} pkts · {C.human(byts)}", T.DIM)
        if r["services"]:
            head("Services (packets)")
            items = r["services"].most_common(10)
            for i in range(0, len(items), 2):
                add("   ".join(f"{k:<13}{v:>7,}" for k, v in items[i:i + 2]))
        if r["dns"]:
            head(f"DNS names queried ({len(r['dns'])})")
            for q, n in r["dns"].most_common(8):
                add(f"{n:>5}  {q}")
        if r["icmp"]:
            head("ICMP")
            add("   ".join(f"{k}: {v}" for k, v in r["icmp"].most_common(5)))
        head("Layer 2")
        if r["linktype"] == 1:
            add(f"Unique MACs     {len(r['macs'])}")
        add(f"Broadcast       {r['bcast']:,} ({100 * r['bcast'] / total:.1f}%)")
        add(f"Multicast       {r['mcast']:,} ({100 * r['mcast'] / total:.1f}%)")
        add(f"ARP requests    {r['arp_req']:,}")
        if r["vlans"]:
            add("VLAN tags       " + ", ".join(f"{v} ({n})" for v, n in sorted(r["vlans"].items())))
        else:
            add("VLAN tags       none (untagged / access port)")
        add("")
        if isinstance(self.reader, Exception):
            add(f"! Couldn't update capturereader.html: {self.reader}", T.WARN)
        elif self.reader:
            add("For packet-level detail open capturereader.html at the root of the drive in "
                "any browser (or the .pcap in Wireshark).", T.DIM)
        else:
            add("Open the .pcap in Wireshark for packet-level detail.", T.DIM)
        return L

    def draw_body(self, s):
        if self.res is None:
            r = self.log.rect
            bar_r = pygame.Rect(r.x + P(20), r.centery, r.w - P(40), P(8))
            pygame.draw.rect(s, T.PANEL2, bar_r, border_radius=P(4))
            pygame.draw.rect(s, T.ACCENT, (bar_r.x, bar_r.y, int(bar_r.w * self.progress), P(8)),
                             border_radius=P(4))
