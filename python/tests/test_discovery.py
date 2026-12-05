"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import sys
    sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), ".."))
    import logging
    logging.getLogger("scapy").setLevel(logging.ERROR)
    from scapy.all import Ether, Dot3, Dot1Q, LLC, SNAP, STP, raw
    from scapy.contrib.lldp import (LLDPDUChassisID, LLDPDUPortID, LLDPDUTimeToLive,
                                    LLDPDUPortDescription, LLDPDUSystemName,
                                    LLDPDUSystemDescription, LLDPDUSystemCapabilities,
                                    LLDPDUManagementAddress, LLDPDUGenericOrganisationSpecific,
                                    LLDPDUEndOfLLDPDU)
    from scapy.contrib.cdp import (CDPv2_HDR, CDPMsgDeviceID, CDPMsgPortID, CDPMsgPlatform,
                                   CDPMsgSoftwareVersion, CDPMsgNativeVLAN, CDPMsgDuplex,
                                   CDPMsgVoIPVLANReply, CDPMsgAddr, CDPAddrRecordIPv4,
                                   CDPMsgCapabilities, CDPMsgPower)
    from scapy.contrib.dtp import DTP, DTPDomain, DTPStatus, DTPType, DTPNeighbor
    from netmon.tools.discovery import Sniffer

    sn = Sniffer("eth0")
    SW = "00:1b:54:aa:bb:01"

    # ---- LLDP with 802.1 PVID, VLAN name, 802.3 MAC/PHY + PoE, MED voice policy, inventory
    def org(oui, sub, data):
        return LLDPDUGenericOrganisationSpecific(org_code=oui, subtype=sub, data=data)

    lldp = (Ether(dst="01:80:c2:00:00:0e", src=SW, type=0x88cc) /
            LLDPDUChassisID(subtype=4, id=SW) /
            LLDPDUPortID(subtype=5, id=b"Gi1/0/24") /
            LLDPDUTimeToLive(ttl=120) /
            LLDPDUPortDescription(description=b"Desk 3.14 - Comms room A") /
            LLDPDUSystemName(system_name=b"ACCESS-SW01") /
            LLDPDUSystemDescription(description=b"Cisco IOS Software, C2960X") /
            LLDPDUSystemCapabilities(mac_bridge_available=1, router_available=1, mac_bridge_enabled=1) /
            LLDPDUManagementAddress(management_address_subtype=1,
                                    management_address=bytes([10, 20, 0, 2]),
                                    interface_numbering_subtype=2, interface_number=24) /
            org(0x0080c2, 1, b"\x00\x14") /
            org(0x0080c2, 3, b"\x00\x14" + bytes([4]) + b"DATA") /
            org(0x00120f, 1, b"\x03\x6c\x01\x00\x10") /
            org(0x00120f, 2, bytes([0x0f, 0x01, 0x04, 0x51]) + (255).to_bytes(2, "big") +
                (154).to_bytes(2, "big")) /
            org(0x0012bb, 2, bytes([1]) + ((1 << 22) | (120 << 9) | (5 << 6) | 46).to_bytes(3, "big")) /
            org(0x0012bb, 10, b"WS-C2960X-48FPD-L") /
            LLDPDUEndOfLLDPDU())
    sn.handle(raw(lldp))

    # ---- CDP
    cdp = (Dot3(dst="01:00:0c:cc:cc:cc", src=SW) / LLC(dsap=0xaa, ssap=0xaa, ctrl=3) /
           SNAP(OUI=0x0c, code=0x2000) /
           CDPv2_HDR(vers=2, ttl=180, msg=[
               CDPMsgDeviceID(val=b"ACCESS-SW01.corp.example"),
               CDPMsgAddr(naddr=1, addr=[CDPAddrRecordIPv4(addr="10.20.0.2")]),
               CDPMsgPortID(iface=b"GigabitEthernet1/0/24"),
               CDPMsgCapabilities(cap=0x28),
               CDPMsgSoftwareVersion(val=b"Cisco IOS Software, C2960X Software\nVersion 15.2(7)E8"),
               CDPMsgPlatform(val=b"cisco WS-C2960X-48FPD-L"),
               CDPMsgNativeVLAN(vlan=20),
               CDPMsgDuplex(duplex=1),
               CDPMsgVoIPVLANReply(status=1, vlan=120),
               CDPMsgPower(power=15400),
           ]))
    sn.handle(raw(cdp))

    # ---- IEEE STP (RSTP) and PVST+ ; root priority 24576 + VLAN 20
    stp = (Dot3(dst="01:80:c2:00:00:00", src=SW) / LLC(dsap=0x42, ssap=0x42, ctrl=3) /
           STP(version=2, bpdutype=2, bpduflags=0x3c, rootid=24576 + 20, rootmac="00:1b:54:00:00:01",
               pathcost=4, bridgeid=32768 + 20, bridgemac=SW, portid=0x8018))
    sn.handle(raw(stp))
    pv = raw(STP(version=2, bpdutype=2, bpduflags=0x3c, rootid=24576 + 30,
                 rootmac="00:1b:54:00:00:01", pathcost=4, bridgeid=32768 + 30, bridgemac=SW,
                 portid=0x8018))
    pvst = (Dot3(dst="01:00:0c:cc:cc:cd", src=SW) / LLC(dsap=0xaa, ssap=0xaa, ctrl=3) /
            SNAP(OUI=0x0c, code=0x010b))
    sn.handle(raw(pvst) + pv)

    # ---- DTP desirable
    dtp = (Dot3(dst="01:00:0c:cc:cc:cc", src=SW) / LLC(dsap=0xaa, ssap=0xaa, ctrl=3) /
           SNAP(OUI=0x0c, code=0x2004) /
           DTP(tlvlist=[DTPDomain(domain=b"CORP"), DTPStatus(status=b"\x03"),
                        DTPType(dtptype=b"\xa5"), DTPNeighbor(neighbor=SW)]))
    sn.handle(raw(dtp))

    # ---- tagged frames: inline tag (no offload) and auxdata path
    sn.handle(raw(Ether(src="00:11:22:33:44:55", dst="ff:ff:ff:ff:ff:ff") / Dot1Q(vlan=30) / (b"x" * 40)))
    sn.handle(raw(Ether(src="00:11:22:33:44:56", dst="ff:ff:ff:ff:ff:ff", type=0x0806) / (b"x" * 40)), vlan=40)

    # ---- assertions
    l = list(sn.lldp.values())[0]
    c = list(sn.cdp.values())[0]
    print("LLDP summary:", l["s"])
    print("CDP summary: ", c["s"])
    assert l["s"]["name"] == "ACCESS-SW01"
    assert l["s"]["port_id"] == "Gi1/0/24"
    assert l["s"]["pvid"] == 20
    assert l["s"]["voice_vlan"] == 120
    assert l["s"]["vlan_names"] == {20: "DATA"}
    assert l["s"]["mau"] == "100BASE-TX full"
    assert l["s"]["mgmt"] == "10.20.0.2"
    assert "15.4 W" in l["s"]["poe"]
    assert c["s"]["name"].startswith("ACCESS-SW01")
    assert c["s"]["port_id"] == "GigabitEthernet1/0/24"
    assert c["s"]["native_vlan"] == 20 and c["s"]["voice_vlan"] == 120
    assert c["s"]["mgmt"] == "10.20.0.2" and c["s"]["duplex"] == "full"
    assert c["s"]["poe"] == "15.4 W"
    keys = sorted(sn.stp)
    print("STP keys:", keys)
    assert ("IEEE", 20) in sn.stp and ("PVST", 30) in sn.stp
    ie = dict(sn.stp[("IEEE", 20)]["kv"])
    print("STP:", ie)
    assert ie["Port role"] == "designated" and "24596" in ie["Root bridge"]
    print("DTP:", sn.dtp["kv"])
    assert sn.dtp["s"]["mode"] == "dynamic desirable"
    print("VLANs:", sn.vlans)
    assert set(sn.vlans) == {30, 40}
    print("\nLLDP kv:")
    for k, v in l["kv"]:
        print(f"  {k:<18} {v}")
    print("\nCDP kv:")
    for k, v in c["kv"]:
        print(f"  {k:<18} {v}")
    print("\nALL PASS")


if __name__ == "__main__":
    main()
