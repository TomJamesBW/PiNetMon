"""JSON config stored at /etc/netmon/config.json (falls back to ~/.config)."""
import copy
import json
import os
import threading

DEFAULT_PATH = "/etc/netmon/config.json"

DEFAULTS = {
    "interface": "auto",          # auto | eth0 | eth1 | enx... | wlan0
    "framebuffer": "auto",        # auto | /dev/fb1 ...
    "rotation": "landscape",       # landscape / portrait (auto) | 0 / 90 / 180 / 270
    "touch_device": "auto",       # auto | /dev/input/eventX
    "calibration": None,          # affine [a,b,c,d,e,f]: x=a*rx+b*ry+c, y=d*rx+e*ry+f
    "ping_target": "1.1.1.1",
    "ping_presets": ["gateway", "1.1.1.1", "8.8.8.8", "google.com"],
    "cable_nvp": 69,
    "mtu_target": "1.1.1.1",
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
    "netscan_target": "auto",       # auto = the interface's own subnet, or a CIDR
    "ip_static": {},              # last static settings used, per interface
    "dhcp_server": "",
    "capture_filter": "",
    "capture_max_mb": 1024,         # per file; FAT32 drives are capped at 4 GB
    "capture_drive": "",
    "wol_targets": [],            # [{"name", "mac", "ip"}] recently woken
    "screensaver_minutes": 5,     # 0 = off
    "bt_adapter": "auto",         # auto (USB dongle if present, else onboard) | adapter MAC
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
                try:
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    tmp = p + ".tmp"
                    with open(tmp, "w") as f:
                        json.dump(self.data, f, indent=2)
                    os.replace(tmp, p)
                    self.path = p
                    return True
                except OSError:
                    continue
        return False
