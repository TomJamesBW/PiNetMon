"""Wi-Fi helpers: scanning, link stats, radio enable, connect/disconnect.

Uses `iw` for scanning/stats (richest data, needs root) with `nmcli` as fallback, and
NetworkManager (`nmcli`) to connect, falling back to `wpa_cli` on systems without NM.
"""
import glob
import re
import time

from .. import netutil as N

# Original read-only command output for the RAW view; never contains credentials.
SCAN_OUTPUT = {}
LINK_OUTPUT = {}


def freq_to_channel(f):
    f = int(round(float(f)))
    if f == 2484:
        return 14
    if 2412 <= f <= 2472:
        return (f - 2407) // 5
    if 5000 <= f <= 5900:
        return (f - 5000) // 5
    if 5955 <= f <= 7115:
        return (f - 5950) // 5
    return 0


def band(f):
    f = float(f)
    return "2.4 GHz" if f < 3000 else ("5 GHz" if f < 5925 else "6 GHz")


GEN_NAMES = {7: "Wi-Fi 7", 6: "Wi-Fi 6", 5: "Wi-Fi 5", 4: "Wi-Fi 4"}


def std_name(gen, band_name="", freq=0):
    """Marketing name: Wi-Fi 4/5/6/6E/7; legacy 802.11a/b/g when no HT element."""
    if gen is None:
        if not freq:
            return ""
        return "802.11a" if band_name == "5 GHz" else "802.11b/g"
    if gen == 6 and band_name == "6 GHz":
        return "Wi-Fi 6E"
    return GEN_NAMES.get(gen, "")


def parse_iw_phy(out):
    """Adapter capabilities from `iw phy <phy> info`."""
    bands = {}
    cur = None
    in_freq = False
    for raw in out.splitlines():
        depth = len(raw) - len(raw.lstrip("\t"))
        s = raw.strip()
        if depth == 1:                            # wiphy-level line: a new band or end of bands
            m = re.match(r"Band (\d+):", s)
            cur = {"ht": False, "vht": False, "he": False, "eht": False, "freqs": [],
                   "enabled": 0, "on": [], "off": []} if m else None
            if m:
                bands[m.group(1)] = cur
            in_freq = False
            continue
        if cur is None or depth < 2:
            continue
        if depth == 2:
            in_freq = s.startswith("Frequencies:")
            if s.startswith(("HT Max RX", "HT TX/RX MCS", "Capabilities: 0x")):
                cur["ht"] = True
            elif s.startswith("VHT Capabilities"):
                cur["vht"] = True
            elif s.startswith(("HE Iftypes", "HE MAC Capabilities")):
                cur["he"] = True
            elif s.startswith(("EHT Iftypes", "EHT MAC Capabilities")):
                cur["eht"] = True
            continue
        if in_freq and s.startswith("*"):
            fm = re.match(r"\*\s+([\d.]+) MHz(?:\s*\[(\d+)\])?", s)
            if fm:
                f = float(fm.group(1))
                ch = int(fm.group(2)) if fm.group(2) else freq_to_channel(f)
                cur["freqs"].append(f)
                if "disabled" not in s:
                    cur["enabled"] += 1
                    cur["on"].append(ch)
                else:
                    cur["off"].append(ch)
        elif s.startswith(("HE MAC Capabilities", "HE PHY")):
            cur["he"] = True
        elif s.startswith(("EHT MAC Capabilities", "EHT PHY")):
            cur["eht"] = True
    caps = {"bands": {}, "gen": None, "channels": {}}
    for b in bands.values():
        if not b["freqs"]:
            continue
        name = band(b["freqs"][0])
        caps["bands"][name] = {"enabled": b["enabled"], "total": len(b["freqs"])}
        # Channel numbers the adapter may scan / may not, as the driver reports them for
        # the current regulatory country (some firmware blocks channels the country allows).
        caps.setdefault("channels", {})[name] = {"enabled": b["on"], "disabled": b["off"]}
        g = 7 if b["eht"] else 6 if b["he"] else 5 if b["vht"] else 4 if b["ht"] else None
        if g and (caps["gen"] is None or g > caps["gen"]):
            caps["gen"] = g
    six = caps["bands"].get("6 GHz")
    caps["six_ghz"] = bool(six)
    caps["six_ghz_usable"] = bool(six and six["enabled"])
    caps["std"] = std_name(caps["gen"], "6 GHz" if six else "", 1) if caps["gen"] else ""
    order = ["2.4 GHz", "5 GHz", "6 GHz"]
    usable = [b for b in order if caps["bands"].get(b, {}).get("enabled")]
    caps["band_text"] = "/".join(b.split()[0] for b in usable) + " GHz" if usable else "no usable bands"
    caps["summary"] = f"{caps['std'] or 'Wi-Fi'} · {caps['band_text']}"
    if six and not six["enabled"]:
        caps["summary"] += " (6 GHz blocked by country setting)"
    return caps


_caps_cache = {}


def adapter_caps(iface):
    if iface in _caps_cache:
        return _caps_cache[iface]
    phy = N.readf(f"/sys/class/net/{iface}/phy80211/name")
    caps = {"bands": {}, "gen": None, "std": "", "summary": "", "six_ghz": False,
            "six_ghz_usable": False, "band_text": "", "channels": {}}
    if phy and N.have("iw"):
        rc, out = N.sh(["iw", "phy", phy, "info"], 5)
        if rc == 0:
            caps = parse_iw_phy(out)
    _caps_cache[iface] = caps
    return caps


def _reg_sections(out):
    """`iw reg get` -> {"global" | "phy#N": {"country": "GB", "ranges": [[f1, f2], ...]}}."""
    section, found = "global", {}
    for raw in out.splitlines():
        s = raw.strip()
        m = re.match(r"(phy#\d+)", s)
        if s == "global" or m:
            section = m.group(1) if m else "global"
            if m:
                found.setdefault(section, {"ranges": []})["self_managed"] = "self-managed" in s
            continue
        m = re.match(r"country (\w\w):", s)
        if m and "country" not in found.get(section, {"ranges": []}):
            found.setdefault(section, {"ranges": []})["country"] = m.group(1)
            continue
        m = re.match(r"\(([\d.]+) - ([\d.]+) @", s)
        if m and section in found:
            found[section]["ranges"].append([float(m.group(1)), float(m.group(2))])
    return found


def _phy_key(phy):
    return ("phy#" + phy[3:] if phy.startswith("phy") else phy) if phy else None


def _reg_entry(out, phy=None):
    """The rules that apply: a self-managed phy's own entry, else the global (country) one.
    A phy entry that is not self-managed (brcmfmac's custom regdomain, shown as country 99)
    is the radio's own table, not the country setting."""
    found = _reg_sections(out)
    own = found.get(_phy_key(phy)) if phy else None
    if own and own.get("self_managed"):
        return own
    return found.get("global", {})


def parse_iw_reg(out, phy=None):
    """Regulatory country from `iw reg get`. '00' means no country set (world rules)."""
    return _reg_entry(out, phy).get("country", "")


def parse_iw_phy_country(out, phy):
    """The radio's own regdomain when it differs from the country, e.g. '99' on a Pi's
    onboard Broadcom radio ('' when it has none or it matches)."""
    own = _reg_sections(out).get(_phy_key(phy)) if phy else None
    if not own or own.get("self_managed") or own.get("country") == parse_iw_reg(out, phy):
        return ""
    return own.get("country", "")


def parse_iw_reg_ranges(out, phy=None):
    """Frequency ranges (MHz) the regulatory country permits, from the same entry."""
    return _reg_entry(out, phy).get("ranges", [])


def _reg_get(iface):
    if not N.have("iw"):
        return "", None
    rc, out = N.sh(["iw", "reg", "get"], 5)
    return (out, N.readf(f"/sys/class/net/{iface}/phy80211/name")) if rc == 0 else ("", None)


def reg_country(iface):
    out, phy = _reg_get(iface)
    return parse_iw_reg(out, phy) if out else ""


# Channels access points actually use on 5 GHz: UNII-1 to UNII-3 (36-165). UNII-4 (169-177)
# is not permitted in most countries and not used by APs yet, so it is never warned about.
AP_CHANNELS_5 = [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128,
                 132, 136, 140, 144, 149, 153, 157, 161, 165]


# Radios whose firmware scans fewer channels than their driver lists. The Raspberry Pi
# onboard Broadcom/Cypress radio (brcmfmac, firmware regdomain 99) lists UNII-3 (149-165)
# as available, but a targeted scan there returns nothing (Pi 4, country GB, Meraki AP on
# UNII-3 overhead, December 2026).
FIRMWARE_GAPS = {"brcmfmac": [149, 153, 157, 161, 165]}


def unscannable(channels, ranges=None, band_name="5 GHz"):
    """AP channels the country permits that the adapter cannot scan (disabled or not offered).

    `channels` is parse_iw_phy's per-band record; `ranges` the country's permitted MHz
    ranges (None or empty: judge against the AP channel list alone)."""
    if band_name != "5 GHz" or not channels:
        return []
    def permitted(ch):
        lo, hi = 5000 + 5 * ch - 10, 5000 + 5 * ch + 10
        return not ranges or any(a <= lo and hi <= b for a, b in ranges)
    rec = channels.get(band_name) or {}
    usable = set(rec.get("enabled") or [])
    return [c for c in AP_CHANNELS_5 if permitted(c) and c not in usable]


def adapter_identity(iface):
    """Which radio did the scanning: name, MAC, driver, USB product, country, channels."""
    d = N.iface_details(iface)
    caps = adapter_caps(iface)
    out, phy = _reg_get(iface)
    ranges = parse_iw_reg_ranges(out, phy) if out else []
    channels = caps.get("channels", {})
    ident = {"iface": iface,
             "mac": N.readf(f"/sys/class/net/{iface}/address").lower(),
             "label": d.get("label", ""), "bus": d.get("bus", ""),
             "driver": d.get("driver", ""), "product": d.get("product", ""),
             "std": caps.get("std", ""), "bands": caps.get("band_text", ""),
             "country": parse_iw_reg(out, phy) if out else "",
             "channels": channels}
    radio_country = parse_iw_phy_country(out, phy) if out else ""
    if radio_country:
        ident["radio_country"] = radio_country
    if channels:
        gaps = unscannable(channels, ranges)
        firmware = [c for c in FIRMWARE_GAPS.get(ident["driver"], [])
                    if c not in gaps and c in unscannable({"5 GHz": {"enabled": []}}, ranges)]
        ident["unscannable"] = {"5 GHz": sorted(gaps + firmware)}
        if firmware:
            ident["unscannable_reason"] = "firmware"
    return ident


def blocked_channels(adapter, band_name="5 GHz"):
    """AP channels the scanning adapter could not hear (from the survey's adapter record).

    Surveys from 1.2.8 have no `unscannable` list: use their disabled channels, limited to
    the channels APs use."""
    adapter = adapter or {}
    if "unscannable" in adapter:
        return sorted((adapter["unscannable"] or {}).get(band_name) or [])
    ch = (adapter.get("channels") or {}).get(band_name) or {}
    return sorted(c for c in (ch.get("disabled") or []) if c in AP_CHANNELS_5)


def channel_ranges(chs):
    """[36, 40, 44, 149, 153] -> '36–44, 149–153' (5 GHz steps of 4, 2.4 GHz steps of 1)."""
    out, run = [], []
    for c in sorted(chs):
        step = 4 if c > 14 else 1
        if run and c - run[-1] == step:
            run.append(c)
            continue
        if run:
            out.append(str(run[0]) if len(run) == 1 else f"{run[0]}–{run[-1]}")
        run = [c]
    if run:
        out.append(str(run[0]) if len(run) == 1 else f"{run[0]}–{run[-1]}")
    return ", ".join(out)


def wireless_ifaces():
    return [d["name"] for d in N.list_ifaces() if d["kind"] == "wifi"]


# ------------------------------------------------------------------ radio state
def radio_state(iface):
    """Returns 'ok', 'soft' (blocked in software, e.g. country not set) or 'hard'."""
    soft = hard = False
    for d in glob.glob(f"/sys/class/net/{iface}/phy80211/rfkill*"):
        soft |= N.readf(d + "/soft", "0") == "1"
        hard |= N.readf(d + "/hard", "0") == "1"
    if not glob.glob(f"/sys/class/net/{iface}/phy80211/rfkill*") and N.have("rfkill"):
        rc, out = N.sh(["rfkill", "list", "wifi"], 3)
        soft = "Soft blocked: yes" in out
        hard = "Hard blocked: yes" in out
    return "hard" if hard else ("soft" if soft else "ok")


def enable_radio(iface, country):
    """Set the regulatory country, unblock rfkill and bring the interface up."""
    msgs = []
    if country:
        if N.have("raspi-config"):
            rc, _ = N.sh(["raspi-config", "nonint", "do_wifi_country", country], 20)
            msgs.append(f"country {country} " + ("set" if rc == 0 else "failed (raspi-config)"))
        else:
            rc, _ = N.sh(["iw", "reg", "set", country], 5)
            msgs.append(f"country {country} " + ("set" if rc == 0 else "failed"))
    N.sh(["rfkill", "unblock", "wifi"], 5)
    if N.have("nmcli"):
        N.sh(["nmcli", "radio", "wifi", "on"], 5)
    N.sh(["ip", "link", "set", iface, "up"], 5)
    time.sleep(1)
    st = radio_state(iface)
    msgs.append("radio on" if st == "ok" else f"still blocked ({st})")
    return st == "ok", ", ".join(msgs)


# ------------------------------------------------------------------ scanning
def _security(rsn, wpa, privacy, auth):
    a = " ".join(auth)
    if rsn:
        if "802.1X" in a:
            return "WPA2-Ent" if "SAE" not in a else "WPA3-Ent"
        if "SAE" in a and "PSK" in a:
            return "WPA2/WPA3"
        if "SAE" in a:
            return "WPA3"
        if "OWE" in a:
            return "OWE"
        return "WPA2" if not wpa else "WPA/WPA2"
    if wpa:
        return "WPA-Ent" if "802.1X" in a else "WPA"
    return "WEP" if privacy else "Open"


def _unescape(s):
    try:
        return bytes(s, "latin-1").decode("unicode_escape").encode("latin-1").decode("utf-8", "replace")
    except Exception:
        return s


def parse_iw_scan(out):
    nets = []
    cur = None
    for raw in out.splitlines():
        if raw.startswith("BSS "):
            if cur:
                nets.append(cur)
            m = re.match(r"BSS ([0-9a-f:]{17})", raw)
            cur = {"bssid": m.group(1) if m else "?", "ssid": "", "freq": 0, "signal": None,
                   "associated": "associated" in raw, "_rsn": False, "_wpa": False,
                   "_priv": False, "_auth": [], "stations": None, "util": None, "width": 20,
                   "_sec_off": False, "_ht": False, "_vht": False, "_he": False, "_eht": False}
            continue
        if cur is None:
            continue
        s = raw.strip()
        if s.startswith("freq:"):
            cur["freq"] = float(s.split()[1])
        elif s.startswith("signal:"):
            cur["signal"] = float(s.split()[1])
        elif s.startswith("SSID:"):
            cur["ssid"] = _unescape(s[5:].strip())
        elif s.startswith("capability:"):
            cur["_priv"] = "Privacy" in s
        elif s.startswith("RSN:"):
            cur["_rsn"] = True
        elif s.startswith("WPA:"):
            cur["_wpa"] = True
        elif "Authentication suites:" in s:
            cur["_auth"].append(s.split(":", 1)[1])
        elif "station count:" in s:
            cur["stations"] = int(s.split(":")[1])
        elif "channel utilisation:" in s or "channel utilization:" in s:
            a, b = s.split(":")[1].strip().split("/")
            cur["util"] = round(100 * int(a) / int(b))
        elif "secondary channel offset:" in s and ("above" in s or "below" in s):
            cur["width"] = max(cur["width"], 40)
        elif s.startswith(("HT capabilities:", "HT operation:")):
            cur["_ht"] = True
        elif s.startswith(("VHT capabilities:", "VHT operation:")):
            cur["_vht"] = True
        elif s.startswith(("HE capabilities:", "HE operation:", "HE Operation:")):
            cur["_he"] = True
        elif s.startswith(("EHT capabilities:", "EHT operation:", "EHT Operation:")):
            cur["_eht"] = True
        elif re.search(r"channel width: (160|320) ?MHz", s):
            cur["width"] = max(cur["width"], int(re.search(r"(160|320)", s).group(1)))
        elif re.search(r"\* channel width: [123] ", s):
            w = {"1": 80, "2": 160, "3": 80}[re.search(r"width: (\d)", s).group(1)]
            cur["width"] = max(cur["width"], w)
    if cur:
        nets.append(cur)
    for n in nets:
        gen = 7 if n.pop("_eht") else 6 if n.pop("_he") else 5 if n.pop("_vht") else \
            4 if n.pop("_ht") else None
        for k in ("_he", "_vht", "_ht"):
            n.pop(k, None)
        n["gen"] = gen
        n["security"] = _security(n.pop("_rsn"), n.pop("_wpa"), n.pop("_priv"), n.pop("_auth"))
        n.pop("_sec_off", None)
        n["channel"] = freq_to_channel(n["freq"]) if n["freq"] else 0
        n["band"] = band(n["freq"]) if n["freq"] else "?"
        n["std"] = std_name(n["gen"], n["band"], n["freq"])
    return nets


def _nm_split(line):
    return [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]


def parse_nmcli_scan(out):
    nets = []
    for line in out.splitlines():
        p = _nm_split(line)
        if len(p) < 7:
            continue
        inuse, bssid, ssid, chan, freq, sig, sec = p[:7]
        try:
            fr = float(freq.split()[0])
            pct = int(sig)
        except ValueError:
            continue
        secs = sec.split()
        if not secs or sec in ("--", ""):
            secure = "Open"
        elif "802.1X" in sec:
            secure = "WPA2-Ent"
        elif "WPA3" in sec and "WPA2" in sec:
            secure = "WPA2/WPA3"
        elif "WPA3" in sec:
            secure = "WPA3"
        elif "WPA2" in sec:
            secure = "WPA2"
        elif "WPA" in sec:
            secure = "WPA"
        else:
            secure = sec
        nets.append({"bssid": bssid.lower(), "ssid": ssid, "freq": fr,
                     "channel": int(chan) if chan.isdigit() else freq_to_channel(fr),
                     "band": band(fr), "signal": pct / 2 - 100, "associated": inuse.strip() == "*",
                     "security": secure, "stations": None, "util": None, "width": 20,
                     "gen": None, "std": ""})
    return nets


def scan(iface, flush=False):
    """Returns (list of BSS dicts, error|None). flush drops cached results (surveys)."""
    N.sh(["ip", "link", "set", iface, "up"], 5)
    err = None
    if N.have("iw"):
        for attempt in range(4):
            rc, out = N.sh(["iw", "dev", iface, "scan"] + (["flush"] if flush else []), 25)
            SCAN_OUTPUT[iface] = "$ iw dev " + iface + " scan\n" + out
            if rc == 0:
                return parse_iw_scan(out), None
            err = out.strip().splitlines()[-1] if out.strip() else f"iw rc {rc}"
            if "busy" in out.lower():
                time.sleep(1.5)
                continue
            break
    if N.have("nmcli"):
        rc, out = N.sh(["nmcli", "-t", "-f", "IN-USE,BSSID,SSID,CHAN,FREQ,SIGNAL,SECURITY",
                        "device", "wifi", "list", "ifname", iface, "--rescan", "yes"], 30)
        SCAN_OUTPUT[iface] = "$ nmcli device wifi list\n" + out
        if rc == 0:
            return parse_nmcli_scan(out), None
        err = out.strip() or err
    return [], err or "no scanner available (install iw)"


def group_by_ssid(bss, connected_bssid=None):
    groups = {}
    for b in bss:
        key = b["ssid"] or f"(hidden {b['bssid'][-8:]})"
        g = groups.setdefault(key, {"ssid": b["ssid"], "label": key, "aps": [],
                                    "connected": False})
        g["aps"].append(b)
        if b["associated"] or (connected_bssid and b["bssid"] == connected_bssid):
            g["connected"] = True
    out = []
    for g in groups.values():
        g["aps"].sort(key=lambda b: -(b["signal"] if b["signal"] is not None else -200))
        best = g["aps"][0]
        g["signal"] = best["signal"]
        g["security"] = best["security"]
        g["bands"] = sorted({b["band"] for b in g["aps"]})
        g["channels"] = sorted({b["channel"] for b in g["aps"]})
        gens = [b for b in g["aps"] if b.get("gen")]
        best = max(gens, key=lambda b: (b["gen"], b["band"] == "6 GHz")) if gens else None
        g["std"] = best["std"] if best else ""
        out.append(g)
    out.sort(key=lambda g: (not g["connected"], -(g["signal"] if g["signal"] is not None else -200)))
    return out


# ------------------------------------------------------------------ link / station info
def parse_iw_link(out):
    d = {"connected": False}
    for line in out.splitlines():
        s = line.strip()
        m = re.match(r"Connected to ([0-9a-f:]{17})", s)
        if m:
            d["connected"] = True
            d["bssid"] = m.group(1)
        elif s.startswith("SSID:"):
            d["ssid"] = _unescape(s[5:].strip())
        elif s.startswith("freq:"):
            d["freq"] = float(s.split()[1])
            d["channel"] = freq_to_channel(d["freq"])
            d["band"] = band(d["freq"])
        elif s.startswith("signal:"):
            d["signal"] = int(float(s.split()[1]))
        elif s.startswith("tx bitrate:"):
            d["tx_rate"] = s.split(":", 1)[1].strip()
            r = d["tx_rate"]
            gen = 7 if "EHT-MCS" in r else 6 if "HE-MCS" in r else 5 if "VHT-MCS" in r else \
                4 if "MCS" in r else None
            d["gen"] = gen
        elif s.startswith("rx bitrate:"):
            d["rx_rate"] = s.split(":", 1)[1].strip()
    if d.get("connected"):
        d["std"] = std_name(d.get("gen"), d.get("band", ""), d.get("freq", 0))
    return d


def link(iface):
    if not N.have("iw"):
        return {"connected": False}
    rc, out = N.sh(["iw", "dev", iface, "link"], 4)
    LINK_OUTPUT[iface] = "$ iw dev " + iface + " link\n" + out
    return parse_iw_link(out)


def station_info(iface):
    """(label, value) list from `iw station dump` + `iw info`."""
    kv = []
    want = {"signal avg": "Signal avg", "tx bitrate": "TX rate", "rx bitrate": "RX rate",
            "tx retries": "TX retries", "tx failed": "TX failed", "beacon loss": "Beacon loss",
            "connected time": "Connected", "expected throughput": "Expected thrpt",
            "inactive time": "Inactive"}
    rc, out = N.sh(["iw", "dev", iface, "station", "dump"], 4)
    for line in out.splitlines():
        if ":" in line:
            k, v = line.strip().split(":", 1)
            if k in want:
                kv.append((want[k], v.strip()))
    rc, out = N.sh(["iw", "dev", iface, "info"], 4)
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("channel"):
            kv.append(("Channel", s.replace("channel ", "", 1)))
        elif s.startswith("txpower"):
            kv.append(("TX power", s.split(None, 1)[1]))
    rc, out = N.sh(["iw", "reg", "get"], 4)
    m = re.search(r"country (\w\w)", out)
    if m:
        kv.append(("Reg. country", m.group(1)))
    return kv


# ------------------------------------------------------------------ connect
def saved_networks():
    if not N.have("nmcli"):
        return set()
    rc, out = N.sh(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], 5)
    return {_nm_split(l)[0] for l in out.splitlines() if "802-11-wireless" in l}


def _wait_ip(job, iface, secs=25):
    for _ in range(secs):
        if job.cancel:
            return None
        ip = N.ipv4_cidr(iface)
        if ip and link(iface).get("connected"):
            return ip
        time.sleep(1)
    return None


def connect(job, iface, ssid, password=None, hidden=False):
    """Run inside a ThreadJob. Emits progress lines."""
    from .. import theme as T
    job.emit(f"Connecting {iface} to '{ssid}'…", T.ACCENT)
    if N.have("nmcli"):
        if not password and ssid in saved_networks():
            cmd = ["nmcli", "--wait", "30", "connection", "up", "id", ssid, "ifname", iface]
        else:
            N.sh(["nmcli", "device", "wifi", "rescan", "ifname", iface], 10)
            time.sleep(2)
            cmd = ["nmcli", "--wait", "30", "device", "wifi", "connect", ssid, "ifname", iface]
            if password:
                cmd += ["password", password]
            if hidden:
                cmd += ["hidden", "yes"]
        rc, out = N.sh(cmd, 45)
        msg = out.strip().splitlines()[-1] if out.strip() else ""
        if rc != 0:
            if "Secrets were required" in out or "802-11-wireless-security" in out:
                msg = "wrong password (or WPA mode not supported)"
            job.emit(f"Failed: {msg or 'rc ' + str(rc)}", T.BAD)
            return False
        job.emit(msg or "Associated", T.DIM)
    elif N.have("wpa_cli"):
        w = lambda *a: N.sh(["wpa_cli", "-i", iface] + list(a), 8)[1].strip()
        nid = w("add_network").splitlines()[-1]
        if not nid.isdigit():
            job.emit("wpa_supplicant is not running on this interface", T.BAD)
            return False
        w("set_network", nid, "ssid", f'"{ssid}"')
        if password:
            w("set_network", nid, "psk", f'"{password}"')
        else:
            w("set_network", nid, "key_mgmt", "NONE")
        if hidden:
            w("set_network", nid, "scan_ssid", "1")
        w("select_network", nid)
        w("save_config")
        job.emit("Configured via wpa_supplicant", T.DIM)
    else:
        job.emit("Neither NetworkManager nor wpa_supplicant found", T.BAD)
        return False
    ip = _wait_ip(job, iface)
    if ip:
        lk = link(iface)
        job.emit(f"Connected: {ip}  ·  {lk.get('signal', '?')} dBm  ch {lk.get('channel', '?')}",
                 T.GOOD)
        return True
    job.emit("Associated but no IP address yet (DHCP?)", T.WARN)
    return False


def disconnect(iface):
    if N.have("nmcli"):
        rc, out = N.sh(["nmcli", "device", "disconnect", iface], 15)
    elif N.have("wpa_cli"):
        rc, out = N.sh(["wpa_cli", "-i", iface, "disconnect"], 8)
    else:
        rc, out = N.sh(["iw", "dev", iface, "disconnect"], 8)
    return rc == 0


def forget(ssid):
    if N.have("nmcli"):
        rc, _ = N.sh(["nmcli", "connection", "delete", "id", ssid], 10)
        return rc == 0
    return False
