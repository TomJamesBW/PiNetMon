"""JSON config stored at /etc/netmon/config.json (falls back to ~/.config)."""
import copy
import json
import os
import threading
import tempfile

DEFAULT_PATH = "/etc/netmon/config.json"

DEFAULTS = {
    "autotest_site": "",
    "autotest_outlet": "",
    "autotest_technician": "",
    "autotest_notes": "",
    "autotest_interface": "auto",
    "autotest_profile": "quick",
    "autotest_profiles": [],
    "autotest_storage": {"kind": "local"},
    "usb_report_reader": True,
    "device_name": "",            # optional boot-screen label; blank keeps the tagline
    "interface": "auto",          # auto | eth0 | eth1 | enx... | wlan0
    "framebuffer": "auto",        # auto | /dev/fb1 ...
    "fb_vsync": True,             # wait for vertical blank before drawing (HDMI/DPI panels)
    "rotation": "landscape",       # landscape / portrait (auto) | 0 / 90 / 180 / 270
    "touch_device": "auto",       # auto | /dev/input/eventX
    "calibration": None,          # affine [a,b,c,d,e,f]: x=a*rx+b*ry+c, y=d*rx+e*ry+f
    "ping_target": "1.1.1.1",
    "ping_presets": ["gateway", "1.1.1.1", "8.8.8.8", "google.com"],
    "cable_nvp": 69,
    "mtu_target": "1.1.1.1",
    "ntp_target": "",             # extra NTP server (blank = gateway, this Pi's, public)
    "nat_target": "",             # own STUN server host[:port] (blank = public)
    "m365_tenant": "",            # Microsoft 365 tenant name for SharePoint/OneDrive checks
    "meraki_target": "",          # Meraki cloud address for the port test (blank = dashboard)
    "proxy_target": "",           # extra site for the TLS-inspection check
    "egress_target": "",          # ports, or "host ports" (blank = common ports to portquiz.net)
    "snmp_target": "",            # SNMP device (blank = gateway)
    "snmp_community": "public",   # SNMP v1/v2c read community
    "snmp_find": "",              # MAC or IP to locate (blank = this Pi)
    "duplicate_target": "",
    "connectivity_target": "example.com",
    "trace_target": "1.1.1.1",
    "dns_name": "google.com",
    "dns_extra_servers": ["1.1.1.1", "8.8.8.8", "9.9.9.9"],
    "iperf_server": "",
    "iperf_port": 5201,
    "iperf_duration": 10,
    "speed_engine": "auto",       # auto | cloudflare | ookla
    "speed_duration": 10,
    "port_listen_seconds": 65,
    "wifi_country": "GB",
    "portscan_target": "gateway",
    "portscan_custom": "",
    "portspoof_custom": "",       # ports added on Tests → Port Spoof, e.g. "8000,9000-9005"
    "netscan_target": "auto",       # auto = the interface's own subnet, or a CIDR
    "ip_static": {},              # last static settings used, per interface
    "dhcp_server": "",
    "capture_filter": "",
    "capture_max_mb": 1024,         # per file; FAT32 drives are capped at 4 GB
    "capture_drive": "",
    "wol_targets": [],            # [{"name", "mac", "ip"}] recently woken
    "screensaver_minutes": 5,     # 0 = off
    "bt_adapter": "auto",         # auto (USB dongle if present, else onboard) | adapter MAC
    "survey_name": "",            # Wi-Fi heat map survey
    "survey_grid": "",            # "rows x cols", blank = numbered points
    "survey_order": "snake",      # rows | snake
    "survey_samples": 3,          # scans averaged per point
    "survey_storage": {"kind": "local"},
}


class Config:
    def __init__(self, path=None):
        self.path = path or os.environ.get("NETMON_CONFIG") or DEFAULT_PATH
        self.data = copy.deepcopy(DEFAULTS)
        self._lock = threading.Lock()
        for p in (self.path, os.path.expanduser("~/.config/netmon/config.json")):
            try:
                with open(p) as f:
                    self.data.update(json.load(f))
                self.path = p
                break
            except FileNotFoundError:
                continue
            except Exception as e:  # corrupt file: keep defaults
                print(f"netmon: config error in {p}: {e}")
                break

    def get(self, key, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key, value, save=True):
        self.data[key] = value
        if save:
            self.save()

    def save(self):
        with self._lock:
            for p in (self.path, os.path.expanduser("~/.config/netmon/config.json")):
                tmp = None
                try:
                    directory = os.path.dirname(p) or "."
                    os.makedirs(directory, exist_ok=True)
                    # Each writer owns its temporary file; persist its contents
                    # before replacing the last complete configuration.
                    fd, tmp = tempfile.mkstemp(prefix=".netmon-", suffix=".json", dir=directory)
                    with os.fdopen(fd, "w") as f:
                        json.dump(self.data, f, indent=2)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, p)
                    directory_fd = os.open(directory, os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                    self.path = p
                    return True
                except OSError:
                    continue
                finally:
                    if tmp is not None:
                        try:
                            os.unlink(tmp)
                        except OSError:
                            pass
        return False
