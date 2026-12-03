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
    GB = ("global\ncountry GB: DFS-ETSI\n\t(2400 - 2483 @ 40), (N/A, 20), (N/A)\n"
          "\t(5150 - 5250 @ 80), (N/A, 23), (N/A), NO-OUTDOOR, AUTO-BW\n"
          "\t(5250 - 5350 @ 80), (N/A, 20), (0 ms), NO-OUTDOOR, DFS, AUTO-BW\n"
          "\t(5470 - 5730 @ 160), (N/A, 26), (0 ms), DFS\n"
          "\t(5725 - 5850 @ 80), (N/A, 23), (N/A), NO-OUTDOOR, AUTO-BW\n")
    ranges = W.parse_iw_reg_ranges(GB)
    assert [5725.0, 5850.0] in ranges and len(ranges) == 5, ranges
    ap = W.AP_CHANNELS_5
    # USB adapter: every AP channel enabled, UNII-4 disabled -> nothing to warn about.
    usb = {"5 GHz": {"enabled": list(ap), "disabled": [169, 173, 177]}}
    assert W.unscannable(usb, ranges) == []
    # Radio that does not offer UNII-3 at all (absent, not just disabled) -> warned.
    no3 = {"5 GHz": {"enabled": [c for c in ap if c < 149], "disabled": []}}
    assert W.unscannable(no3, ranges) == [149, 153, 157, 161, 165]
    # Country that does not permit a channel -> not the adapter's fault.
    assert W.unscannable(no3, [[5150, 5730]]) == []
    assert W.blocked_channels({"unscannable": {"5 GHz": [149]}, "channels": usb}) == [149]
    # 1.2.8 record (no unscannable): disabled limited to AP channels.
    assert W.blocked_channels({"channels": usb}) == []
    # Pi 4 onboard (brcmfmac) in GB, as captured on the unit: the radio's own table is 99.
    PI = ("global\ncountry GB: DFS-ETSI\n\t(2400 - 2483 @ 40), (N/A, 20), (N/A)\n"
          "\t(5150 - 5250 @ 80), (N/A, 23), (N/A), NO-OUTDOOR, AUTO-BW\n"
          "\t(5250 - 5350 @ 80), (N/A, 20), (0 ms), NO-OUTDOOR, DFS, AUTO-BW\n"
          "\t(5470 - 5730 @ 160), (N/A, 26), (0 ms), DFS\n"
          "\t(5725 - 5850 @ 80), (N/A, 23), (N/A), NO-OUTDOOR\n"
          "\t(5925 - 6425 @ 320), (N/A, 23), (N/A), NO-OUTDOOR\n"
          "\t(57000 - 71000 @ 2160), (N/A, 40), (N/A)\n\n"
          "phy#0\ncountry 99: DFS-UNSET\n\t(2402 - 2482 @ 40), (6, 20), (N/A)\n"
          "\t(2474 - 2494 @ 20), (6, 20), (N/A)\n\t(5140 - 5360 @ 160), (6, 20), (N/A)\n"
          "\t(5460 - 5860 @ 160), (6, 20), (N/A)\n")
    assert W.parse_iw_reg(PI, "phy0") == "GB" and W.parse_iw_phy_country(PI, "phy0") == "99"
    assert [5725.0, 5850.0] in W.parse_iw_reg_ranges(PI, "phy0")
    assert W.parse_iw_phy_country(REG, "phy1") == "" and W.parse_iw_reg(REG, "phy1") == "US"
    from unittest.mock import patch
    pi_ch = {"5 GHz": {"enabled": list(ap), "disabled": []}}
    with patch.object(W.N, "iface_details", return_value={"label": "Onboard Wi-Fi", "bus": "onboard",
                                                          "driver": "brcmfmac", "product": ""}), \
         patch.object(W.N, "readf", return_value="DC:A6:32:00:11:22"), \
         patch.object(W, "adapter_caps", return_value={"channels": pi_ch, "std": "Wi-Fi 5", "band_text": "2.4/5 GHz"}), \
         patch.object(W, "_reg_get", return_value=(PI, "phy0")):
        ident = W.adapter_identity("wlan0")
    assert ident["country"] == "GB" and ident["radio_country"] == "99" and ident["mac"] == "dc:a6:32:00:11:22"
    assert ident["unscannable"] == {"5 GHz": [149, 153, 157, 161, 165]} and ident["unscannable_reason"] == "firmware", ident
    with patch.object(W.N, "iface_details", return_value={"driver": "mt7921u"}), \
         patch.object(W.N, "readf", return_value=""), \
         patch.object(W, "adapter_caps", return_value={"channels": usb}), \
         patch.object(W, "_reg_get", return_value=(GB, "phy1")):
        ident = W.adapter_identity("wlan1")
    assert ident["unscannable"] == {"5 GHz": []} and "unscannable_reason" not in ident and "radio_country" not in ident
    print("wifi6: ALL PASS")


if __name__ == "__main__":
    main()
