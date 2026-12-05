"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, struct, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon.tools import bluetooth as B

    U = lambda n: f"0000{n:04x}-0000-1000-8000-00805f9b34fb"
    UUID = bytes.fromhex("f7826da64fa24e988024bc5b71e0893e")

    SAMPLES = {
        "ibeacon": {"Address": "DC:0D:30:11:22:33", "AddressType": "public", "RSSI": -62,
                    "ManufacturerData": {0x004C: bytes([0x02, 0x15]) + UUID + struct.pack(">HHb", 100, 7, -59)}},
        "eddy_uid": {"Address": "C2:00:00:00:00:01", "AddressType": "random", "RSSI": -70,
                     "ServiceData": {U(0xFEAA): bytes([0x00, 0xEE]) + bytes(range(10)) + bytes(range(6)) + b"\0\0"},
                     "UUIDs": [U(0xFEAA)]},
        "eddy_tlm": {"Address": "C2:00:00:00:00:01", "AddressType": "random", "RSSI": -71,
                     "ServiceData": {U(0xFEAA): bytes([0x20, 0x00]) + struct.pack(">HhII", 2950, 22 * 256 + 128, 12345, 864000)},
                     "UUIDs": [U(0xFEAA)]},
        "eddy_url": {"Address": "C2:00:00:00:00:02", "AddressType": "random", "RSSI": -55,
                     "ServiceData": {U(0xFEAA): bytes([0x10, 0xEB, 0x03]) + b"example" + bytes([0x07]) + b"/lobby"}},
        "altbeacon": {"Address": "D0:00:00:00:00:03", "AddressType": "random", "RSSI": -80,
                      "ManufacturerData": {0x0118: bytes([0xBE, 0xAC]) + bytes(20) + struct.pack("b", -60) + b"\0"}},
        "findmy": {"Address": "F4:11:22:33:44:55", "AddressType": "random", "RSSI": -58,
                   "ManufacturerData": {0x004C: bytes([0x12, 0x19, 0x10]) + bytes(25)}},
        "tile": {"Address": "E6:01:02:03:04:05", "AddressType": "random", "RSSI": -77,
                 "ServiceData": {U(0xFEED): bytes(10)}, "UUIDs": [U(0xFEED)]},
        "phone": {"Address": "A4:C3:F0:85:AC:2D", "AddressType": "public", "RSSI": -66, "Name": "Pixel 8",
                  "Alias": "Pixel 8", "Class": 0x5A020C, "Icon": "phone",
                  "UUIDs": [U(0x1105), U(0x110A), U(0x111F), U(0x1112)]},
        "windows": {"Address": "70:00:00:00:00:09", "AddressType": "random", "RSSI": -60,
                    "ManufacturerData": {0x0006: bytes([0x01, 0x09, 0x20, 0x02]) + bytes(20)}},
        "hrm": {"Address": "E0:00:00:00:00:0A", "AddressType": "random", "RSSI": -68, "Name": "HRM-Pro",
                "Appearance": 0x0341, "TxPower": 4, "UUIDs": [U(0x180D), U(0x180F)]},
    }

    c = {k: B.classify(v) for k, v in SAMPLES.items()}
    for k, v in c.items():
        print(f"  {k:<10} kind={v['kind']:<7} tags={v['tags']} vendor={v['vendor']!r} type={v['dev_type']!r}")

    ib = c["ibeacon"]["beacon"]
    assert ib["type"] == "iBeacon" and ib["uuid"] == "f7826da6-4fa2-4e98-8024-bc5b71e0893e"
    assert ib["major"] == 100 and ib["minor"] == 7 and ib["power"] == -59
    assert c["ibeacon"]["vendor"] == "Apple"
    assert c["eddy_uid"]["beacon"]["type"] == "Eddystone-UID" and c["eddy_uid"]["beacon"]["power"] == -18 - 41
    assert c["eddy_url"]["beacon"]["url"] == "https://example.com/lobby", c["eddy_url"]["beacon"]
    t = c["eddy_tlm"]["beacon"]
    assert t["battery_mv"] == 2950 and t["temp_c"] == 22.5 and t["adv_count"] == 12345 and t["uptime_s"] == 86400
    assert c["altbeacon"]["beacon"]["type"] == "AltBeacon" and c["altbeacon"]["vendor"] == "Radius Networks"
    assert c["findmy"]["tracker"] and "Apple Find My" in c["findmy"]["tags"]
    assert c["tile"]["tracker"] and "Tile tracker" in c["tile"]["tags"]
    assert c["phone"]["kind"] == "classic" and c["phone"]["dev_type"] == "Phone"
    assert "Windows device" in c["windows"]["tags"]
    assert c["hrm"]["dev_type"] == "Heart rate sensor"
    assert B.distance(-59, -59) == 1.0 and B.distance(-79, -59) == 10.0
    assert B.tx_at_1m(SAMPLES["hrm"], c["hrm"]) == -37

    # Eddystone UID -> TLM rotation keeps both decoded on one device
    d = B.Device(SAMPLES["eddy_uid"])
    assert d.update(SAMPLES["eddy_tlm"])
    b = d.cls["beacon"]
    assert b["type"] == "Eddystone-UID" and b["tlm"]["battery_mv"] == 2950, b
    assert d.update(SAMPLES["eddy_uid"]) and d.cls["beacon"]["tlm"]["temp_c"] == 22.5
    assert d.updates == 3 and len(d.rssi_hist) == 3
    assert not d.update(dict(SAMPLES["eddy_uid"]))   # identical -> no change

    kv = dict((k, v) for k, v in B.details(d.props, d.cls))
    assert kv["Battery"] == "2950 mV" and kv["Namespace"] == bytes(range(10)).hex(), kv
    kv = B.details(SAMPLES["phone"], c["phone"])
    print("  phone details:", kv[:6], "...")
    assert ("", "0x1105 OBEX Push") in kv
    assert dict(B.details(SAMPLES["findmy"], c["findmy"]))["Random type"] == "static"

    # ---- adapter selection
    import shutil
    ONB = "/sys/devices/platform/soc/3f201000.serial/serial0/serial0-0"          # Pi 3B onboard (UART)
    USB = "/sys/devices/platform/soc/3f980000.usb/usb1/1-1/1-1.4/1-1.4:1.0"     # USB dongle
    assert B.classify_adapter(ONB) == "onboard" and B.classify_adapter(USB) == "usb"
    assert B.classify_adapter("", "hci_uart_bcm") == "onboard" and B.classify_adapter("") == "other"
    R = "/tmp/fakebt"
    shutil.rmtree(R, ignore_errors=True)
    for hci, path, drv in [("hci0", ONB, "hci_uart_bcm"), ("hci1", USB, "btusb")]:
        d = R + "/devices" + path.replace("/sys/devices", "")
        os.makedirs(d); os.makedirs(R + "/drivers/" + drv, exist_ok=True)
        os.symlink(R + "/drivers/" + drv, d + "/driver")
        os.makedirs(f"{R}/class/{hci}"); os.symlink(d, f"{R}/class/{hci}/device")
    assert B.adapter_bus("hci0", R + "/class") == "onboard" and B.adapter_bus("hci1", R + "/class") == "usb"
    onb = {"hci": "hci0", "address": "B8:27:EB:00:00:01", "bus": "onboard", "path": "/org/bluez/hci0"}
    usb = {"hci": "hci1", "address": "00:1A:7D:DA:71:13", "bus": "usb", "path": "/org/bluez/hci1"}
    assert B.choose_adapter([onb, usb])[0] is usb                       # auto prefers USB
    assert B.choose_adapter([onb])[0] is onb                            # no dongle -> onboard
    assert B.choose_adapter([onb, usb], "b8:27:eb:00:00:01")[0] is onb  # explicit (case-insensitive)
    a, note = B.choose_adapter([onb], "00:1A:7D:DA:71:13")              # chosen dongle unplugged
    assert a is onb and "not present" in note
    assert B.choose_adapter([], "auto") == (None, "no adapter")
    assert B.adapter_label(usb) == "USB hci1" and B.adapter_label(onb) == "Onboard hci0"
    print("bluetooth: ALL PASS")


if __name__ == "__main__":
    main()
