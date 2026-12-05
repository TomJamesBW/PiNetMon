"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon.tools import wifi as W

    IW_SCAN = """BSS 3c:84:6a:11:22:33(on wlan0) -- associated
\tlast seen: 1234.567s [boottime]
\tTSF: 123456 usec (0d, 00:00:00)
\tfreq: 2437.0
\tbeacon interval: 100 TUs
\tcapability: ESS Privacy ShortSlotTime (0x0411)
\tsignal: -47.00 dBm
\tlast seen: 20 ms ago
\tSSID: OfficeNet
\tSupported rates: 1.0* 2.0* 5.5* 11.0* 6.0 9.0 12.0 18.0
\tDS Parameter set: channel 6
\tRSN:\t * Version: 1
\t\t * Group cipher: CCMP
\t\t * Pairwise ciphers: CCMP
\t\t * Authentication suites: PSK SAE
\t\t * Capabilities: 16-PTKSA-RC 1-GTKSA-RC (0x000c)
\tBSS Load:
\t\t * station count: 7
\t\t * channel utilisation: 77/255
\t\t * available admission capacity: 0 [*32us]
\tHT operation:
\t\t * primary channel: 6
\t\t * secondary channel offset: no secondary
\t\t * STA channel width: 20 MHz
BSS 3c:84:6a:11:22:44(on wlan0)
\tfreq: 2412
\tcapability: ESS Privacy (0x0011)
\tsignal: -71.00 dBm
\tSSID: OfficeNet
\tRSN:\t * Version: 1
\t\t * Authentication suites: PSK
BSS aa:bb:cc:00:00:01(on wlan0)
\tfreq: 2462
\tcapability: ESS (0x0001)
\tsignal: -80.00 dBm
\tSSID: Guest\\x20WiFi
BSS aa:bb:cc:00:00:02(on wlan0)
\tfreq: 5180
\tcapability: ESS Privacy (0x0011)
\tsignal: -63.00 dBm
\tSSID: Corp
\tRSN:\t * Version: 1
\t\t * Authentication suites: IEEE 802.1X
\tHT operation:
\t\t * secondary channel offset: above
\tVHT operation:
\t\t * channel width: 1 (80 MHz)
BSS aa:bb:cc:00:00:03(on wlan0)
\tfreq: 2437
\tcapability: ESS Privacy (0x0011)
\tsignal: -85.00 dBm
\tSSID: 
\tWPA:\t * Version: 1
\t\t * Authentication suites: PSK
"""
    nets = W.parse_iw_scan(IW_SCAN)
    for n in nets:
        print(f"  {n['bssid']} {n['ssid']!r:<18} ch{n['channel']:<3} {n['band']} {n['signal']} {n['security']:<10} w{n['width']} st={n['stations']} util={n['util']} assoc={n['associated']}")
    a = nets[0]
    assert a["associated"] and a["channel"] == 6 and a["signal"] == -47 and a["security"] == "WPA2/WPA3"
    assert a["stations"] == 7 and a["util"] == 30
    assert nets[1]["security"] == "WPA2" and nets[1]["channel"] == 1
    assert nets[2]["security"] == "Open" and nets[2]["ssid"] == "Guest WiFi"
    assert nets[3]["security"] == "WPA2-Ent" and nets[3]["channel"] == 36 and nets[3]["width"] == 80 and nets[3]["band"] == "5 GHz"
    assert nets[4]["security"] == "WPA" and nets[4]["ssid"] == ""
    g = W.group_by_ssid(nets)
    print("  groups:", [(x["label"], len(x["aps"]), x["connected"]) for x in g])
    assert g[0]["ssid"] == "OfficeNet" and g[0]["connected"] and len(g[0]["aps"]) == 2
    assert g[0]["channels"] == [1, 6]

    NM = """*:3C\\:84\\:6A\\:11\\:22\\:33:OfficeNet:6:2437 MHz:88:WPA2 WPA3
 :AA\\:BB\\:CC\\:00\\:00\\:01:Guest WiFi:11:2462 MHz:30:
 :AA\\:BB\\:CC\\:00\\:00\\:02:Corp:36:5180 MHz:60:WPA2 802.1X"""
    nm = W.parse_nmcli_scan(NM)
    print("  nmcli:", [(n["bssid"], n["ssid"], n["channel"], n["signal"], n["security"], n["associated"]) for n in nm])
    assert nm[0]["bssid"] == "3c:84:6a:11:22:33" and nm[0]["associated"] and nm[0]["security"] == "WPA2/WPA3"
    assert nm[1]["security"] == "Open" and nm[2]["security"] == "WPA2-Ent" and nm[0]["signal"] == -56

    LINK = """Connected to 3c:84:6a:11:22:33 (on wlan0)
\tSSID: OfficeNet
\tfreq: 2437.0
\tRX: 1234567 bytes (8910 packets)
\tTX: 234567 bytes (1234 packets)
\tsignal: -48 dBm
\trx bitrate: 65.0 MBit/s MCS 7
\ttx bitrate: 72.2 MBit/s MCS 7 short GI
"""
    lk = W.parse_iw_link(LINK)
    print("  link:", lk)
    assert lk["connected"] and lk["ssid"] == "OfficeNet" and lk["channel"] == 6 and lk["signal"] == -48
    assert W.parse_iw_link("Not connected.")["connected"] is False
    assert [W.freq_to_channel(f) for f in (2412, 2472, 2484, 5180, 5825, 5955)] == [1, 13, 14, 36, 165, 1]
    print("wifi: ALL PASS")


if __name__ == "__main__":
    main()
