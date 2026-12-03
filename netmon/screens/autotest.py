"""AutoTest job setup, editable site profiles and retained result/report controls."""
import copy
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pygame

from .. import netutil as N, reports as R, theme as T
from ..theme import P
from ..tools import autotest as A, capture as C
from ..tools import wifi as W
from ..widgets import Button, ListView, LogView, text
from .base import Screen
from .resultviews import ResultViews


class ChoiceScreen(Screen):
    def __init__(self, app, title, choices, on_select):
        self.title, self.choices, self.on_select = title, choices, on_select
        super().__init__(app)

    def build(self):
        self.list = self.add(ListView((self.m, self.hdr+self.m, self.W-2*self.m,
                                      self.H-self.hdr-2*self.m), P(64), self.row, self.select,
                                      "No choices available"))
        self.list.set_items(self.choices)

    def row(self, surface, rect, item, pressed):
        pygame.draw.rect(surface, T.PANEL2 if pressed else T.PANEL, rect, border_radius=P(6))
        text(surface, item["label"], (rect.x+P(10), rect.y+P(8)), 15, T.FG, True, max_w=rect.w-P(20))
        text(surface, item.get("detail",""), (rect.x+P(10), rect.y+P(33)), 11, T.DIM, max_w=rect.w-P(20))

    def select(self, item):
        self.app.pop()
        self.on_select(item["value"])


def storage_choices():
    return [dict(label="On device", detail="Saved locally; no USB required", value=dict(kind="local"))] + [
        dict(label="USB: " + C.drive_label(p), detail=f"{p['path']} · {p['fstype']} · {C.human(p['size'])}",
             value=dict(p, kind="usb")) for p in C.usb_partitions()]


def wifi_password(app,profile):
    cached=getattr(app,"autotest_wifi_credentials",{}).get(profile.get("id"))
    return cached["password"] if cached and cached["ssid"]==profile.get("wifi_ssid") else None


def remember_wifi_password(app,profile,password):
    if not hasattr(app,"autotest_wifi_credentials"):
        app.autotest_wifi_credentials={}
    app.autotest_wifi_credentials[profile["id"]]=dict(ssid=profile["wifi_ssid"],password=password)


def finish_autotest_jobs(app,timeout=30):
    """Give cancellation/recovery/report writes a bounded normal-exit grace period."""
    jobs=[job for job in getattr(app,"autotest_jobs",[]) if job.running]
    for job in jobs:
        job.stop()
    until=time.monotonic()+timeout
    while any(job.running for job in jobs) and time.monotonic()<until:
        time.sleep(.1)
    return not any(job.running for job in jobs)


class AutoTestScreen(Screen):
    title = "AutoTest"

    def build(self):
        self.message = "Date/time automatic · clock checked during test"
        specs = [("site", "Site", self.edit_site), ("outlet", "Outlet / location", self.edit_outlet),
                 ("adapter", "Test adapter", self.choose_adapter), ("profile", "Test profile", self.choose_profile),
                 ("storage", "Reports / storage", self.choose_storage), ("notes", "Technician / notes", self.edit_notes)]
        self.buttons = {}
        gap, top = P(6), self.hdr + P(6)
        width = (self.W-3*gap)//2
        height = (self.H-top-P(66)-2*gap)//3
        for i, (key, label, callback) in enumerate(specs):
            self.buttons[key] = self.add(Button((gap+(i%2)*(width+gap), top+(i//2)*(height+gap),
                                                 width, height), label, callback, sub=" ", font_size=15))
        y = self.H-P(42)
        self.run_button = self.add(Button((P(6),y,self.W//2-P(9),P(36)), "Run AutoTest", self.start, style="primary", font_size=15))
        width = (self.W-self.W//2-P(15))//2
        self.add(Button((self.W//2,y,width,P(36)), "Profile", self.edit_profile, font_size=13))
        self.add(Button((self.W//2+width+P(6),y,width,P(36)), "Eject", self.eject, font_size=13))
        self.eject_job = None
        self.refresh()

    def profile(self):
        return next((p for p in A.profiles(self.cfg) if p.get("id") == self.cfg.get("autotest_profile")), A.profiles(self.cfg)[0])

    def refresh(self):
        b = self.buttons
        b["site"].sub = self.cfg.get("autotest_site") or "tap to enter"
        b["outlet"].sub = self.cfg.get("autotest_outlet") or "not entered"
        selected = self.cfg.get("autotest_interface") or "auto"
        b["adapter"].sub = f"Auto ({self.app.iface})" if selected == "auto" else selected
        b["profile"].sub = self.profile()["name"]
        dest = self.cfg.get("autotest_storage") or dict(kind="local")
        b["storage"].sub = "On device" if dest.get("kind") == "local" else "USB: " + (dest.get("label") or dest.get("path",""))
        b["notes"].sub = self.cfg.get("autotest_technician") or self.cfg.get("autotest_notes") or "optional"

    def on_resume(self):
        self.refresh()

    def edit(self, key, title, allow_empty=False):
        def done(value):
            self.cfg.set(key, value.strip())
            self.refresh()
        self.keyboard(title, self.cfg.get(key) or "", done, allow_empty=allow_empty)

    def edit_site(self):
        self.edit("autotest_site", "Site name")

    def edit_outlet(self):
        self.edit("autotest_outlet", "Outlet / location", True)

    def edit_notes(self):
        choices = [
            dict(label="Technician", detail=self.cfg.get("autotest_technician") or "Optional",
                 value=("autotest_technician","Technician")),
            dict(label="Job notes", detail=self.cfg.get("autotest_notes") or "Optional",
                 value=("autotest_notes","Job notes"))]
        if getattr(self.app, "autotest_last_report", None):
            choices.append(dict(label="Last AutoTest", detail="Review or save the retained result", value="last"))
        def selected(field):
            if field == "last":
                self.app.push(AutoTestResultsScreen.from_report(self.app, self.app.autotest_last_report))
            else:
                self.edit(*field, allow_empty=True)
        self.app.push(ChoiceScreen(self.app, "Job details", choices, selected))

    def choose_adapter(self):
        choices = [dict(label="Auto / selected interface", detail="Frozen to a specific adapter when the run starts", value="auto")]
        for adapter in N.list_ifaces():
            link = N.link_info(adapter["name"])
            choices.append(dict(label=adapter["label"] + " · " + adapter["name"],
                                detail=("Link up" if link.get("carrier") else "No link") +
                                (" · " + adapter["product"] if adapter.get("product") else ""),
                                value=adapter["name"]))
        self.app.push(ChoiceScreen(self.app, "Test adapter", choices,
                                  lambda value: self.setting("autotest_interface", value)))

    def setting(self, key, value):
        self.cfg.set(key, value)
        self.refresh()

    def choose_profile(self):
        choices = [dict(label=p["name"], detail=f"{len(p['checks'])} checks · tap Profile to edit expectations",
                        value=p["id"]) for p in A.profiles(self.cfg)]
        choices.append(dict(label="Import from USB…", detail="Profiles made with AutoTest-ProfileCreator.html",
                            value=None))
        def selected(value):
            if value is None:
                self.app.push(ProfileImportScreen(self.app, self.imported))
                return
            self.setting("autotest_profile",value)
            profile=self.profile()
            if "wifi_connect" in profile["checks"] and not profile.get("wifi_ssid"):
                self.app.push(ProfileScreen(self.app,profile))
        self.app.push(ChoiceScreen(self.app, "Test profile", choices,selected))

    def choose_storage(self):
        def selected(value):
            if value.get("kind") == "browse":
                self.app.push(ReportLibraryScreen(self.app))
            else:
                self.setting("autotest_storage", value)
        choices = storage_choices() + [dict(label="Browse saved reports", detail="Review or copy a local report to USB",
                                           value=dict(kind="browse"))]
        self.app.push(ChoiceScreen(self.app, "Reports / storage", choices, selected))

    def edit_profile(self):
        self.app.push(ProfileScreen(self.app, self.profile()))

    def imported(self, message):
        self.message = message
        self.refresh()

    def start(self):
        if any(j.running for j in getattr(self.app,"autotest_jobs",[])):
            self.message="Previous AutoTest/report is still finishing. Please wait."
            return
        if not (self.cfg.get("autotest_site") or "").strip():
            self.message = "Enter the site name before starting."
            return
        try:
            profile = A.validate_profile(self.profile())
        except ValueError as error:
            self.message = str(error)
            return
        iface = self.cfg.get("autotest_interface") or "auto"
        if iface == "auto":
            iface = self.app.iface
        adapter = next((a for a in N.list_ifaces() if a["name"] == iface), None)
        if adapter is None:
            self.message = "Selected adapter is unavailable. Choose Test adapter."
            return
        password=None
        if "wifi_connect" in profile["checks"]:
            if adapter.get("kind")!="wifi":
                self.message="This profile requires a Wi-Fi test adapter."
                return
            password=wifi_password(self.app,profile)
            try:
                A.validate_wifi_password(profile,password)
            except ValueError:
                def entered(value):
                    try:
                        A.validate_wifi_password(profile,value)
                    except ValueError as error:
                        self.message=str(error)
                        return
                    remember_wifi_password(self.app,profile,value)
                    self.start()
                self.keyboard("Wi-Fi password (session only)","",entered,allow_empty=True,secret=True)
                return
        metadata = dict(site=self.cfg.get("autotest_site"), outlet=self.cfg.get("autotest_outlet") or "",
                        device_name=self.cfg.get("device_name") or "", notes=self.cfg.get("autotest_notes") or "",
                        technician=self.cfg.get("autotest_technician") or "")
        destination = copy.deepcopy(self.cfg.get("autotest_storage") or dict(kind="local"))
        if destination.get("kind") == "usb" and not any(p["path"] == destination.get("path") and
                p.get("label") == destination.get("label") for p in C.usb_partitions()):
            self.message = "Selected USB is missing. Choose Save reports."
            return
        self.last_run = AutoTestResultsScreen(self.app, iface, adapter, profile, metadata, destination,
                                              wifi_password=password)
        self.app.push(self.last_run)

    def eject(self):
        if any(j.running for j in getattr(self.app,"autotest_jobs",[])):
            self.message = "AutoTest/report write still running. Wait before ejecting."
            return
        if self.eject_job and self.eject_job.running:
            return
        destination = self.cfg.get("autotest_storage") or {}
        if destination.get("kind") != "usb":
            self.message = "Choose a USB report destination first."
            return
        def work(job):
            with R.USB_IO_LOCK:
                R.EJECTED_PATHS.add(destination["path"])
                part = next((p for p in C.usb_partitions() if p["path"] == destination.get("path")), None)
                if not part or not part.get("mountpoint"):
                    job.message = "USB report writes complete; safe to remove."
                else:
                    ok, job.message = C.eject_drive(part["mountpoint"])
                    if not ok:
                        job.message = "USB busy: " + job.message
        self.message = "Finishing USB writes…"
        self.eject_job = N.ThreadJob(work)

    def update(self):
        if self.eject_job and not self.eject_job.running:
            self.message = getattr(self.eject_job, "message", "Eject failed; see system log")
            self.eject_job = None
            return True
        return False

    def draw_body(self, surface):
        text(surface, self.message, (P(6), self.H-P(60)), 11, T.HEAD, max_w=self.W-P(12))


class ProfileScreen(Screen):
    title = "AutoTest profile"

    def __init__(self, app, profile):
        self.pending_password=wifi_password(app,profile)
        self.pending_password_ssid=profile.get("wifi_ssid","")
        self.profile = copy.deepcopy(profile)
        self.profile["id"] = "custom-" + uuid.uuid4().hex[:10]
        if not profile.get("id","").startswith("custom-"):
            self.profile["name"] += " custom"
        else:
            self.profile["id"] = profile["id"]
        self.message = ("Temporary Wi-Fi test; password stays in RAM, never reports."
                        if "wifi_connect" in profile["checks"] else
                        "Built-in profiles are copied; originals stay available.")
        super().__init__(app)

    def build(self):
        self.list = self.add(ListView((P(6),self.hdr+P(6),self.W-P(12),self.H-self.hdr-P(80)), P(55),
                                      self.row, self.select, "Profile"))
        self.add(Button((P(6),self.H-P(42),self.W-P(12),P(36)), "Save profile", self.save, style="primary", font_size=15))
        self.refresh()

    def refresh(self):
        fields = [("name","Profile name"), ("speed","Minimum link speed (Mb/s; 0 = any)"),
                  ("subnet","Expected IPv4 subnet (blank = any)"), ("gateway","Expected gateway (blank = any)"),
                  ("dns_server","DNS server override (blank = link DNS)"), ("vlan","Expected VLAN (blank = any)"),
                  ("vlan_source","Check VLAN using"),
                  ("hostname","DNS / HTTPS hostname"), ("internal_hostname","Additional internal DNS name (optional)"),
                  ("tcp_port","TCP service port (HTTPS remains 443)"),
                  ("discovery_seconds","Switch discovery window (3–65 s)"), ("ping_count","Stability ping count (2–30)")]
        wifi_fields=[("wifi_ssid","Wi-Fi SSID (scan / choose)"),("wifi_security","Wi-Fi security"),
                     ("wifi_hidden","Hidden Wi-Fi network"),("wifi_password","Wi-Fi password (RAM only)")]
        fields = fields[:1]+wifi_fields+fields[1:] if "wifi_connect" in self.profile["checks"] else fields+wifi_fields
        values=dict(self.profile)
        values["wifi_password"]="Not required (open)" if self.profile.get("wifi_security")=="open" else (
            "Entered for this session" if self.pending_password and self.pending_password_ssid==self.profile.get("wifi_ssid") else "Not entered")
        values["wifi_security"]={"open":"Open network","wpa-psk":"WPA2 / WPA3 Personal","sae":"WPA3 Personal only"}.get(
            self.profile.get("wifi_security"),"Unsupported security")
        values["wifi_hidden"]="Hidden" if self.profile.get("wifi_hidden") else "Visible"
        values["vlan_source"]=A.VLAN_SOURCES.get(self.profile.get("vlan_source") or "advertised")
        self.list.set_items([dict(key=key, label=label, value=values.get(key,""), toggle=False) for key,label in fields] +
            [dict(key=key,label=A.LABELS[key],value="Enabled" if key in self.profile["checks"] else "Disabled",
                  toggle=True) for key in A.CHECKS])

    def row(self, surface, rect, item, pressed):
        pygame.draw.rect(surface,T.PANEL2 if pressed else T.PANEL,rect,border_radius=P(5))
        text(surface,item["label"],(rect.x+P(8),rect.y+P(5)),12,T.FG,True,max_w=rect.w-P(16))
        text(surface,str(item["value"]) or "not set",(rect.x+P(8),rect.y+P(29)),11,T.HEAD,max_w=rect.w-P(16))

    def select(self, item):
        key = item["key"]
        if key=="wifi_ssid":
            self.choose_wifi_ssid()
            return
        if key=="wifi_password":
            if self.profile.get("wifi_security")=="open":
                self.message="Open network selected; no password is required."
                return
            def entered(value):
                self.pending_password=value
                self.pending_password_ssid=self.profile.get("wifi_ssid")
                self.refresh()
            self.keyboard("Wi-Fi password (session only)",self.pending_password or "",
                          entered,allow_empty=True,secret=True)
            return
        if key=="vlan_source":
            def chosen_source(value):
                self.profile[key]=value
                self.refresh()
            self.app.push(ChoiceScreen(self.app,item["label"],
                [dict(label=label,value=value,detail=("Uses the native/PVID VLAN the switch advertises"
                      if value=="advertised" else "Uses 802.1Q tags seen on the wire; VLAN 1 matches untagged traffic"))
                 for value,label in A.VLAN_SOURCES.items()],chosen_source))
            return
        if key in ("wifi_security","wifi_hidden"):
            choices = ([dict(label=label,value=value) for label,value in
                        (("Open network","open"),("WPA2 / WPA3 Personal","wpa-psk"),("WPA3 Personal only","sae"))]
                       if key=="wifi_security" else [dict(label="Visible SSID",value=False),dict(label="Hidden SSID",value=True)])
            def chosen(value):
                self.profile[key]=value
                self.refresh()
            self.app.push(ChoiceScreen(self.app,item["label"],choices,chosen))
            return
        if item["toggle"]:
            if key in self.profile["checks"]:
                self.profile["checks"].remove(key)
            else:
                self.profile["checks"].append(key)
            self.refresh()
            if key=="wifi_connect" and key in self.profile["checks"]:
                self.list.offset=0
                self.message="Choose the Wi-Fi SSID, security and session password."
        else:
            def done(value):
                self.profile[key] = value.strip()
                self.refresh()
            self.keyboard(item["label"], str(self.profile.get(key,"")), done, allow_empty=True)

    def choose_wifi_ssid(self):
        adapters=[a for a in N.list_ifaces() if a.get("kind")=="wifi"]
        if not adapters:
            self.message="No Wi-Fi adapter found."
            return
        selected=self.cfg.get("autotest_interface")
        preferred=next((a for a in adapters if a["name"]==selected),None)
        def scan(iface):
            self.cfg.set("autotest_interface",iface)
            self.app.push(WifiSSIDScreen(self.app,iface,self.select_ssid))
        if preferred or len(adapters)==1:
            scan((preferred or adapters[0])["name"])
        else:
            self.app.push(ChoiceScreen(self.app,"Wi-Fi adapter",[
                dict(label=a["label"]+" · "+a["name"],detail=a.get("product",""),value=a["name"])
                for a in adapters],scan))

    def select_ssid(self,value):
        def chosen(ssid,security,hidden):
            if not 1<=len(ssid.encode("utf-8"))<=32:
                self.message="SSID must contain 1–32 bytes."
                return
            self.profile.update(wifi_ssid=ssid,wifi_security=security,wifi_hidden=hidden)
            self.pending_password=None
            self.pending_password_ssid=ssid
            if "wifi_connect" not in self.profile["checks"]:
                self.profile["checks"].insert(0,"wifi_connect")
            self.refresh()
            self.message="Temporary Wi-Fi test switches this adapter, then restores the previous connection."
        if value.get("manual"):
            self.keyboard("Wi-Fi SSID (manual / hidden)",self.profile.get("wifi_ssid",""),
                          lambda ssid:chosen(ssid,self.profile.get("wifi_security","wpa-psk"),True),allow_empty=True)
        else:
            chosen(value["ssid"],value["security"],False)

    def save(self):
        try:
            profile = A.validate_profile(self.profile)
            custom = [p for p in (self.cfg.get("autotest_profiles") or []) if p.get("id") != profile["id"]]
            custom.append(profile)
            self.cfg.set("autotest_profiles", custom, save=False)
            self.cfg.set("autotest_profile", profile["id"])
            if self.pending_password is not None and self.pending_password_ssid==profile.get("wifi_ssid"):
                remember_wifi_password(self.app,profile,self.pending_password)
            else:
                getattr(self.app,"autotest_wifi_credentials",{}).pop(profile["id"],None)
            self.pending_password=None
            self.app.pop()
        except ValueError as error:
            self.message = str(error)

    def draw_body(self, surface):
        text(surface,self.message,(P(6),self.H-P(66)),11,T.WARN,max_w=self.W-P(12))

    def on_exit(self):
        self.pending_password=None


class AutoTestResultsScreen(ResultViews, Screen):
    title = "AutoTest results"
    result_kind = "diagnostics"

    def __init__(self, app, iface, adapter, profile, metadata, destination, report=None, wifi_password=None):
        self.test_iface, self.adapter, self.profile = iface, adapter, profile
        self.metadata, self.destination = metadata, destination
        self.job = self.save_job = None
        self.idx = 0
        self.message = "Starting"
        self.retained_report = report
        self.wifi_password=wifi_password
        super().__init__(app)

    def build(self):
        self.action = self.add(Button((P(6),self.hdr+P(6),self.W-P(130),P(32)), "Stop AutoTest", self.act,
                                      style="stop",font_size=14))
        self.next_outlet_button = self.add(Button((self.W-P(118),self.hdr+P(6),P(112),P(32)),"Next outlet",
                                                 self.next_outlet,font_size=13))
        self.next_outlet_button.enabled = False
        self.log = self.add(LogView((P(6),self.hdr+P(64),self.W-P(12),self.H-self.hdr-P(86)),size=11))

    def worker(self, job):
        try:
            A.run(job, self.test_iface, self.adapter, self.profile, self.metadata,wifi_password=self.wifi_password)
        finally:
            self.wifi_password=None
        self.app.autotest_last_report = job.report
        self.persist(job, job.report, self.destination)

    @staticmethod
    def persist(job, report, destination):
        job.phase = "Saving report"
        try:
            job.saved_path = R.save_to_destination(report, destination)
            job.save_message = "Saved JSON + offline reader"
        except (OSError, ValueError) as error:
            job.save_message = "Save failed: " + str(error)
        job.emit(job.save_message, T.GOOD if hasattr(job,"saved_path") else T.WARN)

    def on_enter(self):
        if len(self.app.stack)>1 and not isinstance(self.app.stack[-2],AutoTestScreen):
            self.next_outlet_button.label = "Back"
        if self.retained_report:
            report = self.retained_report
            rows = [dict(title=c["name"], value=str(c["value"]), detail=c.get("detail",""),
                         expected=c.get("expected"),evidence=c.get("evidence",""),
                         colour=T.GOOD if c["status"] == "pass" else A.COLOURS.get(c["status"],T.WARN))
                    for c in report["checks"]]
            lines = [(c["name"]+": "+str(c["value"])+"\n"+c.get("detail","")+"\n"+c.get("evidence",""),T.FG)
                     for c in report["checks"]]
            self.job = SimpleNamespace(report=report, results=rows, lines=lines, running=False,
                                       phase="Complete", save_message="Retained report · Save / copy to export")
        else:
            self.job = N.ThreadJob(self.worker)
            self.track_job(self.job)

    def track_job(self, job):
        self.app.autotest_jobs = [j for j in getattr(self.app,"autotest_jobs",[]) if j.running] + [job]

    @classmethod
    def from_report(cls, app, report):
        metadata = {k: report.get(k,"") for k in ("site","outlet","notes","technician")}
        return cls(app, report["adapter"]["name"], report["adapter"],
                   report.get("profile_settings",{}), metadata,
                   app.cfg.get("autotest_storage") or dict(kind="local"), report=report)

    def act(self):
        if self.job and self.job.running:
            self.job.stop()
        elif self.job and hasattr(self.job,"report") and not (self.save_job and self.save_job.running):
            choices = storage_choices()
            def selected(destination):
                self.destination = destination
                self.cfg.set("autotest_storage", destination)
                self.save_job = N.ThreadJob(self.persist, self.job.report, destination)
                self.track_job(self.save_job)
                self.app.dirty = True
            self.app.push(ChoiceScreen(self.app,"Save report again",choices,selected))

    def update(self):
        if not self.job:
            return False
        changed = False
        for line, colour in self.job.lines[self.idx:]:
            self.log.append(line, colour)
            changed = True
        self.idx = len(self.job.lines)
        source = self.save_job or self.job
        self.next_outlet_button.enabled = not source.running
        message = getattr(source,"phase","Running") if source.running else getattr(source,"save_message","Report unavailable")
        report = getattr(self.job,"report",None)
        if not self.job.running and report and report.get("status") != "cancelled" and report.get("checks"):
            message = "Result: " + A.status_label(report) + " · " + message
        if not source.running and hasattr(self.job,"report"):
            self.app.autotest_last_report = self.job.report
            self.action.label, self.action.style = "Save / copy report", "primary"
        if message != self.message:
            self.message = message
            changed = True
        return changed

    def next_outlet(self):
        if self.job and self.job.running or self.save_job and self.save_job.running:
            return
        self.app.pop()
        if self.app.stack and isinstance(self.app.stack[-1],AutoTestScreen):
            self.cfg.set("autotest_outlet","",save=False)
            self.cfg.set("autotest_notes","")
            self.app.stack[-1].edit_outlet()

    def on_exit(self):
        if self.job and self.job.running:
            self.job.stop()

    def draw_body(self, surface):
        text(surface,self.metadata["site"]+" · "+self.test_iface,(P(6),self.hdr+P(43)),11,T.HEAD,max_w=self.W-P(12))
        text(surface,self.message,(P(6),self.H-P(19)),11,T.HEAD,max_w=self.W-P(12))


class ReportLibraryScreen(ChoiceScreen):
    def __init__(self, app):
        library = {}
        for root in (R.LOCAL_ROOT, Path.home()/".local/share/netmon/report-library"):
            try:
                reports, _ = R.load_reports(root)
                library.update({r["id"]: r for r in reports})
            except (OSError, ValueError):
                continue
        reports = sorted(library.values(),key=lambda r:r["started_at"],reverse=True)
        choices = [dict(label=r["site"]+" · "+(r["outlet"] or "Unlabelled"),
                        detail=A.status_label(r)+" · "+r["started_at"],
                        value=r) for r in reports]
        super().__init__(app, "Saved reports", choices, None)

    def select(self, item):
        self.app.push(AutoTestResultsScreen.from_report(self.app, item["value"]))


class WifiSSIDScreen(ChoiceScreen):
    def __init__(self,app,iface,on_select):
        self.iface,self.job,self.loaded=iface,None,False
        manual=dict(label="Enter SSID manually / hidden",detail="Scanning "+iface+"…",
                    value=dict(manual=True))
        super().__init__(app,"Choose Wi-Fi SSID",[manual],on_select)

    def on_enter(self):
        def scan(job):
            job.networks,job.error=W.scan(self.iface)
        self.job=N.ThreadJob(scan)

    def update(self):
        if not self.job or self.job.running or self.loaded:
            return False
        self.loaded=True
        networks={}
        for ap in getattr(self.job,"networks",[]):
            ssid=ap.get("ssid")
            if ssid and (ssid not in networks or (ap.get("signal") or -1000)>(networks[ssid].get("signal") or -1000)):
                networks[ssid]=ap
        choices=[dict(label="Enter SSID manually / hidden",detail=getattr(self.job,"error",None) or
                      self.iface+" · select a visible network",value=dict(manual=True))]
        for ssid,ap in sorted(networks.items()):
            security=ap.get("security","")
            mode="open" if security=="Open" else "sae" if security=="WPA3" else (
                "unsupported" if security.endswith("-Ent") or security in ("WEP","OWE") else "wpa-psk")
            choices.append(dict(label=ssid,detail=f"{ap.get('signal','?')} dBm · {security}",
                                value=dict(ssid=ssid,security=mode)))
        self.choices=choices
        self.list.set_items(choices)
        return True

    def on_exit(self):
        if self.job and self.job.running:
            self.job.stop()


def scan_usb_profiles(job):
    """Thread worker: read PiNetMon/profiles/*.json from every USB drive."""
    job.found, job.warnings = [], []
    for part in C.usb_partitions():
        if job.cancel:
            return
        if part.get("fstype") not in ("vfat", "exfat", "ntfs", "ext2", "ext3", "ext4"):
            continue
        try:
            with R.usb_volume(part) as root:
                found, warnings = A.usb_profiles(root)
        except (OSError, ValueError) as error:
            job.warnings.append(C.drive_label(part) + ": " + str(error))
            continue
        job.found += [(C.drive_label(part), name, profile) for name, profile in found]
        job.warnings += [C.drive_label(part) + " · " + w for w in warnings]


class ProfileImportScreen(ChoiceScreen):
    """AutoTest → Test profile → Import from USB: copy a creator-made profile into the library."""

    def __init__(self, app, on_done):
        self.job, self.loaded, self.on_done = None, False, on_done
        waiting = dict(label="Looking for profiles…", detail="Reading PiNetMon/profiles on USB drives", value=None)
        super().__init__(app, "Import profile from USB", [waiting], None)

    def on_enter(self):
        self.job = N.ThreadJob(scan_usb_profiles)

    def update(self):
        if not self.job or self.job.running or self.loaded:
            return False
        self.loaded = True
        existing = {p["id"] for p in A.profiles(self.cfg)}
        choices = []
        for drive, name, profile in getattr(self.job, "found", []):
            note = "replaces the copy on this unit" if profile["id"] in existing else "new"
            choices.append(dict(label=profile["name"],
                                detail=f"{drive} · {len(profile['checks'])} checks · {note}",
                                value=profile))
        if not choices:
            error = (self.job.lines[-1][0] if self.job.lines else "")
            warnings = getattr(self.job, "warnings", [])
            choices.append(dict(label="No profiles found",
                                detail=error or (warnings[0] if warnings else
                                "Save profiles to PiNetMon/profiles on a USB drive (Device → Make USB ready)"),
                                value=None))
        elif getattr(self.job, "warnings", []):
            choices.append(dict(label=f"{len(self.job.warnings)} file(s) skipped", detail=self.job.warnings[0], value=None))
        self.choices = choices
        self.list.set_items(choices)
        return True

    def select(self, item):
        profile = item["value"]
        if not profile:
            return
        try:
            replaced = A.import_profile(self.cfg, profile)
        except ValueError as error:
            self.on_done("Import failed: " + str(error))
        else:
            self.on_done(("Updated" if replaced else "Imported") + f" '{profile['name']}' and selected it.")
        self.app.pop()

    def on_exit(self):
        if self.job and self.job.running:
            self.job.stop()
