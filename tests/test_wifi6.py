"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon.tools import wifi as W

    def phy(bands):
        out = "Wiphy phy0\n\twiphy index: 0\n\tmax # scan SSIDs: 10\n"
        for i, (caps, freqs) in bands.items():
            out += f"\tBand {i}:\n"
            for c in caps:
                out += f"\t\t{c}\n\t\t\tsome detail\n"
            out += "\t\tBitrates (non-HT):\n\t\t\t* 6.0 Mbps\n\t\t\t* 54.0 Mbps\n\t\tFrequencies:\n"
            for f, dis in freqs:
                out += f"\t\t\t* {f:.1f} MHz [{W.freq_to_channel(f)}] " + ("(disabled)\n" if dis else "(20.0 dBm)\n")
        return out + "\tSupported commands:\n\t\t * new_interface\n"

    HT = ["Capabilities: 0x1062", "HT TX/RX MCS rate indexes supported: 0-7"]
    VHT = HT + ["VHT Capabilities (0x0f8259b2):"]
    HE = VHT + ["HE Iftypes: managed", "HE MAC Capabilities (0x0008...):"]
    EHT = HE + ["EHT Iftypes: managed"]
    g24 = [(2412 + 5 * i, i >= 13) for i in range(13)] + [(2484, True)]
    g5 = [(5180 + 20 * i, False) for i in range(8)] + [(5745, False), (5765, False)]
    g6 = [(5955 + 20 * i, i > 4) for i in range(12)]
    g6_off = [(5955 + 20 * i, True) for i in range(12)]

    pi3 = W.parse_iw_phy(phy({1: (HT, g24)}))
    pi4 = W.parse_iw_phy(phy({1: (HT, g24), 2: (VHT, g5)}))
    mt = W.parse_iw_phy(phy({1: (HE, g24), 2: (HE, g5), 4: (HE, g6)}))
    blocked = W.parse_iw_phy(phy({1: (HE, g24), 2: (HE, g5), 4: (HE, g6_off)}))
    be = W.parse_iw_phy(phy({1: (EHT, g24), 2: (EHT, g5), 4: (EHT, g6)}))
    for n, c in (("pi3", pi3), ("pi4", pi4), ("mt7921", mt), ("6E blocked", blocked), ("wifi7", be)):
        print(f"  {n:<11} {c['summary']}")
    assert pi3["summary"] == "Wi-Fi 4 · 2.4 GHz" and not pi3["six_ghz"]
    assert pi3["bands"]["2.4 GHz"] == {"enabled": 13, "total": 14}
    assert pi4["summary"] == "Wi-Fi 5 · 2.4/5 GHz"
    assert mt["summary"] == "Wi-Fi 6E · 2.4/5/6 GHz" and mt["six_ghz_usable"] and mt["bands"]["6 GHz"]["enabled"] == 5
    assert blocked["summary"] == "Wi-Fi 6E · 2.4/5 GHz (6 GHz blocked by country setting)" and not blocked["six_ghz_usable"]
    assert be["summary"] == "Wi-Fi 7 · 2.4/5/6 GHz"

    SCAN = """BSS aa:00:00:00:00:01(on wlan1)
\tfreq: 5975.0
\tsignal: -52.00 dBm
\tSSID: OfficeNet
\tRSN:\t * Version: 1
\t\t * Authentication suites: SAE
\tHE capabilities:
\t\tHE MAC Capabilities (0x...)
\tHE operation:
\t\t * 6 GHz Operation Information
\t\t\t * channel width: 160 MHz
BSS aa:00:00:00:00:02(on wlan1)
\tfreq: 5180
\tsignal: -58.00 dBm
\tSSID: OfficeNet
\tRSN:\t * Version: 1
\t\t * Authentication suites: PSK SAE
\tHT capabilities:
\tVHT capabilities:
\tHE capabilities:
\tEHT capabilities:
BSS aa:00:00:00:00:03(on wlan1)
\tfreq: 2437
\tsignal: -61.00 dBm
\tSSID: OfficeNet
\tRSN:\t * Version: 1
\t\t * Authentication suites: PSK SAE
\tHT capabilities:
\tHE capabilities:
BSS aa:00:00:00:00:04(on wlan1)
\tfreq: 5500
\tsignal: -70.00 dBm
\tSSID: OldAP
\tRSN:\t * Version: 1
\t\t * Authentication suites: PSK
\tHT capabilities:
\tVHT capabilities:
BSS aa:00:00:00:00:05(on wlan1)
\tfreq: 2412
\tsignal: -75.00 dBm
\tSSID: Printer
\tcapability: ESS (0x0001)
\tHT capabilities:
BSS aa:00:00:00:00:06(on wlan1)
\tfreq: 2462
\tsignal: -80.00 dBm
\tSSID: Ancient
\tcapability: ESS Privacy (0x0011)
"""
    nets = W.parse_iw_scan(SCAN)
    for n in nets:
        print(f"  {n['ssid']:<10} ch{n['channel']:<4} {n['band']:<8} gen={n['gen']} {n['std']:<9} w{n['width']} {n['security']}")
    std = [n["std"] for n in nets]
    assert std == ["Wi-Fi 6E", "Wi-Fi 7", "Wi-Fi 6", "Wi-Fi 5", "Wi-Fi 4", "802.11b/g"], std
    assert nets[0]["band"] == "6 GHz" and nets[0]["channel"] == 5 and nets[0]["width"] == 160 and nets[0]["security"] == "WPA3"
    g = W.group_by_ssid(nets)
    assert g[0]["ssid"] == "OfficeNet" and g[0]["std"] == "Wi-Fi 7" and g[0]["bands"] == ["2.4 GHz", "5 GHz", "6 GHz"]
    lk = W.parse_iw_link("Connected to aa:00:00:00:00:01 (on wlan1)\n\tSSID: OfficeNet\n\tfreq: 5975.0\n\tsignal: -52 dBm\n"
                         "\ttx bitrate: 1200.9 MBit/s 160MHz HE-MCS 11 HE-NSS 2 HE-GI 0 HE-DCM 0\n")
    assert lk["gen"] == 6 and lk["std"] == "Wi-Fi 6E" and lk["band"] == "6 GHz", lk
    assert W.parse_iw_link("Connected to aa:00:00:00:00:02 (on wlan0)\n\tfreq: 5180\n\ttx bitrate: 433.3 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 1\n")["std"] == "Wi-Fi 5"
    assert W.parse_iw_link("Connected to aa:00:00:00:00:02 (on wlan0)\n\tfreq: 2437\n\ttx bitrate: 72.2 MBit/s MCS 7 short GI\n")["std"] == "Wi-Fi 4"
    # Per-channel scan availability (Pi 4 onboard radio in GB blocks UNII-3).
    pi4gb = W.parse_iw_phy(phy({1: (HT, g24), 2: (VHT, [(5180, False), (5200, False), (5720, True),
                                                       (5745, True), (5765, True), (5785, True)])}))
    assert pi4gb["channels"]["5 GHz"] == {"enabled": [36, 40], "disabled": [144, 149, 153, 157]}, pi4gb["channels"]
    assert pi4gb["channels"]["2.4 GHz"]["disabled"] == [14]
    assert W.channel_ranges([144, 149, 153, 157, 161, 165]) == "144, 149–165"
    assert W.channel_ranges([1, 2, 3, 6, 36, 40, 44, 100]) == "1–3, 6, 36–44, 100"
    assert W.blocked_channels({"channels": pi4gb["channels"]}) == [144, 149, 153, 157]
    assert W.blocked_channels({"iface": "wlan0"}) == []
    REG = ("global\ncountry GB: DFS-ETSI\n\t(2400 - 2483 @ 40), (N/A, 20), (N/A)\n\n"
           "phy#1 (self-managed)\ncountry US: DFS-FCC\n\t(2402 - 2472 @ 40), (N/A, 30), (N/A)\n")
    assert W.parse_iw_reg(REG, "phy0") == "GB" and W.parse_iw_reg(REG, "phy1") == "US"
    assert W.parse_iw_reg("global\ncountry 00: DFS-UNSET\n") == "00" and W.parse_iw_reg("") == ""
    print("wifi6: ALL PASS")


if __name__ == "__main__":
    main()
