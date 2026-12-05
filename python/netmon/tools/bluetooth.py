"""Bluetooth discovery via BlueZ (D-Bus), plus advertisement/beacon decoding.

Decoding functions work on plain dicts so they can be tested without hardware:
    props = {"Address", "AddressType", "Name", "Alias", "RSSI", "TxPower", "UUIDs",
             "ManufacturerData": {company_id: bytes}, "ServiceData": {uuid: bytes},
             "Class", "Appearance", "Icon", "Paired", "Connected", "Trusted"}
"""
import os
import struct
import threading
import time

from .. import netutil as N

BASE_UUID = "-0000-1000-8000-00805f9b34fb"

COMPANIES = {
    0x0000: "Ericsson", 0x0001: "Nokia", 0x0002: "Intel", 0x0003: "IBM", 0x0006: "Microsoft",
    0x000A: "Qualcomm (CSR)", 0x000D: "Texas Instruments", 0x000F: "Broadcom",
    0x001D: "Qualcomm", 0x0030: "STMicroelectronics", 0x0046: "MediaTek", 0x004C: "Apple",
    0x0059: "Nordic Semiconductor", 0x005D: "Realtek", 0x0075: "Samsung", 0x0087: "Garmin",
    0x009E: "Bose", 0x00C4: "LG Electronics", 0x00E0: "Google", 0x0118: "Radius Networks",
    0x012D: "Sony", 0x0131: "Cypress", 0x0157: "Huami", 0x0171: "Amazon", 0x02E5: "Espressif",
    0x038F: "Xiaomi", 0x0499: "Ruuvi",
}

UUID16 = {
    0x1800: "Generic Access", 0x1801: "Generic Attribute", 0x180A: "Device Information",
    0x180D: "Heart Rate", 0x180F: "Battery", 0x1809: "Health Thermometer", 0x1812: "HID",
    0x1816: "Cycling Speed/Cadence", 0x1818: "Cycling Power", 0x1819: "Location/Navigation",
    0x181A: "Environmental Sensing", 0x181C: "User Data", 0x1101: "Serial Port",
    0x1105: "OBEX Push", 0x1106: "OBEX File Transfer", 0x1108: "Headset", 0x110A: "Audio Source",
    0x110B: "Audio Sink", 0x110C: "A/V Remote Target", 0x110E: "A/V Remote Control",
    0x1112: "Headset AG", 0x1115: "PANU", 0x1116: "NAP", 0x111E: "Handsfree",
    0x111F: "Handsfree AG", 0x112F: "Phonebook Access", 0x1132: "Message Access",
    0x1200: "PnP Information", 0x1203: "Generic Audio", 0xFEAA: "Eddystone",
    0xFD6F: "Exposure Notification", 0xFE2C: "Google Fast Pair", 0xFEED: "Tile",
    0xFD5A: "Samsung SmartTag", 0xFE9F: "Google", 0xFCD2: "BTHome", 0xFE95: "Xiaomi",
    0xFD44: "Apple (Find My accessory)", 0xFE03: "Amazon",
}

TRACKER_UUIDS = {0xFEED: "Tile tracker", 0xFD5A: "Samsung SmartTag",
                 0xFD44: "Find My accessory"}

APPLE_TYPES = {0x02: "iBeacon", 0x05: "AirDrop", 0x07: "AirPods/Beats", 0x09: "AirPlay target",
               0x0A: "AirPlay source", 0x0C: "Handoff", 0x0D: "Hotspot", 0x0E: "Hotspot",
               0x0F: "Nearby action", 0x10: "Nearby info", 0x12: "Find My"}

MAJOR_CLASS = {0: "Miscellaneous", 1: "Computer", 2: "Phone", 3: "Network AP", 4: "Audio/Video",
               5: "Peripheral", 6: "Imaging", 7: "Wearable", 8: "Toy", 9: "Health",
               31: "Uncategorised"}

APPEARANCE = {0: "Unknown", 1: "Phone", 2: "Computer", 3: "Watch", 4: "Clock", 5: "Display",
              6: "Remote control", 7: "Eyeglasses", 8: "Tag", 9: "Keyring", 10: "Media player",
              11: "Barcode scanner", 12: "Thermometer", 13: "Heart rate sensor",
              14: "Blood pressure", 15: "HID device", 16: "Glucose meter", 17: "Running sensor",
              18: "Cycling sensor", 21: "Control device", 22: "Network device", 23: "Sensor",
              31: "Pulse oximeter", 32: "Weight scale", 33: "Personal mobility",
              37: "Audio sink", 38: "Audio source", 41: "Wearable audio", 42: "Hearing aid"}

URL_SCHEMES = ["http://www.", "https://www.", "http://", "https://"]
URL_EXP = [".com/", ".org/", ".edu/", ".net/", ".info/", ".biz/", ".gov/",
           ".com", ".org", ".edu", ".net", ".info", ".biz", ".gov"]


def uuid16(u):
    u = str(u).lower()
    if u.endswith(BASE_UUID) and u.startswith("0000"):
        return int(u[4:8], 16)
    return None


def uuid_name(u):
    n = uuid16(u)
    if n is None:
        return str(u)
    return f"0x{n:04X} {UUID16.get(n, '')}".strip()


def company(cid):
    return COMPANIES.get(cid, f"Company 0x{cid:04X}")


def _hexs(b, n=24):
    h = bytes(b).hex()
    return h if len(h) <= n * 2 else h[:n * 2] + "…"


def distance(rssi, tx_at_1m, n=2.0):
    """Log-distance path-loss estimate in metres (very approximate indoors)."""
    if rssi is None or tx_at_1m is None:
        return None
    return round(10 ** ((tx_at_1m - rssi) / (10 * n)), 1)


# --------------------------------------------------------------------- beacon decoders
def decode_ibeacon(d):
    if len(d) >= 23 and d[0] == 0x02 and d[1] == 0x15:
        u = d[2:18].hex()
        uuid = f"{u[:8]}-{u[8:12]}-{u[12:16]}-{u[16:20]}-{u[20:]}"
        major, minor = struct.unpack(">HH", bytes(d[18:22]))
        power = struct.unpack("b", bytes(d[22:23]))[0]
        return {"type": "iBeacon", "uuid": uuid, "major": major, "minor": minor, "power": power}
    return None


def decode_altbeacon(d):
    if len(d) >= 24 and d[0] == 0xBE and d[1] == 0xAC:
        bid = bytes(d[2:22]).hex()
        power = struct.unpack("b", bytes(d[22:23]))[0]
        return {"type": "AltBeacon", "id": bid, "power": power}
    return None


def decode_eddystone(d):
    if not d:
        return None
    ft = d[0]
    if ft == 0x00 and len(d) >= 18:
        tx = struct.unpack("b", bytes(d[1:2]))[0]
        return {"type": "Eddystone-UID", "namespace": bytes(d[2:12]).hex(),
                "instance": bytes(d[12:18]).hex(), "power": tx - 41}
    if ft == 0x10 and len(d) >= 3:
        tx = struct.unpack("b", bytes(d[1:2]))[0]
        url = URL_SCHEMES[d[2]] if d[2] < len(URL_SCHEMES) else "?"
        for c in d[3:]:
            url += URL_EXP[c] if c < len(URL_EXP) else chr(c)
        return {"type": "Eddystone-URL", "url": url, "power": tx - 41}
    if ft == 0x20 and len(d) >= 14 and d[1] == 0:
        mv, temp, cnt, secs = struct.unpack(">HhII", bytes(d[2:14]))
        return {"type": "Eddystone-TLM", "battery_mv": mv,
                "temp_c": None if temp == -32768 else round(temp / 256, 1),
                "adv_count": cnt, "uptime_s": secs // 10}
    if ft == 0x40 and len(d) >= 10:
        return {"type": "Eddystone-EID", "eid": bytes(d[2:10]).hex()}
    return {"type": f"Eddystone frame 0x{ft:02x}"}


def classify(p):
    """Returns dict: kind (le|classic|dual), tags [..], beacon dict|None, vendor, label."""
    md = p.get("ManufacturerData") or {}
    sd = p.get("ServiceData") or {}
    uuids = p.get("UUIDs") or []
    tags = []
    beacon = None
    vendor = ""
    for cid, data in md.items():
        vendor = company(cid)
        b = decode_ibeacon(data) if cid == 0x004C else None
        b = b or decode_altbeacon(data)
        if b:
            beacon = b
        if cid == 0x004C and data:
            t = APPLE_TYPES.get(data[0])
            if t and t != "iBeacon":
                tags.append(f"Apple {t}")
            if data[0] == 0x12:
                tags.append("tracker")
        if cid == 0x0006 and data[:1] == b"\x01":
            tags.append("Windows device")
        if cid == 0x0006 and data[:1] == b"\x03":
            tags.append("Swift Pair")
    for u, data in sd.items():
        n = uuid16(u)
        if n == 0xFEAA:
            e = decode_eddystone(data)
            if e:
                beacon = e
        if n in TRACKER_UUIDS:
            tags.append(TRACKER_UUIDS[n])
            tags.append("tracker")
        if n == 0xFD6F:
            tags.append("Exposure Notification")
    for u in uuids:
        n = uuid16(u)
        if n in TRACKER_UUIDS and TRACKER_UUIDS[n] not in tags:
            tags += [TRACKER_UUIDS[n], "tracker"]
    if beacon:
        tags.insert(0, beacon["type"])
    atype = p.get("AddressType", "")
    has_class = "Class" in p
    kind = "dual" if has_class and (md or sd) else ("classic" if has_class else "le")
    if not vendor and atype == "public":
        vendor = N.oui_vendor(p.get("Address", ""))
    if p.get("Class") is not None:
        major = (int(p["Class"]) >> 8) & 0x1F
        dev_type = MAJOR_CLASS.get(major, f"class {major}")
    elif p.get("Appearance") is not None:
        dev_type = APPEARANCE.get(int(p["Appearance"]) >> 6, f"appearance {p['Appearance']}")
    else:
        dev_type = (p.get("Icon") or "").replace("-", " ")
    tags = list(dict.fromkeys(tags))  # dedupe, keep order
    return {"kind": kind, "tags": tags, "beacon": beacon, "vendor": vendor,
            "dev_type": dev_type, "tracker": "tracker" in tags}


def tx_at_1m(p, c):
    b = c.get("beacon")
    if b and b.get("power") is not None:
        return b["power"]
    if p.get("TxPower") is not None:
        return int(p["TxPower"]) - 41
    return None


def details(p, c):
    """Full (label, value) list for the detail screen."""
    kv = []
    add = lambda k, v: kv.append((k, str(v)))
    add("Address", f"{p.get('Address')} ({p.get('AddressType', '?')})")
    if p.get("AddressType") == "random":
        top = int(p.get("Address", "00")[:2], 16) >> 6
        add("Random type", {3: "static", 1: "resolvable private (rotates)",
                            0: "non-resolvable private"}.get(top, "?"))
    if p.get("Name"):
        add("Name", p["Name"])
    if p.get("Alias") and p.get("Alias") != p.get("Name") and \
            p.get("Alias").replace("-", ":") != p.get("Address"):
        add("Alias", p["Alias"])
    add("Radio", {"le": "Bluetooth Low Energy", "classic": "Classic (BR/EDR)",
                  "dual": "Dual mode"}[c["kind"]])
    if c["vendor"]:
        add("Vendor", c["vendor"])
    if c["dev_type"]:
        add("Device type", c["dev_type"])
    if p.get("Class") is not None:
        add("Class", f"0x{int(p['Class']):06x}")
    if p.get("Appearance") is not None:
        add("Appearance", f"0x{int(p['Appearance']):04x}")
    if p.get("TxPower") is not None:
        add("TX power", f"{p['TxPower']} dBm")
    for k in ("Paired", "Bonded", "Trusted", "Connected", "Blocked"):
        if p.get(k):
            add(k, "yes")
    b = c.get("beacon")
    if b:
        kv.append(("", ""))
        kv.append(("── " + b["type"], ""))
        for k, v in b.items():
            if k in ("type", "tlm") or b["type"] == "Eddystone-TLM":
                continue
            add(k.replace("_", " ").capitalize() if k != "uuid" else "UUID",
                f"{v} dBm @1m" if k == "power" else v)
        t = b.get("tlm") or (b if b["type"] == "Eddystone-TLM" else None)
        if t:
            add("Battery", f"{t['battery_mv']} mV")
            add("Temperature", f"{t['temp_c']} °C" if t["temp_c"] is not None else "n/a")
            add("Adverts sent", t["adv_count"])
            add("Uptime", f"{t['uptime_s'] // 86400}d {t['uptime_s'] % 86400 // 3600}h")
    uuids = p.get("UUIDs") or []
    if uuids:
        kv.append(("", ""))
        kv.append((f"── Services ({len(uuids)})", ""))
        for u in uuids:
            add("", uuid_name(u))
    md = p.get("ManufacturerData") or {}
    for cid, data in md.items():
        kv.append(("", ""))
        kv.append(("── Manufacturer data", ""))
        add("Company", f"{company(cid)} (0x{cid:04X})")
        if cid == 0x004C and data:
            add("Apple type", APPLE_TYPES.get(data[0], f"0x{data[0]:02x}"))
        add("Data", _hexs(data))
    sd = p.get("ServiceData") or {}
    for u, data in sd.items():
        kv.append(("", ""))
        kv.append(("── Service data", ""))
        add("Service", uuid_name(u))
        add("Data", _hexs(data))
    return kv



# --------------------------------------------------------------------- adapters
def classify_adapter(devpath, driver=""):
    """'usb' for dongles, 'onboard' for UART/SDIO-attached radios (Pi 3B: serial0), else 'other'."""
    p = devpath or ""
    if "/usb" in p:
        return "usb"
    if "serial" in p or "uart" in p or "mmc" in p or driver.startswith("hci_uart"):
        return "onboard"
    return "other"


def adapter_bus(hci, sysroot="/sys/class/bluetooth"):
    base = os.path.join(sysroot, hci)
    dev = os.path.realpath(base + "/device") if os.path.exists(base + "/device") else ""
    drv = os.path.basename(os.path.realpath(base + "/device/driver")) \
        if os.path.exists(base + "/device/driver") else ""
    return classify_adapter(dev, drv)


def adapter_label(a):
    return {"usb": "USB", "onboard": "Onboard", "other": "Adapter"}[a["bus"]] + " " + a["hci"]


def choose_adapter(adapters, pref="auto"):
    """pref: 'auto' (USB dongle if present, else onboard) or an adapter MAC address.
    Returns (adapter|None, note)."""
    if not adapters:
        return None, "no adapter"
    if pref and pref != "auto":
        for a in adapters:
            if a["address"].upper() == pref.upper():
                return a, ""
        note = f"{pref} not present, using auto"
    else:
        note = ""
    usb = [a for a in adapters if a["bus"] == "usb"]
    return (usb or adapters)[0], note


def list_adapters():
    """Adapters known to BlueZ: [{path, hci, address, name, bus, powered}]. Needs python3-dbus."""
    try:
        import dbus
        bus = dbus.SystemBus()
        om = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        objs = om.GetManagedObjects()
    except Exception:
        return []
    return _adapters_from_objects(objs)


def _adapters_from_objects(objs):
    out = []
    for path, ifs in objs.items():
        a = ifs.get("org.bluez.Adapter1")
        if a is None:
            continue
        hci = str(path).split("/")[-1]
        out.append({"path": str(path), "hci": hci, "address": str(a.get("Address", "?")),
                    "name": str(a.get("Name", hci)), "powered": bool(a.get("Powered", False)),
                    "bus": adapter_bus(hci)})
    out.sort(key=lambda a: a["hci"])
    return out

# --------------------------------------------------------------------- BlueZ scanner
def _py(v):
    """Convert dbus types into plain Python."""
    try:
        import dbus
    except ImportError:
        return v
    if isinstance(v, dbus.Array):
        if v.signature == "y":
            return bytes(v)
        return [_py(x) for x in v]
    if isinstance(v, dbus.Dictionary):
        return {_py(k): _py(x) for k, x in v.items()}
    if isinstance(v, dbus.Boolean):
        return bool(v)
    if isinstance(v, (dbus.Int16, dbus.Int32, dbus.Int64, dbus.UInt16, dbus.UInt32,
                      dbus.UInt64, dbus.Byte)):
        return int(v)
    if isinstance(v, (dbus.String, dbus.ObjectPath)):
        return str(v)
    return v


def device_path(adapter_path, address):
    return f"{adapter_path}/dev_{address.upper().replace(':', '_')}"


class Device:
    def __init__(self, props):
        self.props = props
        self.first = self.last = time.time()
        self.rssi_hist = [(self.first, props["RSSI"])] if props.get("RSSI") is not None else []
        self.updates = 1
        self.cls = classify(props)

    def update(self, props):
        old = self.props
        self.props = props
        rssi = props.get("RSSI")
        changed = (rssi != old.get("RSSI") or props.get("ManufacturerData") != old.get("ManufacturerData")
                   or props.get("ServiceData") != old.get("ServiceData"))
        if changed:
            self.last = time.time()
            self.updates += 1
            if rssi is not None:
                self.rssi_hist = (self.rssi_hist + [(self.last, rssi)])[-300:]
            prev = self.cls.get("beacon")
            self.cls = classify(props)
            self._merge_eddystone(prev)
        return changed

    def _merge_eddystone(self, prev):
        """Eddystone beacons rotate UID/URL and TLM frames; BlueZ only keeps the latest one."""
        cur = self.cls.get("beacon")
        if not prev or not cur or not prev["type"].startswith("Eddystone"):
            return
        if cur["type"] == "Eddystone-TLM" and prev["type"] != "Eddystone-TLM":
            merged = dict(prev)
            merged["tlm"] = cur
            self.cls["beacon"] = merged
            self.cls["tags"] = [merged["type"]] + [t for t in self.cls["tags"] if t != cur["type"]]
        elif cur["type"] != "Eddystone-TLM" and "tlm" in prev:
            cur["tlm"] = prev["tlm"]

    @property
    def rssi(self):
        return self.props.get("RSSI")

    @property
    def name(self):
        n = self.props.get("Name")
        if n:
            return n
        a = self.props.get("Alias", "")
        return a if a and a.replace("-", ":").upper() != self.props.get("Address", "").upper() else ""

    @property
    def address(self):
        return self.props.get("Address", "?")


class BtScanner(threading.Thread):
    BLUEZ = "org.bluez"

    def __init__(self, transport="auto", adapter_pref="auto"):
        super().__init__(daemon=True)
        self.transport = transport
        self.pref = adapter_pref
        self.adapters = []
        self.note = ""
        self.devices = {}        # address -> Device
        self.error = None
        self.adapter = None      # dict: path, Address, Name
        self.cancel = False
        self.version = 0
        self.started = time.time()
        self.status = "starting"
        self.focus = None        # address polled several times a second by the Find screen

    def stop(self):
        self.cancel = True

    def _ingest(self, p):
        addr = p.get("Address")
        if not addr:
            return
        if addr in self.devices:
            if self.devices[addr].update(p):
                self.version += 1
        elif p.get("RSSI") is not None:   # seen during this scan, not just cached
            self.devices[addr] = Device(p)
            self.version += 1

    def _fail(self, msg):
        self.error = msg
        self.status = "error"
        self.version += 1

    def run(self):
        try:
            import dbus
        except ImportError:
            return self._fail("python3-dbus not installed (re-run install.sh)")
        try:
            bus = dbus.SystemBus()
            om = dbus.Interface(bus.get_object(self.BLUEZ, "/"), "org.freedesktop.DBus.ObjectManager")
            objs = om.GetManagedObjects()
        except dbus.DBusException as e:
            return self._fail("BlueZ not running: " + e.get_dbus_name().split(".")[-1] +
                              " (sudo systemctl enable --now bluetooth)")
        self.adapters = _adapters_from_objects(objs)
        chosen, self.note = choose_adapter(self.adapters, self.pref)
        if not chosen:
            return self._fail("No Bluetooth adapter found (check 'rfkill list' / hciuart / dongle)")
        apath = chosen["path"]
        self.adapter = dict(chosen, label=adapter_label(chosen))
        self.version += 1
        obj = bus.get_object(self.BLUEZ, apath)
        props = dbus.Interface(obj, "org.freedesktop.DBus.Properties")
        adapter = dbus.Interface(obj, "org.bluez.Adapter1")
        try:
            if not props.Get("org.bluez.Adapter1", "Powered"):
                N.sh(["rfkill", "unblock", "bluetooth"], 5)
                props.Set("org.bluez.Adapter1", "Powered", dbus.Boolean(True))
                time.sleep(1)
        except dbus.DBusException as e:
            return self._fail("Cannot power on adapter: " + str(e).split(":")[-1].strip())
        try:
            adapter.SetDiscoveryFilter({"Transport": dbus.String(self.transport),
                                        "DuplicateData": dbus.Boolean(True)})
        except dbus.DBusException:
            pass
        try:
            adapter.StartDiscovery()
        except dbus.DBusException as e:
            if "InProgress" not in e.get_dbus_name():
                return self._fail("Discovery failed: " + e.get_dbus_name().split(".")[-1])
        self.status = "scanning"
        self.version += 1
        next_full = 0
        try:
            while not self.cancel:
                if time.time() >= next_full:
                    next_full = time.time() + 1
                    for path, ifs in om.GetManagedObjects().items():
                        if not str(path).startswith(apath + "/"):
                            continue
                        d = ifs.get("org.bluez.Device1")
                        if d is None:
                            continue
                        self._ingest(_py(dict(d)))
                elif self.focus and self.focus in self.devices:
                    # Find mode: read just the target between full sweeps, for a livelier meter
                    try:
                        dp = dbus.Interface(bus.get_object(self.BLUEZ, device_path(apath, self.focus)),
                                            "org.freedesktop.DBus.Properties")
                        self._ingest(_py(dict(dp.GetAll("org.bluez.Device1"))))
                    except dbus.DBusException:
                        pass        # device object can vanish briefly; the full sweep recovers
                for _ in range(2 if self.focus else 10):
                    if self.cancel:
                        break
                    time.sleep(0.1)
        except dbus.DBusException as e:
            self._fail("D-Bus error: " + e.get_dbus_name())
        finally:
            try:
                adapter.StopDiscovery()
            except Exception:
                pass
            if self.status == "scanning":
                self.status = "stopped"
            self.version += 1
