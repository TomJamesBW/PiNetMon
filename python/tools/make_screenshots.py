"""Render documentation screenshots of every PiNetMon screen with generic sample data.

    python3 python/tools/make_screenshots.py docs/screenshots

No network access or hardware is used: each screen is given realistic, made-up results.
"""
import os
import argparse
import struct
import socket
import sys
import threading
import time

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NETMON_CONFIG"] = "/tmp/netmon-docs.json"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
if os.path.exists("/tmp/netmon-docs.json"):
    os.remove("/tmp/netmon-docs.json")

import logging
logging.getLogger("scapy").setLevel(logging.ERROR)
import pygame
pygame.font.init()

from netmon import netutil as N
from netmon import __version__, theme as T

parser = argparse.ArgumentParser(description="Render synthetic PiNetMon screenshots")
parser.add_argument("output", nargs="?", default=os.path.join(ROOT, "..", "docs", "screenshots"))
parser.add_argument("--size", choices=("320x480", "480x320", "640x480"), default="480x320")
options = parser.parse_args()
OUT = options.output
PREVIEW_SIZE = tuple(int(v) for v in options.size.split("x"))
os.makedirs(OUT, exist_ok=True)
POCKET = PREVIEW_SIZE == (640, 480)
from netmon import device as DEV
if POCKET:
    # PocketTerm35: native 640 x 480 panel, interface drawn at its scale.
    DEV.set_current("pocketterm35")
    T.set_ui_scale(DEV.current().ui_scale(PREVIEW_SIZE))

# ----------------------------------------------------------------------------- fake system
IFS = [{"name": "eth0", "kind": "ethernet", "bus": "onboard", "driver": "bcmgenet", "product": "", "label": "Onboard Ethernet"},
       {"name": "eth1", "kind": "ethernet", "bus": "usb", "driver": "r8152", "product": "Realtek USB 10/100/1000 LAN", "label": "USB Ethernet"},
       {"name": "wlan0", "kind": "wifi", "bus": "onboard", "driver": "brcmfmac", "product": "", "label": "Onboard Wi-Fi"},
       {"name": "wlan1", "kind": "wifi", "bus": "usb", "driver": "mt7921u", "product": "USB Wi-Fi 6E adapter", "label": "USB Wi-Fi"}]
LINK = {"eth0": dict(exists=True, carrier=True, oper="up", speed=1000, duplex="full", mac="b8:27:eb:4a:10:37", mtu="1500", wireless=False),
        "eth1": dict(exists=True, carrier=False, oper="down", speed=None, duplex="", mac="00:e0:4c:68:12:01", mtu="1500", wireless=False),
        "wlan0": dict(exists=True, carrier=False, oper="down", speed=None, duplex="", mac="b8:27:eb:4a:10:38", mtu="1500", wireless=True),
        "wlan1": dict(exists=True, carrier=True, oper="up", speed=None, duplex="", mac="00:0a:f5:61:20:44", mtu="1500", wireless=True)}
IPS = {"eth0": "192.168.10.37/24", "wlan1": "192.168.50.23/24"}
N.list_ifaces = lambda *a: IFS
N.link_info = lambda i: LINK.get(i, {"exists": False})
N.ipv4_cidr = lambda i: IPS.get(i, "")
N.pick_auto = lambda *a: "eth0"
N.gateway_for = lambda i: "192.168.10.1"
N.default_gateway = lambda i=None: "192.168.10.1"
N.dns_servers = lambda i=None: ["192.168.10.5", "192.168.10.6"]
N.iface_details = lambda i: {d["name"]: d for d in IFS}.get(i, IFS[0])
N.is_wireless = lambda i: i.startswith("wl")
N.oui_vendor = lambda m: {"00:1b:54": "Cisco Systems, Inc", "00:26:73": "RICOH COMPANY,LTD.",
                          "b8:27:eb": "Raspberry Pi Foundation", "3c:84:6a": "TP-LINK TECHNOLOGIES CO.,LTD.",
                          "f4:8e:38": "Dell Inc.", "00:11:32": "Synology Incorporated",
                          "a4:c3:f0": "Intel Corporate", "dc:0d:30": "Shenzhen Feasycom"}.get((m or "").lower()[:8], "")

from netmon.config import Config
from netmon.display import HeadlessDisplay
from netmon.app import App

App._status_loop = lambda self: None
cfg = Config()
cfg.data.update({"interface": "auto", "device_name": "Field Kit 01", "calibration": [1, 0, 0, 0, 1, 0]})
STATUS = {"iface": "eth0", "auto": True, "exists": True, "up": True, "speed": 100, "duplex": "full",
          "wireless": False, "ip": "192.168.10.37/24"}
if POCKET:
    STATUS["supply"] = {"now": False, "seen": False, "source": "rpi_volt"}


def new_app(size=None):
    size = size or PREVIEW_SIZE
    cfg.set("rotation", "portrait" if size[1]>size[0] else "landscape", save=False)
    app = App(cfg, HeadlessDisplay(size))
    app.status = dict(STATUS)
    app.refresh_status = lambda: None
    app.check_idle = lambda: None
    return app


SHOTS = []
RAW_SEEN = set()       # RAW images already written, so identical ones are not saved twice



def make_demo_pcap(path):
    """A few thousand packets of ordinary office traffic, generic addresses only."""
    from scapy.all import Ether, IP, UDP, TCP, ICMP, ARP, DNS, DNSQR, Dot1Q, Raw, wrpcap
    import random
    random.seed(7)
    pi, gw, dns, nas, mfp = "192.168.10.51", "192.168.10.1", "192.168.10.5", "192.168.10.20", "192.168.10.30"
    mac = {pi: "b8:27:eb:12:34:56", gw: "00:1b:54:aa:bb:01", dns: "00:15:5d:01:02:05",
           nas: "00:11:32:aa:01:02", mfp: "00:26:73:10:20:30", "192.168.10.60": "f4:8e:38:12:34:99"}
    pk, t = [], 1764238500.0
    def add(p):
        nonlocal t
        t += random.uniform(0.001, 0.03); p.time = t; pk.append(p)
    names = ["intranet.corp.example", "mail.corp.example", "files.corp.example", "update.example.net",
             "cdn.example.com", "time.example.org"]
    for i in range(140):
        q = random.choice(names); sp = 50000 + i
        add(Ether(src=mac[pi], dst=mac[dns]) / IP(src=pi, dst=dns) / UDP(sport=sp, dport=53) / DNS(rd=1, qd=DNSQR(qname=q)))
        add(Ether(src=mac[dns], dst=mac[pi]) / IP(src=dns, dst=pi) / UDP(sport=53, dport=sp) / DNS(qr=1, qd=DNSQR(qname=q)))
    for i in range(900):
        add(Ether(src=mac[gw], dst=mac[pi]) / IP(src="198.51.100.20", dst=pi) / TCP(sport=443, dport=51522, flags="A") / Raw(b"x" * 1400))
        if i % 3 == 0:
            add(Ether(src=mac[pi], dst=mac[gw]) / IP(src=pi, dst="198.51.100.20") / TCP(sport=51522, dport=443, flags="A"))
    for i in range(500):
        add(Ether(src=mac["192.168.10.60"], dst=mac[nas]) / IP(src="192.168.10.60", dst=nas) / TCP(sport=49700, dport=445, flags="PA") / Raw(b"s" * 900))
        add(Ether(src=mac[nas], dst=mac["192.168.10.60"]) / IP(src=nas, dst="192.168.10.60") / TCP(sport=445, dport=49700, flags="A"))
    for i in range(60):
        add(Ether(src=mac[pi], dst=mac[mfp]) / IP(src=pi, dst=mfp) / TCP(sport=40000 + i, dport=9100, flags="S"))
        add(Ether(src=mac[mfp], dst=mac[pi]) / IP(src=mfp, dst=pi) / TCP(sport=9100, dport=40000 + i, flags="SA"))
    for i in range(20):
        add(Ether(src=mac[pi], dst=mac[gw]) / IP(src=pi, dst=gw) / ICMP(type=8, id=41, seq=i))
        add(Ether(src=mac[gw], dst=mac[pi]) / IP(src=gw, dst=pi) / ICMP(type=0, id=41, seq=i))
    for i in range(80):
        add(Ether(src=mac[pi], dst="ff:ff:ff:ff:ff:ff") / ARP(psrc=pi, pdst=f"192.168.10.{i + 100}"))
        add(Ether(src="00:0c:29:%02x:00:01" % i, dst="01:00:5e:00:00:fb") / IP(src=f"192.168.10.{40 + i % 20}", dst="224.0.0.251") / UDP(sport=5353, dport=5353) / Raw(b"m" * 90))
    for i in range(40):
        add(Ether(src=mac[gw], dst="ff:ff:ff:ff:ff:ff") / Dot1Q(vlan=20) / IP(src="192.168.20.1", dst="192.168.20.255") / UDP(sport=137, dport=137) / Raw(b"n" * 50))
    wrpcap(path, pk)


def pixels(surface):
    return (getattr(pygame.image, "tobytes", None) or pygame.image.tostring)(surface, "RGB")


def snap(app, name, title, raw_view=True):
    app.stack[-1].update()
    screen = app.stack[-1]
    if hasattr(screen, "refresh_result_views"):
        screen.refresh_result_views()
    app.render()
    pygame.image.save(app.display.frame, os.path.join(OUT, name + ".png"))
    SHOTS.append((name, title))
    print("  ", name)
    if raw_view and hasattr(screen, "toggle_result_view"):
        normal = pixels(app.display.frame)
        original = screen.raw_view
        screen.raw_view = True
        screen._apply_result_view()
        screen.refresh_result_views()
        app.render()
        raw = pixels(app.display.frame)
        # Screens without a separate RAW view, and later result pages (RAW shows all of it),
        # would only repeat an image that is already there.
        if raw != normal and raw not in RAW_SEEN:
            RAW_SEEN.add(raw)
            pygame.image.save(app.display.frame, os.path.join(OUT, name + "-raw.png"))
        screen.raw_view = original
        screen._apply_result_view()


def tick(app, secs=0.2):
    end = time.time() + secs
    while time.time() < end:
        app.step(0.02)


# ----------------------------------------------------------------------------- screens
from netmon.screens.menu import MenuScreen
from netmon.screens.portinfo import PortInfoScreen
from netmon.screens.ping import PingScreen
from netmon.screens.trace import TraceScreen
from netmon.screens import dns as DNS
from netmon.screens.speed import SpeedScreen
from netmon.screens.netscan import NetScanScreen, HostScreen
from netmon.screens.portscan import PortScanScreen
from netmon.screens.dhcp import DhcpScreen
from netmon.screens.capture import CaptureScreen
from netmon.screens.wol import WolScreen
from netmon.screens.wifi import WifiScreen, WifiNetworkScreen, ChannelScreen
from netmon.screens.bluetooth import BluetoothScreen, BtDeviceScreen
from netmon.screens.interfaces import InterfaceScreen
from netmon.screens.ipconfig import IpConfigScreen
from netmon.screens.settings import SettingsScreen, SystemScreen
from netmon.screens.keyboard import KeyboardScreen
from netmon.screens.calibrate import CalibrateScreen
from netmon.screens.screensaver import ScreensaverScreen
from netmon.screens.autotest import AutoTestScreen, AutoTestResultsScreen, ProfileScreen
from netmon.tools import portinfo as PI, speedtest as ST, wifi as WF, bluetooth as BT
from netmon.tools import capture as CAP, ipconfig as IPC


def port_info_scan():
    from scapy.all import Ether, Dot3, LLC, SNAP, STP, raw
    from scapy.contrib.lldp import (LLDPDUChassisID, LLDPDUPortID, LLDPDUTimeToLive, LLDPDUPortDescription,
                                    LLDPDUSystemName, LLDPDUSystemDescription, LLDPDUSystemCapabilities,
                                    LLDPDUManagementAddress, LLDPDUGenericOrganisationSpecific, LLDPDUEndOfLLDPDU)
    from scapy.contrib.cdp import (CDPv2_HDR, CDPMsgDeviceID, CDPMsgPortID, CDPMsgPlatform, CDPMsgSoftwareVersion,
                                   CDPMsgNativeVLAN, CDPMsgDuplex, CDPMsgVoIPVLANReply, CDPMsgAddr,
                                   CDPAddrRecordIPv4, CDPMsgCapabilities, CDPMsgPower)
    from netmon.tools.discovery import Sniffer
    SW = "00:1b:54:aa:bb:01"
    org = lambda o, s, d: LLDPDUGenericOrganisationSpecific(org_code=o, subtype=s, data=d)
    sn = Sniffer("eth0")
    sn.handle(raw(Ether(dst="01:80:c2:00:00:0e", src=SW, type=0x88cc) /
                  LLDPDUChassisID(subtype=4, id=SW) / LLDPDUPortID(subtype=5, id=b"Gi1/0/24") /
                  LLDPDUTimeToLive(ttl=120) / LLDPDUPortDescription(description=b"Floor 2 - Desk 14") /
                  LLDPDUSystemName(system_name=b"ACCESS-SW01") /
                  LLDPDUSystemDescription(description=b"Cisco IOS Software, C2960X") /
                  LLDPDUSystemCapabilities(mac_bridge_available=1, router_available=1, mac_bridge_enabled=1) /
                  LLDPDUManagementAddress(management_address_subtype=1, management_address=bytes([192, 168, 1, 2]),
                                          interface_numbering_subtype=2, interface_number=24) /
                  org(0x0080c2, 1, b"\x00\x0a") / org(0x0080c2, 3, b"\x00\x0a" + bytes([4]) + b"DATA") /
                  org(0x00120f, 1, b"\x03\x6c\x01\x00\x10") /
                  org(0x00120f, 2, bytes([0x0f, 0x01, 0x04, 0x51]) + (255).to_bytes(2, "big") + (154).to_bytes(2, "big")) /
                  org(0x0012bb, 2, bytes([1]) + ((1 << 22) | (20 << 9) | (5 << 6) | 46).to_bytes(3, "big")) /
                  LLDPDUEndOfLLDPDU()))
    sn.handle(raw(Dot3(dst="01:00:0c:cc:cc:cc", src=SW) / LLC(dsap=0xaa, ssap=0xaa, ctrl=3) /
                  SNAP(OUI=0x0c, code=0x2000) /
                  CDPv2_HDR(vers=2, ttl=180, msg=[CDPMsgDeviceID(val=b"ACCESS-SW01.corp.example"),
                                                  CDPMsgAddr(naddr=1, addr=[CDPAddrRecordIPv4(addr="192.168.1.2")]),
                                                  CDPMsgPortID(iface=b"GigabitEthernet1/0/24"), CDPMsgCapabilities(cap=0x28),
                                                  CDPMsgSoftwareVersion(val=b"Cisco IOS Software, C2960X Software\nVersion 15.2(7)E8"),
                                                  CDPMsgPlatform(val=b"cisco WS-C2960X-48FPD-L"), CDPMsgNativeVLAN(vlan=10),
                                                  CDPMsgDuplex(duplex=1), CDPMsgVoIPVLANReply(status=1, vlan=20),
                                                  CDPMsgPower(power=15400)])))
    sn.handle(raw(Dot3(dst="01:80:c2:00:00:00", src=SW) / LLC(dsap=0x42, ssap=0x42, ctrl=3) /
                  STP(version=2, bpdutype=2, bpduflags=0x3c, rootid=24576 + 10, rootmac="00:1b:54:00:00:01",
                      pathcost=4, bridgeid=32768 + 10, bridgemac=SW, portid=0x8018)))
    sn.frames, sn.untagged = 2412, 2364
    sn.vlans = {20:45,30:3}
    sn.macs = {bytes([i]) * 6 for i in range(37)}

    class Scan(PI.PortScan):
        live = True
        def start(self): pass
        @property
        def running(self): return self.live
    sc = Scan("eth0", 65)
    sc.sniffer = sn
    sn.started = time.time() - 23
    sc.sections = {"Link": [("Interface", "eth0"), ("Type", "Onboard Ethernet"), ("Speed", "100Mb/s"),
                            ("Duplex", "Full"), ("Auto-negotiation", "on"),
                            ("Link partner advertised link modes", "10baseT/Half 10baseT/Full 100baseT/Half 100baseT/Full")],
                   "Counters": [("RX / TX errors", "0 / 0"), ("CRC / frame err", "0 / 0"), ("Link flaps", "1")],
                   "IP": [("IPv4", "192.168.10.37/24 (dynamic)"), ("Gateway", "192.168.10.1"),
                          ("Gateway MAC", "00:1b:54:aa:bb:fe (Cisco Systems, Inc)"), ("DNS servers", "192.168.10.5, 192.168.10.6")],
                   "DHCP": [("DHCP server", "192.168.10.5"), ("Lease time", "86400s (24.0 h)"), ("Domain", "corp.example")]}
    return sc


def heatmap_shots(app):
    """Wi-Fi heat map: setup, a grid survey in progress and a numbered-point survey."""
    from netmon.screens import heatmap as HS
    from netmon.tools import heatmap as HMT
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import make_heatmap_example as EX
    HMT.load_autosave = lambda path=None: None
    HS.W.wireless_ifaces = lambda: ["wlan0", "wlan1"]
    HS.W.adapter_identity = lambda iface: dict(
        iface=iface, mac="00:c0:ca:b3:21:7e", label="USB Wi-Fi", bus="usb", driver="mt7921u",
        product="MediaTek MT7921AU", std="Wi-Fi 6E", bands="2.4/5/6 GHz", country="GB",
        channels={"5 GHz": {"enabled": [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116,
                                        120, 124, 128, 132, 136, 140, 144, 149, 153, 157, 161, 165],
                            "disabled": []}})
    cfg.data.update(survey_name="Example office, first floor", survey_grid="4x6",
                    survey_order="snake", survey_samples=3,
                    survey_storage=dict(kind="usb", label="USB-STICK", path="/dev/sda1"))
    setup = HS.HeatmapSetupScreen(app, "wlan0"); app.push(setup)
    snap(app, "48-heatmap-setup", "Wi-Fi heat map: survey setup"); app.pop()
    survey = EX.build_survey(grid=True)
    survey["points"] = [p for p in survey["points"] if p["n"] <= 14]
    grid = HS.SurveyScreen(app, survey, "wlan0")
    grid.shown = "OfficeNet"
    grid.target = HMT.next_cell(survey, survey["points"][-1]["cell"])
    grid.message = ("C4 saved · 6 networks · -59 dBm", T.GOOD)
    grid.refresh(); app.push(grid)
    snap(app, "49-heatmap-survey-grid", "Wi-Fi heat map: grid survey in progress"); app.pop()
    numbered = EX.build_survey(grid=False)
    numbered["points"] = numbered["points"][:9]
    pts = HS.SurveyScreen(app, numbered, "wlan0")
    pts.shown = "OfficeNet"; pts.saved_points = 9
    pts.message = ("Saved to USB with heatmap.html. Eject before removing.", T.GOOD)
    pts.refresh(); app.push(pts)
    snap(app, "50-heatmap-survey-points", "Wi-Fi heat map: numbered points"); app.pop()
    cfg.data.update(survey_storage=dict(kind="local"))


def usb_and_share_shots(app):
    """Profile import, Make USB ready and Host SMB with fake drives: nothing is erased or shared."""
    from unittest.mock import patch
    from netmon.screens import autotest as AS
    from netmon.screens.usbprep import UsbPrepScreen
    from netmon.screens.smbshare import SmbShareScreen
    from netmon.tools import autotest as A, usbprep as U, smbshare as S
    gb = 1024 ** 3
    imported = [("PiNetMonUSB", "a.json", dict(A.PROFILES[1], id="custom-5e2a91c0d4", name="Kent office · floor 2")),
                ("PiNetMonUSB", "b.json", dict(A.PROFILES[0], id="custom-77b10f3e2a", name="Warehouse dock doors")),
                ("PiNetMonUSB", "c.json", dict(A.PROFILES[2], id="custom-0c4d8e1f9b", name="Guest Wi-Fi check",
                                               wifi_ssid="Example Guest"))]
    def found(job):
        job.found, job.warnings = imported, []
    with patch.object(AS, "scan_usb_profiles", side_effect=found):
        screen = AS.ProfileImportScreen(app, lambda message: None)
        app.push(screen)
        for _ in range(100):
            if screen.update():
                break
            time.sleep(.01)
        snap(app, "54-autotest-import", "AutoTest: import a profile from USB"); app.pop()

    disks = U.usb_disks({"blockdevices": [
        {"name": "sda", "path": "/dev/sda", "tran": "usb", "rm": True, "type": "disk", "size": 32 * gb,
         "vendor": "SanDisk", "model": "Ultra Fit", "children": [
             {"name": "sda1", "path": "/dev/sda1", "label": "OLDSTICK", "fstype": "vfat"}]},
        {"name": "sdb", "path": "/dev/sdb", "tran": "usb", "rm": True, "type": "disk", "size": 64 * gb,
         "vendor": "Kingston", "model": "DataTraveler", "children": []}]})
    with patch.object(U, "usb_disks", return_value=disks), \
            patch.object(U, "filesystem", return_value=("exfat", U.LABEL_EXFAT)):
        screen = UsbPrepScreen(app)
        app.push(screen)
        screen.pick(disks[0])
        for line, colour in [("── SanDisk Ultra Fit · /dev/sda · 11:20 ──", T.HEAD), ("• Unmount /media/netmon-usb", T.FG),
                             ("• Erase old partitions", T.FG), ("• Create partition table", T.FG),
                             ("• Format exFAT · label PiNetMonUSB", T.FG), ("• Mount", T.FG),
                             ("• Copy readers, Profile Creator and folders", T.FG),
                             ("✓ PiNetMonUSB is ready. Safe to remove.", T.GOOD)]:
            screen.log.append(line, colour)
        screen.message = ("Ready: safe to remove", T.GOOD)
        snap(app, "55-make-usb-ready", "Device: Make USB ready"); app.pop()

    drive = {"path": "/dev/sda1", "label": "PiNetMonUSB", "fstype": "exfat", "size": 32 * gb, "mountpoint": None}
    cfg.set("smb_user", "fieldtech", save=False)
    cfg.set("smb_min_protocol", "SMB3_00", save=False)
    app.smb_password = "documentation-only"
    state = dict(drive="/dev/sda1", label="PiNetMonUSB", user="fieldtech", protocol="SMB3_00",
                 share="Share", started_at="2026-12-03 11:24")
    with patch.object(S, "prepared_drives", return_value=[drive]), patch.object(S, "status", return_value={}), \
            patch.object(S, "addresses", return_value=[("eth0", "192.168.10.37")]):
        screen = SmbShareScreen(app)
        app.push(screen)
        snap(app, "56-host-smb-setup", "Device: Host SMB setup"); app.pop()
    with patch.object(S, "prepared_drives", return_value=[drive]), patch.object(S, "status", return_value=state), \
            patch.object(S, "addresses", return_value=[("eth0", "192.168.10.37"), ("wlan1", "192.168.50.23")]):
        screen = SmbShareScreen(app)
        app.push(screen)
        snap(app, "57-host-smb-on", "Device: Host SMB sharing"); app.pop()
    app.smb_password = None


def pocket_extras():
    """PocketTerm35 only: D-pad focus ring and the low-power header marker."""
    app = new_app()
    menu = MenuScreen(app); app.push(menu)
    app.focus.visible = True
    for key in ("right", "down"):
        app.focus.move(key)
    snap(app, "45-dpad-focus", "D-pad focus on the main menu")
    app.focus.visible = False
    app.status["supply"] = {"now": True, "seen": True, "source": "rpi_volt"}
    snap(app, "46-low-power", "Low power marker (under-voltage)")
    st = SettingsScreen(app); app.push(st)
    snap(app, "47-settings-low-power", "Settings: Battery reports low power")


def main():
    print("rendering to", OUT)
    app = new_app()

    # Lifecycle previews in this run's own layout (the portrait set lives in portrait/).
    from netmon.splash import render_splash
    SIZES = [(PREVIEW_SIZE, "pocketterm35" if POCKET else
              "portrait" if PREVIEW_SIZE[1] > PREVIEW_SIZE[0] else "landscape")]
    for state, name in [("boot", "boot"), ("restart", "restarting"),
                        ("stopping", "stopping"), ("safe", "shutdown")]:
        for size, orientation in SIZES:
            surface = pygame.Surface(size)
            render_splash(surface, state)
            filename=f"00-{name}-{orientation}"
            pygame.image.save(surface, os.path.join(OUT, filename + ".png"))
            SHOTS.append((filename,state + " screen preview"))

    for size, orientation in SIZES:
        surface = pygame.Surface(size)
        render_splash(surface, device_name=cfg.get("device_name"))
        filename = f"00-boot-named-{orientation}"
        pygame.image.save(surface, os.path.join(OUT, filename + ".png"))
        SHOTS.append((filename, "Boot screen with an optional device name"))

    menu=MenuScreen(app);app.push(menu)
    # File names predate the Cloud tab, so each tab keeps its own name rather than its position.
    files = {'Link': '01-menu', 'Tests': '01b-menu-tests', 'Discover': '01c-menu-discover',
             'Device': '01d-menu-device', 'Cloud': '01e-menu-cloud'}
    for i, (name, *_rest) in enumerate(menu.pages):
        menu.select_tab(i)
        snap(app, files[name], f'Main menu: {name.lower()}')

    # AutoTest uses retained synthetic results: never starts probes or mounts storage.
    from netmon import reports as REPORTS
    from netmon.tools.autotest import PROFILES
    from types import SimpleNamespace
    cfg.data.update(autotest_site="Example Office",autotest_outlet="Floor 2 / Desk 24",
                    autotest_technician="Example technician",autotest_profile="office")
    auto=AutoTestScreen(app);app.push(auto);snap(app,"41-autotest-setup","AutoTest: job setup");app.pop()
    report=REPORTS.new_report("Example Office","Floor 2 / Desk 24","Field Kit 01",
                             dict(name="eth0",label="Onboard Ethernet"),"Office network",
                             notes="Simulated documentation example")
    report.update(status="pass",clock_synchronised=True,duration_seconds=42)
    report["checks"]=[
        dict(name="Link",status="pass",value="1000 Mb/s · full",detail="eth0"),
        dict(name="Advertised VLAN",status="pass",value=10,detail="Observed LLDP native/PVID"),
        dict(name="Tagged VLANs observed",status="pass",value="20, 30",detail="Passive 802.1Q traffic; independent of CDP"),
        dict(name="Gateway",status="pass",value="2/2 replies",detail="0% loss"),
        dict(name="DNS / HTTPS",status="pass",value="Resolved · HTTP 200",detail="Bound to eth0; certificate verified")]
    auto_results=AutoTestResultsScreen.from_report(app,report)
    app.push(auto_results);snap(app,"42-autotest-results","AutoTest: results and report");app.pop()
    profile=ProfileScreen(app,PROFILES[1]);app.push(profile);snap(app,"43-autotest-profile","AutoTest: editable profile");app.pop()
    wifi_profile=ProfileScreen(app,dict(PROFILES[2],wifi_ssid="Example Office Wi-Fi"))
    wifi_profile.list.offset=55
    app.push(wifi_profile);snap(app,"44-autotest-wifi","AutoTest: SSID and session password");app.pop()
    usb_and_share_shots(app)
    menu.select_tab(0)

    # Port Info
    sc = port_info_scan()
    scr = PortInfoScreen(app)
    scr.on_enter = lambda: None
    scr.scan = sc
    app.push(scr); snap(app, "02-port-info", "Port Info: listening")
    # Paging and full-text overlays use an explicitly fictional long switch name.
    scr.result_graph.turn(1);snap(app,"38-result-page","Result cards: next page",raw_view=False)   # RAW is page 1 again
    scr.result_graph.turn(-1)
    original_summary=sc.summary
    def long_summary():
        result=original_summary();result['name']='ACCESS-SWITCH-SECOND-FLOOR-CABINET-02';return result
    sc.summary=long_summary
    scr.refresh_result_views();app.render()
    hit=next(((r,v) for r,v in app.overflow_regions if 'ACCESS-SWITCH-' in v),None)
    if hit:
        x,y=hit[0].center
        app.handle(('down',x,y,x,y));app.handle(('up',x,y,x,y))
        snap(app,"39-full-text-popup","Full text popup")
        app.popup.dismiss()
    scr.open_result(scr.result_graph.items[0]);snap(app,"40-result-detail","Result card: full details");app.pop()
    sc.summary=original_summary
    sc.live = False
    scr.seen = -1; scr.last_build = 0; scr.update()
    idx = next(i for i, (t, _) in enumerate(scr.log.wrapped) if "VLANs observed" in t)
    scr.toggle_result_view()
    scr.result_raw.top = max(0, idx - 1); scr.result_raw.follow = False
    snap(app, "03-port-info-detail", "Port Info: VLANs, spanning tree and link detail")
    app.pop()

    # Ping
    ps = PingScreen(app); app.push(ps); ps.set_target("192.168.10.1")
    rtts = [0.61, 0.58, 0.72, 0.55, 0.60, 1.42, 0.57, 0.59, None, 0.63, 0.56, 0.71, 0.58, 0.60, 0.62, 0.59]
    ps.log.clear(); ps.log.append("$ ping -n -O -W 2 -I eth0 192.168.10.1", T.DIM)
    for i, r in enumerate(rtts, 1):
        line = (f"64 bytes from 192.168.10.1: icmp_seq={i} ttl=255 time={r} ms" if r is not None
                else f"no answer yet for icmp_seq={i}")
        ps.on_line(line); ps.log.append(line, ps.color(line))
    ps.btn_go.label, ps.btn_go.style = "■ Stop", "stop"
    ps.job = SimpleNamespace(running=True, stop=lambda: None, lines=[])
    ps.update = lambda: False
    snap(app, "04-ping", "Ping")
    ps.toggle_result_view(); ps.toggle_result_view()
    app.render()
    pygame.image.save(app.display.frame, os.path.join(OUT, '04b-ping-chart.png'))
    SHOTS.append(('04b-ping-chart', 'Ping: full-screen chart'))
    ps.toggle_result_view()
    app.pop()

    # Traceroute
    ts = TraceScreen(app); app.push(ts); ts.set_target("1.1.1.1")
    ts.log.clear()
    hops = ["$ traceroute -w 2 -q 3 -m 30 -i eth0 -I -n 1.1.1.1",
            "traceroute to 1.1.1.1 (1.1.1.1), 30 hops max, 60 byte packets",
            " 1  192.168.10.1  0.612 ms  0.540 ms  0.531 ms",
            " 2  198.51.100.1  2.104 ms  2.087 ms  2.115 ms",
            " 3  203.0.113.9  6.912 ms  6.774 ms  6.821 ms",
            " 4  * * *",
            " 5  203.0.113.45  8.301 ms  8.255 ms  8.287 ms",
            " 6  1.1.1.1  8.912 ms  8.874 ms  8.901 ms"]
    for h in hops:
        ts.log.append(h, ts.color(h))
    ts.update = lambda: False
    snap(app, "05-traceroute", "Traceroute"); app.pop()

    # DNS: normal answer, then interception diagnosis
    mx_ok = (";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\n;; flags: qr rd ra; QUERY: 1, ANSWER: 2, AUTHORITY: 0, ADDITIONAL: 1\n\n"
             ";; ANSWER SECTION:\nexample.com.\t3600\tIN\tMX\t10 mx1.example.com.\nexample.com.\t3600\tIN\tMX\t20 mx2.example.com.\n\n"
             ";; Query time: 18 msec\n;; SERVER: 192.168.10.5#53(192.168.10.5) (UDP)\n")
    mx_empty = (";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 2\n;; flags: qr aa rd ra; QUERY: 1, ANSWER: 0, AUTHORITY: 1, ADDITIONAL: 1\n\n"
                ";; AUTHORITY SECTION:\nexample.com.\t3600\tIN\tSOA\tdc01.corp.example. hostmaster.corp.example. 812 900 600 86400 3600\n\n"
                ";; Query time: 1 msec\n;; SERVER: 192.168.10.5#53(192.168.10.5) (UDP)\n")
    state = {"dig": mx_ok}
    real_sh = N.sh
    N.sh = lambda cmd, timeout=8: (0, state["dig"]) if cmd[0] == "dig" else real_sh(cmd, timeout)
    N.have = lambda c: True
    pub = DNS.parse_doh({"Status": 0, "RD": True, "RA": True, "Answer": [
        {"name": "example.com.", "type": 15, "TTL": 3600, "data": "10 mx1.example.com."},
        {"name": "example.com.", "type": 15, "TTL": 3600, "data": "20 mx2.example.com."}]}, "1.1.1.1 DoH")
    DNS.doh_query = lambda name, typ, timeout=6: dict(pub, qtime=31)
    DNS.DnsScreen.intercepted = lambda self: True
    ds = DNS.DnsScreen(app); app.push(ds); ds.set_target("example.com")
    while ds.btn_type.label != "Type MX":
        ds.cycle_type()

    def query():
        ds.start()
        for _ in range(200):
            app.step(0.01)
            if ds.job and not ds.job.running and ds.idx == len(ds.job.lines):
                break
    query(); snap(app, "06-dns", "DNS Lookup")
    state["dig"] = mx_empty
    while ds.btn_srv.label != "Server: Compare all":
        ds.cycle_server()
    query(); ds.log.top = 0; ds.log.follow = False
    ds.update = lambda: False
    snap(app, "07-dns-compare", "DNS Lookup: Compare all, interception detected")
    N.sh = real_sh
    app.pop()

    # Speed test (Internet result) and LAN iperf3
    sp = SpeedScreen(app); app.push(sp)
    t = ST.SpeedTask(); t.phase = "done"; t.done = True; t.ping, t.jitter, t.down, t.up = 8.4, 0.9, 93.6, 91.8
    t.server = "Cloudflare LHR"
    t.public_ip, t.isp, t.place = "203.0.113.77", "Example Broadband Ltd (AS64500)", "Maidstone, GB"
    t.lines = [("Server: Cloudflare LHR  (GB)", T.HEAD), ("Public IP: 203.0.113.77", T.DIM),
               ("ISP: Example Broadband Ltd (AS64500)  ·  Maidstone, GB", T.DIM),
               ("Ping 8.4 ms  jitter 0.9 ms", None), ("Download 93.6 Mbps", T.GOOD), ("Upload 91.8 Mbps", T.GOOD)]
    sp.log.append("eth0 100 Mb/s full  (practical max ≈94 Mbps)", T.DIM)
    sp.task = t; sp.idx = 0; tick(app, 0.1)
    snap(app, "08-speed-internet", "Speed Test: Internet")
    sp.set_mode("lan"); cfg.set("iperf_server", "192.168.10.20"); sp.refresh_option()
    t2 = ST.SpeedTask(); t2.phase = "up"; t2.done = False; t2.ping, t2.jitter, t2.down = 0.42, 0.05, 94.1
    t2.live, t2.progress, t2.server = 93.8, 0.6, "192.168.10.20:5201"
    t2.lines = [("iperf3 server 192.168.10.20:5201", T.HEAD), ("Ping 0.42 ms (mdev 0.05)", None),
                ("Download (server→Pi) 94.1 Mbps", T.GOOD)]
    sp.task = t2; sp.idx = 0; sp.seen = -1; tick(app, 0.1)
    snap(app, "09-speed-lan", "Speed Test: LAN iperf3 in progress")
    t2.done = True; app.pop()

    # Network scan + host detail
    ns = NetScanScreen(app); app.push(ns)
    H = lambda ip, mac, vend, name, ports, **kw: dict(ip=ip, mac=mac, vendor=vend, names=kw.pop("names", {"dns": name} if name else {}),
                                                     ports=ports, rtt=kw.pop("rtt", 0.8), first=time.time(), name=name, **kw)
    hosts = [H("192.168.10.1", "00:1b:54:aa:bb:fe", "Cisco Systems, Inc", "gw.corp.example", [22, 53, 80, 443], is_gateway=True),
             H("192.168.10.5", "f4:8e:38:12:34:01", "Dell Inc.", "dc01.corp.example", [53, 445, 3389]),
             H("192.168.10.6", "f4:8e:38:12:34:02", "Dell Inc.", "dc02.corp.example", [53, 445, 3389]),
             H("192.168.10.20", "00:11:32:aa:01:02", "Synology Incorporated", "nas01.corp.example", [22, 80, 443, 445, 5000]),
             H("192.168.10.37", "b8:27:eb:4a:10:37", "Raspberry Pi Foundation", "netmon", [], is_self=True),
             H("192.168.10.40", "00:26:73:aa:bb:cc", "RICOH COMPANY,LTD.", "OFFICE-MFP01", [80, 443, 515, 631, 9100],
               names={"netbios": "OFFICE-MFP01"}, workgroup="CORP"),
             H("192.168.10.51", "a4:c3:f0:85:ac:2d", "Intel Corporate", "LAPTOP-0142", [445, 3389], names={"netbios": "LAPTOP-0142"}, workgroup="CORP"),
             H("192.168.10.77", "da:a1:19:0c:33:21", "locally administered", "", [])]
    from netmon.tools import netscan as NSM
    for h in hosts:
        h["hints"] = NSM.hints_for(h)

    class FakeNet:
        finished, phase, method, net_label, error, note = True, "done", "ARP", "192.168.10.0/24", None, ""
        sent, total, elapsed, started, version = 254, 254, 9.4, time.time() - 9.4, 1
        def stop(self): pass
    FakeNet.hosts = {h["ip"]: h for h in hosts}
    ns.scan = FakeNet(); ns.seen = -1; tick(app, 0.1)
    snap(app, "10-network-scan", "Network Scan")
    app.push(HostScreen(app, hosts[5])); snap(app, "11-network-scan-host", "Network Scan: host detail")
    app.pop(); app.pop()

    # Port scan
    pss = PortScanScreen(app, "192.168.10.20"); app.push(pss)

    class FakePS:
        host, ip = "192.168.10.20", "192.168.10.20"
        ports = list(range(1, 1025))
        open = {22: {"service": "ssh", "banner": "SSH-2.0-OpenSSH_9.2p1 Debian-2+deb12u3", "tls": []},
                80: {"service": "http", "banner": "301 Moved Permanently · nginx", "tls": []},
                443: {"service": "https", "banner": "", "tls": ["TLS TLSv1.3", "CN nas01.corp.example", "issuer Example Internal CA",
                                                                 "expires 2027-03-14 (107d)", "SAN nas01.corp.example, nas01"]},
                445: {"service": "smb", "banner": "", "tls": []}}
        closed, filtered, done_count, finished, phase, elapsed, error = 1018, 2, 1024, True, "done", 6.8, None
        started, version = time.time() - 6.8, 1
        def stop(self): pass
    pss.set_i = 1; pss._set_label()
    pss.scan = FakePS(); pss.seen = -1; tick(app, 0.1)
    snap(app, "12-port-scan", "Port Scan"); app.pop()

    # DHCP test (rogue found)
    dh = DhcpScreen(app); app.push(dh)
    lines = [("DISCOVER on eth0 · broadcast", T.HEAD), ("client MAC 02:40:81:b0:86:95 · xid 0x1f202411", T.DIM),
             ("⚠ 2 DHCP servers answered: check for a ROGUE DHCP server!", T.BAD), ("", None),
             ("✓ OFFER from 192.168.10.5 in 1012 ms", T.GOOD)]
    for k, v in [("Offered IP", "192.168.10.143"), ("Server identifier", "192.168.10.5"), ("Subnet mask", "255.255.255.0"),
                 ("Router", "192.168.10.1"), ("DNS servers", "192.168.10.5, 192.168.10.6"), ("Domain", "corp.example"),
                 ("Lease time", "691200s (192.0 h)"), ("Renewal (T1)", "345600s (96.0 h)"),
                 ("NTP servers", "192.168.10.5"), ("TFTP server (66)", "tftp.corp.example")]:
        lines.append((f"{k:<17} {v}", None))
    lines += [("", None), ("✓ OFFER from 192.168.10.254 in 14 ms", T.GOOD), ("Offered IP        192.168.0.101", None),
              ("Router            192.168.0.1", None), ("DNS servers       192.168.0.1", None), ("", None),
              ("⚠ ROGUE CHECK: 2 servers offered addresses: 192.168.10.254, 192.168.10.5. Only one should.", T.BAD),
              ("Discover only: no address was leased.", T.DIM)]

    class FakeDT:
        finished, t0, dora = True, time.time(), False
        replies = [(1012, {"type": "OFFER", "yiaddr": "192.168.10.143", "opts": {
            54: socket.inet_aton("192.168.10.5"), 1: socket.inet_aton("255.255.255.0"),
            3: socket.inet_aton("192.168.10.1"), 6: socket.inet_aton("192.168.10.5")}}, "192.168.10.5"),
            (14, {"type": "OFFER", "yiaddr": "192.168.0.101", "opts": {
            54: socket.inet_aton("192.168.10.254"), 3: socket.inet_aton("192.168.0.1")}}, "192.168.10.254")]
        def stop(self): pass
    FakeDT.lines = lines
    dh.log.clear(); dh.test = FakeDT(); dh.idx = 0; tick(app, 0.1)
    snap(app, "13-dhcp-test", "DHCP Test: rogue server found"); app.pop()

    # Packet capture: recording to USB, then the results screen, then the files list
    from netmon.screens.capture import CaptureResultsScreen, CaptureFilesScreen
    stick = "/tmp/netmon-shots-stick"
    os.makedirs(stick + "/netmon-captures", exist_ok=True)
    pcap = stick + "/netmon-captures/capture-20261127-101500-eth0.pcap"
    make_demo_pcap(pcap)
    with open(stick + "/netmon-captures/capture-20261127-093012-eth0.pcap", "wb") as f:
        f.write(open(pcap, "rb").read()[:400_000])
    os.utime(stick + "/netmon-captures/capture-20261127-093012-eth0.pcap", (time.time() - 3600,) * 2)
    CAP.usb_partitions = lambda *a: [{"path": "/dev/sda1", "label": "USB-STICK", "fstype": "exfat",
                                      "size": 32 << 30, "mountpoint": stick}]
    CAP.free_bytes = lambda p: 28_700_000_000
    cs = CaptureScreen(app); app.push(cs)
    cs.expr = "not port 22"; cs.scan_drives(); cs.refresh()

    class FakeCap:
        finished, error, stop_reason, path = False, None, "", pcap
        packets, bytes, iface, expr = 1284, 934_000, "eth0", "not port 22"
        def elapsed(self): return 42
        def stop(self, *a): pass
    FakeCap.lines = ["ARP, Request who-has 192.168.10.1 tell 192.168.10.51, length 46",
                     "IP 192.168.10.51.53122 > 192.168.10.5.53: UDP, length 35",
                     "IP 192.168.10.5.53 > 192.168.10.51.53122: UDP, length 51",
                     "IP 192.168.10.51.51522 > 198.51.100.20.443: tcp 517",
                     "IP 198.51.100.20.443 > 192.168.10.51.51522: tcp 1448",
                     "IP 192.168.10.37 > 192.168.10.1: ICMP echo request, id 41, seq 1, length 64",
                     "IP 192.168.10.1 > 192.168.10.37: ICMP echo reply, id 41, seq 1, length 64",
                     "STP 802.1w, Rapid STP, Flags [Learn, Forward], bridge-id 800a.00:1b:54:aa:bb:01.8018, length 36",
                     "LLDP, length 241: ACCESS-SW01",
                     "IP 192.168.10.40.5353 > 224.0.0.251.5353: UDP, length 112"]
    cs.log.clear(); cs.log.append("Tip: a switch only sends this port traffic to/from the Pi plus broadcasts. "
                                  "To see other devices, set up a mirror (SPAN) session on the switch with this "
                                  "port as the destination.", T.WARN)
    cs.log.append("Recording eth0 · filter: not port 22 → USB-STICK:/netmon-captures", T.HEAD)
    cs.mount = (stick, False); cs.refresh()
    cs.cap = FakeCap(); cs.idx = 0; tick(app, 0.1)
    snap(app, "14-packet-capture", "Packet Capture: recording to USB")
    rs = CaptureResultsScreen(app, pcap, "USB-STICK", "eth0", "not port 22"); app.push(rs)
    t0 = time.time()
    while not rs.shown and time.time() - t0 < 20:
        tick(app, 0.1)
    from types import SimpleNamespace
    from scapy.all import rdpcap
    rs.packet_job = SimpleNamespace(running=False, version=1, lines=[("Sample decoded packets; full capture retained in PCAP", T.HEAD)] +
        [(packet.summary(), None) for packet in rdpcap(pcap, count=100)])
    snap(app, "15-packet-capture-results", "Packet Capture: results after recording")
    rs.log.scroll = 10 ** 6 if hasattr(rs.log, "scroll") else 0
    app.pop()
    cs.cap = None
    fl = CaptureFilesScreen(app, stick + "/netmon-captures", "USB-STICK"); app.push(fl); tick(app, 0.1)
    snap(app, "15b-packet-capture-files", "Packet Capture: files on the USB drive")
    app.pop(); app.pop()

    # Wake-on-LAN
    cfg.set("wol_targets", [{"mac": "f4:8e:38:12:34:99", "ip": "192.168.10.60", "name": "WORKSTATION-07"},
                            {"mac": "00:11:32:aa:01:02", "ip": "192.168.10.20", "name": "nas01"}])
    w = WolScreen(app, "f4:8e:38:12:34:99", "192.168.10.60", "WORKSTATION-07"); app.push(w)
    for l, c in [("Waking WORKSTATION-07 via eth0", T.HEAD), ("  UDP 192.168.10.255:9 ×3", T.GOOD),
                 ("  UDP 255.255.255.255:9 ×3", T.GOOD), ("  Ethernet 0x0842 broadcast ×3", T.GOOD),
                 ("Waiting for 192.168.10.60 to answer ping (up to 3 min)…", T.DIM),
                 ("✓ 192.168.10.60 is awake (answered after 23s)", T.GOOD)]:
        w.log.append(l, c)
    snap(app, "16-wake-on-lan", "Wake-on-LAN"); app.pop()

    # Wi-Fi (a USB Wi-Fi 6E adapter, so all three bands show)
    def bss(bssid, ssid, freq, sig, sec, width=20, st=None, util=None, assoc=False, gen=6):
        bd = WF.band(freq)
        return {"bssid": bssid, "ssid": ssid, "freq": freq, "channel": WF.freq_to_channel(freq), "band": bd,
                "signal": sig, "security": sec, "width": width, "stations": st, "util": util, "associated": assoc,
                "gen": gen, "std": WF.std_name(gen, bd, freq)}
    nets = [bss("3c:84:6a:11:22:33", "OfficeNet", 6115, -49, "WPA3", width=160, st=4, util=9, assoc=True),
            bss("3c:84:6a:11:22:35", "OfficeNet", 5500, -55, "WPA2/WPA3", width=80, st=11, util=27),
            bss("3c:84:6a:11:22:36", "OfficeNet", 2437, -47, "WPA2/WPA3", st=7, util=30),
            bss("3c:84:6a:11:22:44", "OfficeNet", 5180, -66, "WPA2/WPA3", width=80, st=3, util=22),
            bss("3c:84:6a:11:22:45", "OfficeNet", 6035, -68, "WPA3", width=160, st=1, util=4),
            bss("3c:84:6a:11:22:55", "OfficeNet", 2462, -71, "WPA2/WPA3", st=5, util=41),
            bss("3c:84:6a:11:22:34", "OfficeNet-Guest", 2437, -48, "WPA2", st=2, util=30),
            bss("10:00:00:00:00:01", "HomeHub-4821", 5220, -63, "WPA2", width=80, gen=5),
            bss("10:00:00:00:00:02", "IoT-Devices", 2412, -55, "WPA2", gen=4),
            bss("10:00:00:00:00:03", "Cafe-WiFi", 2422, -79, "Open", gen=4),
            bss("10:00:00:00:00:04", "DIRECT-Printer", 2437, -74, "WPA2", width=40, gen=4),
            bss("10:00:00:00:00:05", "CorpSecure", 5745, -69, "WPA2-Ent", width=40, gen=5),
            bss("10:00:00:00:00:06", "Lab-6G", 6275, -72, "WPA3", width=320, gen=7)]
    link = {"connected": True, "bssid": "3c:84:6a:11:22:33", "ssid": "OfficeNet", "freq": 6115.0, "channel": 33,
            "band": "6 GHz", "signal": -49, "tx_rate": "1729.4 MBit/s 160MHz HE-MCS 9 HE-NSS 2 HE-GI 0",
            "rx_rate": "1361.1 MBit/s", "gen": 6, "std": "Wi-Fi 6E"}
    WF.wireless_ifaces = lambda: ["wlan1"]
    WF.radio_state = lambda i: "ok"
    WF.link = lambda i: link
    WF.scan = lambda i: (nets, None)
    WF.saved_networks = lambda: {"OfficeNet"}
    CAPS_PI3 = {"gen": 4, "std": "Wi-Fi 4", "six_ghz": False, "six_ghz_usable": False, "band_text": "2.4 GHz",
                "summary": "Wi-Fi 4 · 2.4 GHz", "bands": {"2.4 GHz": {"enabled": 13, "total": 14}}}
    WF.adapter_caps = lambda i: CAPS_PI3 if i == "wlan0" else {"gen": 6, "std": "Wi-Fi 6E", "six_ghz": True, "six_ghz_usable": True,
                                 "band_text": "2.4/5/6 GHz", "summary": "Wi-Fi 6E · 2.4/5/6 GHz",
                                 "bands": {"2.4 GHz": {"enabled": 13, "total": 14},
                                           "5 GHz": {"enabled": 25, "total": 28},
                                           "6 GHz": {"enabled": 59, "total": 59}}}
    WF.station_info = lambda i: [("Signal avg", "-50 dBm"), ("TX rate", "1729.4 MBit/s HE-MCS 9 HE-NSS 2"),
                                 ("TX retries", "87"), ("TX failed", "0"), ("Connected", "5321 seconds"),
                                 ("Channel", "33 (6115 MHz), width: 160 MHz"), ("TX power", "22.00 dBm"),
                                 ("Reg. country", "GB")]
    STATUS_W = dict(STATUS, iface="wlan1", auto=False, speed=None, ip="192.168.50.23/24")
    ws = WifiScreen(app); app.status = STATUS_W
    app.push(ws); tick(app, 0.3)
    snap(app, "17-wifi", "Wi-Fi: networks")
    wn = WifiNetworkScreen(app, ws, ws.list.items[0]); app.push(wn); tick(app, 0.1)
    for w in wn.widgets:
        if hasattr(w, "follow"):
            w.follow = False; w.top = 0
    snap(app, "18-wifi-network", "Wi-Fi: network detail"); app.pop()
    ch = ChannelScreen(app, ws.state); ch.caps = WF.adapter_caps("wlan1"); app.push(ch); tick(app, 0.1)
    snap(app, "19-wifi-channels", "Wi-Fi: channel analyser (2.4 GHz)")
    ch.toggle(); ch.toggle(); tick(app, 0.1)
    snap(app, "19b-wifi-channels-6ghz", "Wi-Fi: channel analyser (6 GHz)"); app.pop(); app.pop()
    app.status = dict(STATUS)
    heatmap_shots(app)

    # Bluetooth
    U = lambda n: f"0000{n:04x}-0000-1000-8000-00805f9b34fb"
    props = [
        {"Address": "A4:C3:F0:85:AC:2D", "AddressType": "public", "RSSI": -61, "Name": "Pixel 8", "Alias": "Pixel 8",
         "Class": 0x5A020C, "Icon": "phone", "UUIDs": [U(0x1105), U(0x110A), U(0x111F), U(0x1112)]},
        {"Address": "DC:0D:30:11:22:33", "AddressType": "public", "RSSI": -64,
         "ManufacturerData": {0x004C: bytes([0x02, 0x15]) + bytes.fromhex("f7826da64fa24e988024bc5b71e0893e") + struct.pack(">HHb", 100, 7, -59)}},
        {"Address": "C2:00:00:00:00:01", "AddressType": "random", "RSSI": -70, "UUIDs": [U(0xFEAA)],
         "ServiceData": {U(0xFEAA): bytes([0x00, 0xEE]) + bytes(range(10)) + bytes(range(6)) + b"\0\0"}},
        {"Address": "C2:00:00:00:00:02", "AddressType": "random", "RSSI": -57,
         "ServiceData": {U(0xFEAA): bytes([0x10, 0xEB, 0x03]) + b"example" + bytes([0x07]) + b"/lobby"}},
        {"Address": "F4:11:22:33:44:55", "AddressType": "random", "RSSI": -58,
         "ManufacturerData": {0x004C: bytes([0x12, 0x19, 0x10]) + bytes(25)}},
        {"Address": "E6:01:02:03:04:05", "AddressType": "random", "RSSI": -77, "ServiceData": {U(0xFEED): bytes(10)}, "UUIDs": [U(0xFEED)]},
        {"Address": "70:00:00:00:00:09", "AddressType": "random", "RSSI": -66,
         "ManufacturerData": {0x0006: bytes([0x01, 0x09, 0x20, 0x02]) + bytes(20)}},
        {"Address": "E0:00:00:00:00:0A", "AddressType": "random", "RSSI": -68, "Name": "HRM-Pro", "Appearance": 0x0341,
         "TxPower": 4, "UUIDs": [U(0x180D), U(0x180F)]},
        {"Address": "D0:00:00:00:00:03", "AddressType": "random", "RSSI": -80,
         "ManufacturerData": {0x0118: bytes([0xBE, 0xAC]) + bytes(20) + struct.pack("b", -60) + b"\0"}},
    ]
    tlm = {"Address": "C2:00:00:00:00:01", "AddressType": "random", "RSSI": -71, "UUIDs": [U(0xFEAA)],
           "ServiceData": {U(0xFEAA): bytes([0x20, 0x00]) + struct.pack(">HhII", 2950, 22 * 256 + 128, 12345, 864000)}}

    class FakeBT(threading.Thread):
        def __init__(self, transport="auto", adapter_pref="auto"):
            super().__init__(daemon=True)
            self.devices, self.error, self.cancel, self.version, self.note = {}, None, False, 0, ""
            self.started = time.time() - 83
            self.adapters = [{"hci": "hci0", "address": "B8:27:EB:4A:10:39", "bus": "onboard", "path": "/org/bluez/hci0", "powered": True}]
            self.adapter = dict(self.adapters[0], label="Onboard hci0")
        def stop(self): self.cancel = True
        def run(self):
            for p in props:
                self.devices[p["Address"]] = BT.Device(dict(p))
            d = self.devices["C2:00:00:00:00:01"]; d.update(tlm); d.update(props[2])
            ph = self.devices["A4:C3:F0:85:AC:2D"]
            import random
            random.seed(4)
            for _ in range(60):
                p = dict(props[0]); p["RSSI"] = -61 + random.randint(-6, 6); ph.update(p)
            self.version += 1
            while not self.cancel:
                time.sleep(0.1)
    BT.BtScanner = FakeBT
    bs = BluetoothScreen(app); app.push(bs); tick(app, 0.4)
    snap(app, "20-bluetooth", "Bluetooth: devices")
    app.push(BtDeviceScreen(app, bs, "C2:00:00:00:00:01")); tick(app, 0.2)
    snap(app, "21-bluetooth-beacon", "Bluetooth: Eddystone beacon detail"); app.pop()
    app.push(BtDeviceScreen(app, bs, "A4:C3:F0:85:AC:2D")); tick(app, 0.2)
    snap(app, "22-bluetooth-device", "Bluetooth: phone detail"); app.pop()
    app.pop()

    # Interfaces + IP settings
    WF.link = lambda i: link
    ifs = InterfaceScreen(app); app.push(ifs); tick(app, 0.1)
    snap(app, "23-interfaces", "Interfaces")
    IPC.backend = lambda: "nm"
    IPC.current = lambda iface, be=None: {"method": "dhcp", "source": "Wired connection 1", "persistent": None,
                                          "cidr": IPS.get(iface, ""), "gw": "192.168.10.1", "dns": ["192.168.10.5"], "backend": "nm"}
    ip = IpConfigScreen(app); app.push(ip)
    ip.mode = "static"; ip.vals = {"ip": "10.20.30.50", "mask": "255.255.255.0", "gw": "10.20.30.1", "dns": "10.20.30.5 1.1.1.1"}
    ip.persistent = False; ip.refresh()
    for l, c in [("", None), ("Applying static 10.20.30.50/24 on eth0 via NetworkManager…", T.ACCENT),
                 ("✓ eth0 is 10.20.30.50/24, gateway 10.20.30.1", T.GOOD), ("✓ gateway answers ping (0.6 ms)", T.GOOD),
                 ("DNS: 10.20.30.5, 1.1.1.1", T.DIM)]:
        ip.log.append(l, c)
    ip.update = lambda: False
    snap(app, "24-ip-settings", "Interfaces: IP settings (static)"); app.pop(); app.pop()

    # Settings + System
    import netmon.tools.bluetooth as BTM
    BTM.list_adapters = lambda: [{"hci": "hci0", "address": "B8:27:EB:4A:10:39", "bus": "onboard", "name": "netmon", "powered": True, "path": "/org/bluez/hci0"}]
    st = SettingsScreen(app); app.push(st); snap(app, "25-settings", "Settings"); app.pop()
    sy = SystemScreen(app); app.push(sy)
    kv = lambda k, v, c=None: (f"{k:<13} {v}", c)
    sy.collect = lambda: [kv("Hostname", "netmon"), kv("Model", "Raspberry Pi 4 Model B Rev 1.5"),
                          kv("OS", "Debian GNU/Linux 13 (trixie)"), kv("Kernel", "6.12.47+rpt-rpi-v8"),
                          kv("Uptime", "0d 3h 12m"), kv("CPU temp", "48.3 °C"), kv("Load", "0.21 0.18 0.12"),
                          kv("Memory", "384 / 3790 MB used"), kv("Disk /", "3120 / 29470 MB used"), kv("Power", "OK", T.GOOD),
                          ("", None), ("── Interfaces ──", T.HEAD),
                          kv("eth0", "Onboard Ethernet · up 1000M 192.168.10.37/24", T.GOOD),
                          kv("eth1", "USB Ethernet · down  -", T.DIM), kv("", "Realtek USB 10/100/1000 LAN [r8152]", T.DIM),
                          kv("wlan0", "Onboard Wi-Fi · down  -", T.DIM),
                          kv("wlan1", "USB Wi-Fi · up  192.168.50.23/24", T.GOOD),
                          kv("", "USB Wi-Fi 6E adapter [mt7921u]", T.DIM),
                          ("", None), ("── Bluetooth ──", T.HEAD), kv("hci0", "Onboard · B8:27:EB:4A:10:39 · on", T.GOOD),
                          ("", None), ("── PiNetMon ──", T.HEAD), kv("Version", __version__),
                          kv("Display", f"/dev/fb1 {app.W}x{app.H} 16bpp rot 0"), kv("Touch", "ADS7846 Touchscreen (/dev/input/event0)"),
                          kv("Internet test", "Cloudflare (built in)"), kv("Ookla CLI", "not installed (optional)", T.DIM),
                          kv("Missing", "nothing", T.GOOD)]
    sy.next = 0; tick(app, 0.05)
    snap(app, "26-system-info", "Settings: System info"); app.pop()

    # Keyboard, calibration, screensaver
    kb = KeyboardScreen(app, "Ping target", "192.168.10.", lambda v: None); app.push(kb)
    snap(app, "27-keyboard", "Text entry with the built-in keyboard" if POCKET else "On-screen keyboard")
    kb.shift(); kb.sym()
    snap(app, "28-keyboard-symbols", "On-screen keyboard: symbols"); app.pop()
    cal = CalibrateScreen(app); app.push(cal); cal.idx = 1
    snap(app, "29-calibration", "Touch calibration (touch builds)"); app.pop()
    ss = ScreensaverScreen(app); ss.x, ss.y, ss.vx, ss.vy, ss.ci, ss.trail = 120, 230, 150, -110, 0, []
    for _ in range(70):
        ss.last -= 1 / 30; ss.update()
    ss.update = lambda: True
    app.push(ss); app.render(); pygame.image.save(app.display.frame, os.path.join(OUT, "30-screensaver.png"))
    SHOTS.append(("30-screensaver", "Screensaver")); print("   30-screensaver")
    app.pop()

    from netmon.screens.cable import CableScreen
    from types import SimpleNamespace
    cable=CableScreen(app)
    cable.test_nvp=69
    cable.job=SimpleNamespace(running=False,summary='Sample results · simulated data',restore_error='',
        pairs=[dict(pair='A',status='OK',distance=None),dict(pair='B',status='Open',distance=12.4),
               dict(pair='C',status='Short',distance=0.8),dict(pair='D',status='Unknown',distance=None)],
        lines=[('SIMULATED DATA — not a physical cable measurement',T.WARN),
               ('Interface eth0; PHY 0x600d84a2',T.HEAD),
               ('ECD ctrl=0x0000 fault=0x1230 lengths=0xffff,0x04b8,0x004e,0xffff',T.HEAD),
               ('Pair A: OK; reflection not measured',T.GOOD),('Pair B: Open; reflection ~12.4 m',T.WARN),
               ('Pair C: Short; reflection ~0.8 m',T.WARN),('Pair D: Unknown; reflection not measured',T.DIM),
               ('Original advertised capabilities and PHY mode restored.',T.DIM)])
    app.push(cable);snap(app,'33-cable-test','Cable Test: simulated pair results')
    cable.toggle_view();snap(app,'33b-cable-raw','Cable Test: simulated RAW evidence');app.pop()

    from netmon.screens.blink import BlinkScreen
    app.push(BlinkScreen(app, "eth0")); snap(app, "34-blink-port", "Blink Port")
    app.pop()

    # New field diagnostics: synthetic evidence only; no packets are sent.
    from netmon.screens.diagnostics import MtuScreen, DuplicateScreen, ConnectivityScreen
    from types import SimpleNamespace
    examples = [
        (MtuScreen, "35-mtu", "MTU / Path MTU", [
            ("Local interface MTU", "1500 bytes", "eth0", T.GOOD),
            ("Measured path MTU", "1492 bytes", "IPv4 + ICMP headers included", T.GOOD)],
            "$ ping -4 -n -I eth0 -M do -c 2 -W 1 -w 3 -s 1464 1.1.1.1\n1472 bytes from 1.1.1.1: icmp_seq=1 ttl=56 time=12.3 ms\n$ ping -4 -n -I eth0 -M do -c 2 -W 1 -w 3 -s 1465 1.1.1.1\nFrom 192.168.10.1: Frag needed and DF set (mtu = 1492)"),
        (DuplicateScreen, "36-duplicate-ip", "Duplicate IP", [
            ("Responder", "02:00:00:00:00:02", "192.168.10.37", T.GOOD),
            ("Address conflict", "Possible duplicate IP", "Proxy ARP may also produce replies", T.BAD)],
            "$ arping -b -I eth0 -s 0.0.0.0 -c 3 -w 4 192.168.10.37\nUnicast reply from 192.168.10.37 [02:00:00:00:00:02]  0.8ms\nReceived 3 response(s)"),
        (ConnectivityScreen, "37-connectivity", "Connectivity", [
            ("Gateway ICMP", "Replies received", "192.168.10.1", T.GOOD),
            ("DNS / IPv4 target", "198.51.100.80", "Resolver 192.168.10.5", T.GOOD),
            ("TCP 443", "Connected", "198.51.100.80", T.GOOD),
            ("HTTPS / TLS", "HTTP 200", "Certificate verified; response received", T.GOOD),
            ("Public IP / ISP", "203.0.113.77", "Example Broadband Ltd (AS64500)", T.GOOD)],
            "$ ping -4 -n -I eth0 -c 2 -W 1 -w 3 192.168.10.1\n2 packets transmitted, 2 received\n$ dig -4 -b 192.168.10.37 +short @192.168.10.5 example.com A\n198.51.100.80\nTCP connect to 198.51.100.80:443 via eth0\nHTTPS / TLS: HTTP 200. Certificate verified; response received")]
    from netmon.screens.diagnostics import M365Screen, NatScreen, NtpScreen
    cfg.data.update(m365_tenant="contoso", ntp_target="192.168.10.5")
    examples += [
        (M365Screen, "51-365-teams", "365 / Teams", [
            ("Verdict: TLS inspection", "Bypass for Microsoft 365", "Inspected by Example Firewall. Microsoft recommends excluding Optimize/Allow endpoints from SSL inspection.", T.BAD),
            ("Sign-in (Entra ID)", "16 ms · TLS OK", "login.microsoftonline.com · Microsoft Corporation", T.GOOD),
            ("Exchange Online", "TLS inspected", "Re-signed by Example Firewall · outlook.office365.com", T.BAD),
            ("Teams", "19 ms · TLS OK", "teams.microsoft.com · Microsoft Corporation", T.GOOD),
            ("Microsoft 365 portal", "17 ms · TLS OK", "www.office.com · Microsoft Corporation", T.GOOD),
            ("Microsoft Graph", "18 ms · TLS OK", "graph.microsoft.com · Microsoft Corporation", T.GOOD),
            ("SharePoint", "21 ms · TLS OK", "contoso.sharepoint.com · Microsoft Corporation", T.GOOD),
            ("OneDrive", "22 ms · TLS OK", "contoso-my.sharepoint.com · Microsoft Corporation", T.GOOD),
            ("Teams UDP 3478", "Reply in 14 ms", "STUN / control", T.GOOD),
            ("Teams UDP 3479", "Reply in 14 ms", "Audio", T.GOOD),
            ("Teams UDP 3480", "Reply in 15 ms", "Video", T.GOOD),
            ("Teams UDP 3481", "Reply in 14 ms", "Screen sharing", T.GOOD),
            ("Teams relay TCP 443", "15 ms", "Fallback path when UDP is blocked", T.GOOD)],
            "Interface eth0, source 192.168.10.37/24\n$ dig -4 -b 192.168.10.37 +time=2 +tries=1 +short login.microsoftonline.com A\n198.51.100.21\nTLS to login.microsoftonline.com (198.51.100.21:443)\nSign-in (Entra ID): 16 ms · TLS OK. login.microsoftonline.com · Microsoft Corporation\nTLS to outlook.office365.com (198.51.100.22:443)\nExchange Online: TLS inspected. Re-signed by Example Firewall · outlook.office365.com\nUDP 3478 (STUN / control) to worldaz.tr.teams.microsoft.com (198.51.100.30)\nTeams UDP 3478: Reply in 14 ms. STUN / control"),
        (NatScreen, "52-nat-stun", "NAT / STUN", [
            ("NAT behaviour", "Symmetric (unfriendly)", "The public port changes per destination. Meraki AutoVPN reports this as \"Unfriendly\" NAT; Teams and other peer-to-peer media must use relays.", T.BAD),
            ("Local UDP socket", "192.168.10.37:40512", "eth0", T.GOOD),
            ("Seen by stun.l.google.com", "203.0.113.77:61001", "21 ms round trip", T.GOOD),
            ("Seen by stun1.l.google.com", "203.0.113.77:61002", "22 ms round trip", T.GOOD),
            ("Seen by stun.cloudflare.com", "203.0.113.77:61003", "9 ms round trip", T.GOOD),
            ("HTTPS (TCP) public IP", "203.0.113.77", "Same as UDP", T.GOOD)],
            "Interface eth0, source 192.168.10.37/24\nSTUN binding to stun.l.google.com (198.51.100.40:19302) from port 40512\nSeen by stun.l.google.com: 203.0.113.77:61001. 21 ms round trip\nSTUN binding to stun1.l.google.com (198.51.100.41:19302) from port 40512\nSeen by stun1.l.google.com: 203.0.113.77:61002. 22 ms round trip\nNAT behaviour: Symmetric (unfriendly)."),
        (NtpScreen, "53-ntp-check", "NTP Check", [
            ("This Pi's clock", "+4.2 ms vs servers", "Agrees with the time servers", T.GOOD),
            ("Pi time sync", "Synchronised", "systemd/chrony status", T.GOOD),
            ("Your server: 192.168.10.5", "+94.31 s vs others", "Stratum 3 · ref 192.168.10.1 · delay 1 ms", T.BAD),
            ("Gateway: 192.168.10.1", "No reply", "No NTP service here (normal for many routers)", T.WARN),
            ("Public: time.cloudflare.com", "Agrees", "Stratum 3 · ref 10.12.4.3 · delay 9 ms", T.GOOD),
            ("Public: pool.ntp.org", "Agrees", "Stratum 2 · ref 198.51.100.9 · delay 18 ms", T.GOOD),
            ("Public: time.windows.com", "Agrees", "Stratum 3 · ref 198.51.100.11 · delay 24 ms", T.GOOD),
            ("Public: time.google.com", "Agrees", "Stratum 1 · ref GOOG · delay 12 ms", T.GOOD)],
            "Interface eth0, source 192.168.10.37/24\nNTP query to 192.168.10.5 (192.168.10.5) UDP 123\nNTP query to 192.168.10.1 (192.168.10.1) UDP 123\nNTP query to time.cloudflare.com (198.51.100.50) UDP 123\nYour server: 192.168.10.5: +94.31 s vs others. Stratum 3 · ref 192.168.10.1 · delay 1 ms"),
    ]
    from netmon.screens.diagnostics import MerakiScreen, ProxyScreen, EgressScreen
    from netmon.screens.snmp import SnmpScreen
    examples += [
        (MerakiScreen, "60-meraki-cloud", "Meraki Cloud", [
            ("Verdict: backup ports", "Blocked: TCP 7734, 7752", "Allow TCP 80, 443, 7734, 7752 and UDP 7351 to the ranges in Help > Firewall info", T.BAD),
            ("Verdict: AutoVPN", "Unfriendly NAT", "Symmetric NAT: the public port changes per destination. Use 1:1 NAT or a fixed source port upstream.", T.BAD),
            ("DNS", "209.206.58.10", "dashboard.meraki.com · Meraki-owned address", T.GOOD),
            ("dashboard.meraki.com", "24 ms · TLS OK", "DigiCert Inc", T.GOOD),
            ("api.meraki.com", "25 ms · TLS OK", "DigiCert Inc", T.GOOD),
            ("TCP 443", "Open · 24 ms", "Cloud (HTTPS)", T.GOOD),
            ("TCP 80", "Open · 23 ms", "Backup cloud, firmware", T.GOOD),
            ("TCP 7734", "No answer", "Backup cloud connection: likely blocked outbound", T.BAD),
            ("TCP 7752", "No answer", "Backup firmware downloads: likely blocked outbound", T.BAD),
            ("NTP (pool.ntp.org)", "Reply", "UDP 123 · 198.51.100.9 · stratum 2", T.GOOD),
            ("AutoVPN NAT", "Unfriendly", "Symmetric NAT: the public port changes per destination.", T.BAD)],
            "Interface eth0, source 192.168.10.37/24\n$ dig -4 -b 192.168.10.37 +time=2 +tries=1 +short dashboard.meraki.com A\n209.206.58.10\nTLS to dashboard.meraki.com (209.206.58.10:443)\nTCP ports to dashboard.meraki.com (209.206.58.10)\nTCP 7734: No answer. Backup cloud connection: likely blocked outbound\nUDP 7351 (the main device tunnel) cannot be confirmed from a non-Meraki device."),
        (ProxyScreen, "61-proxy-captive", "Proxy / Captive", [
            ("Verdict: TLS inspection", "By Example Firewall", "HTTPS is decrypted and re-signed. Pinned apps (Teams, Meraki, updates) may break.", T.BAD),
            ("Verdict: proxy", "Web traffic is proxied", "via: 1.1 proxy.corp.example (squid)", T.WARN),
            ("HTTP connectivitycheck.gstatic.com", "Expected answer", "HTTP 204, not intercepted", T.GOOD),
            ("Proxy headers", "via", "Added on the way to www.msftconnecttest.com", T.WARN),
            ("HTTP vs HTTPS egress", "Different addresses", "HTTP 203.0.113.90, HTTPS 203.0.113.77: web traffic goes through a proxy", T.WARN),
            ("WPAD", "Not published", "No automatic proxy in DNS", T.GOOD),
            ("TLS www.google.com", "Inspected", "Signed by Example Firewall, not a public CA", T.BAD),
            ("TLS www.microsoft.com", "Genuine", "Microsoft Corporation", T.GOOD),
            ("TLS github.com", "Inspected", "Signed by Example Firewall, not a public CA", T.BAD)],
            "Interface eth0, source 192.168.10.37/24\n$ curl -4 --interface eth0 --noproxy * --silent --show-error --include --max-time 6 -- http://connectivitycheck.gstatic.com/generate_204\nHTTP/1.1 204 No Content\nTLS www.google.com: Inspected. Signed by Example Firewall, not a public CA"),
        (EgressScreen, "62-egress-ports", "Egress Ports", [
            ("Verdict", "20 open · 4 blocked · 1 intercepted", "Outbound TCP from 192.168.10.37 to portquiz.net", T.WARN),
            ("Blocked", "23 telnet, 25 smtp, 445 smb, 1433 mssql", "Reset = firewall rejects; no answer = firewall drops", T.BAD),
            ("Intercepted", "8080 http-proxy", "A firewall, proxy or ISP answered instead of the test server", T.WARN),
            ("Open", "21 ftp, 22 ssh, 53 dns, 80 http, 110 pop3, 143 imap, 443 https, 465 smtps, 587 submission, 993 imaps …", "", T.GOOD),
            ("Test server", "portquiz.net", "198.51.100.60 · 25 TCP ports", T.GOOD)],
            "Interface eth0, source 192.168.10.37/24\n22 ssh: open (18 ms)\n23 telnet: blocked, reset (rejected)\n25 smtp: blocked, no answer (dropped)\n443 https: open (17 ms)\n445 smb: blocked, no answer (dropped)\n8080 http-proxy: connected, but another device answered"),
        (SnmpScreen, "63-snmp", "SNMP", [
            ("SNMP", "Answering (v2c)", "192.168.10.2 · community accepted", T.GOOD),
            ("Name", "kent-sw01", "HPE Aruba", T.GOOD),
            ("Description", "Aruba JL261A 2930F-24G-PoE+-4SFP Switch, revision WC.16.11", "", T.GOOD),
            ("Uptime", "41 d 6 h 12 m", "Since the SNMP agent last restarted", T.GOOD),
            ("Location", "Comms room, ground floor", "Contact: IT Service Desk", T.GOOD),
            ("Interfaces", "18 up of 28", "Full list in RAW", T.GOOD),
            ("Find this Pi (eth0)", "1/1/14", "VLAN 20 · \"Desk 2.14\" · bridge port 14", T.GOOD)],
            "Interface eth0, source 192.168.10.37/24\nSNMP v2c GET system to 192.168.10.2:161\nInterfaces (name · state · speed · description):\n  1/1/1 · up · 1 G · AP-Reception\n  1/1/14 · up · 1 G · Desk 2.14\n  1/1/28 · up · 10 G · Uplink core\nLooking for b8:27:eb:4a:10:37 in the forwarding tables"),
    ]
    cfg.data.update(snmp_target="192.168.10.2")
    for cls, name, title, rows, raw in examples:
        screen = cls(app)
        screen.job = SimpleNamespace(running=False, results=[dict(title=t, value=v, detail=d, colour=c)
                                       for t, v, d, c in rows], lines=[(line, T.FG) for line in raw.splitlines()])
        app.push(screen); snap(app, name, title); app.pop()

    # Port Spoof: three ports open, one already held by SSH, hits from a scanner on another VLAN
    from netmon.screens.portspoof import PortSpoofScreen
    from netmon.tools import portspoof as PSF
    from unittest.mock import patch
    now = time.time()
    fake = PSF.Spoofer()
    for port, hits, peer, ago in ((443, 3, "10.20.0.41", 6), (3389, 0, None, 0), (8000, 1, "10.20.0.41", 7)):
        fake.ports[port] = {"sock": None, "since": now - 120, "hits": hits, "last": peer, "last_at": now - ago}
    fake.hits, fake.last = 4, ("10.20.0.41", 443, now - 6)
    cfg.set("portspoof_custom", "8000", save=False)
    with patch.object(PSF, "SPOOFER", fake), patch.object(PSF, "system_listeners", return_value={22}), \
            patch.object(N, "ipv4_cidr", return_value="192.168.10.37/24"):
        screen = PortSpoofScreen(app)
        app.push(screen)
        snap(app, "59-port-spoof", "Tests: Port Spoof"); app.pop()
    cfg.set("portspoof_custom", "", save=False)

    if POCKET:
        pocket_extras()
        print(f"{len(SHOTS)} screenshots")
        return
    if PREVIEW_SIZE[1] > PREVIEW_SIZE[0]:      # the portrait run already shows every screen
        print(f"{len(SHOTS)} screenshots")
        return
    # Portrait example (the portrait menu is portrait/01-menu.png)
    papp = new_app((320, 480))
    papp.push(MenuScreen(papp))
    sc = port_info_scan(); sc.live = False
    pscr = PortInfoScreen(papp); pscr.on_enter = lambda: None; pscr.scan = sc
    papp.push(pscr); snap(papp, "32-portrait-port-info", "Portrait: Port Info")
    print(f"{len(SHOTS)} screenshots")


if __name__ == "__main__":
    main()
