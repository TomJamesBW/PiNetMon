"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys, logging, subprocess, time, struct, tempfile
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    logging.getLogger("scapy").setLevel(logging.ERROR)
    from scapy.all import Ether, Dot1Q, Dot3, LLC, STP, IP, IPv6, TCP, UDP, ICMP, ARP, DNS, DNSQR, wrpcap
    from scapy.contrib.lldp import LLDPDUChassisID, LLDPDUPortID, LLDPDUTimeToLive, LLDPDUEndOfLLDPDU
    from netmon.tools import capture as C

    A, B, G = "192.168.10.51", "192.168.10.5", "192.168.10.1"
    pk = []
    pk += [Ether(src="aa:00:00:00:00:51", dst="ff:ff:ff:ff:ff:ff") / ARP(op=1, psrc=A, pdst=G)]
    pk += [Ether(src="aa:00:00:00:00:51", dst="aa:00:00:00:00:05") / IP(src=A, dst=B) / UDP(sport=50000 + i, dport=53) /
           DNS(rd=1, qd=DNSQR(qname=n)) for i, n in enumerate(["example.com", "example.com", "mail.example.com"])]
    pk += [Ether(src="aa:00:00:00:00:51", dst="aa:00:00:00:00:01") / IP(src=A, dst="198.51.100.20") / TCP(sport=51522, dport=443, flags="S")]
    pk += [Ether(src="aa:00:00:00:00:01", dst="aa:00:00:00:00:51") / IP(src="198.51.100.20", dst=A) / TCP(sport=443, dport=51522, flags="SA") / ("x" * 1400)] * 4
    pk += [Ether(src="aa:00:00:00:00:01", dst="aa:00:00:00:00:51") / IP(src="203.0.113.9", dst=A) / TCP(sport=80, dport=51600, flags="R")]
    pk += [Ether(src="aa:00:00:00:00:51", dst="aa:00:00:00:00:01") / IP(src=A, dst=G) / ICMP(type=8)]
    pk += [Ether(src="aa:00:00:00:00:51", dst="aa:00:00:00:00:01") / Dot1Q(vlan=20) / IP(src=A, dst=G) / ICMP(type=0)]
    pk += [Ether(src="00:1b:54:aa:bb:01", dst="01:80:c2:00:00:0e", type=0x88cc) / LLDPDUChassisID(subtype=4, id="00:1b:54:aa:bb:01") /
           LLDPDUPortID(subtype=5, id=b"Gi1/0/24") / LLDPDUTimeToLive(ttl=120) / LLDPDUEndOfLLDPDU()]
    pk += [Dot3(src="00:1b:54:aa:bb:01", dst="01:80:c2:00:00:00") / LLC(dsap=0x42, ssap=0x42, ctrl=3) / STP()]
    pk += [Ether(src="aa:00:00:00:00:51", dst="33:33:00:01:00:03") / IPv6(src="fe80::1", dst="ff02::1:3") / UDP(sport=5355, dport=5355)]
    path = "/tmp/analyze-test.pcap"
    wrpcap(path, pk)
    r = C.analyze(path)
    print("packets", r["packets"], "proto", dict(r["proto"]), "services", dict(r["services"]))
    print("dns", dict(r["dns"]), "vlans", dict(r["vlans"]), "icmp", dict(r["icmp"]), "ipver", dict(r["ipver"]))
    assert r["packets"] == len(pk) == 15 and r["error"] is None and r["linktype"] == 1
    assert r["proto"]["ARP"] == 1 and r["proto"]["UDP"] == 4 and r["proto"]["TCP"] == 6 and r["proto"]["ICMP"] == 2
    assert r["proto"]["LLDP"] == 1 and r["proto"]["STP"] == 1
    assert r["services"]["dns"] == 3 and r["services"]["https"] == 5 and r["services"]["http"] == 1 and r["services"]["llmnr"] == 1
    assert r["dns"] == {"example.com": 2, "mail.example.com": 1}
    assert r["vlans"] == {20: 1} and r["icmp"] == {"echo request": 1, "echo reply": 1}
    assert r["tcp_syn"] == 1 and r["tcp_rst"] == 1 and r["tcp"] == 6 and r["arp_req"] == 1
    assert r["bcast"] == 1 and r["mcast"] == 3 and r["ipver"] == {"IPv4": 11, "IPv6": 1}
    top = r["talkers"].most_common(2)
    assert top[0][0] == A and top[1][0] == "198.51.100.20", top
    assert C.analyze(__file__)["error"].startswith("not a pcap")
    # Linux cooked v2 fixtures are portable; a real capture is an explicit opt-in.
    with tempfile.TemporaryDirectory() as directory:
        cooked = os.path.join(directory, 'sll2.pcap')
        with open(cooked, 'wb') as f:
            f.write(struct.pack('<IHHIIII', 0xa1b2c3d4, 2, 4, 0, 0, 65535, 276))
            for seq in range(3):
                for typ in (8, 0):
                    packet = (struct.pack('!HHIHBB8s', 0x0800, 0, 1, 772, 0, 0, bytes(8)) +
                              bytes(IP(src='127.0.0.1', dst='127.0.0.1') / ICMP(type=typ, seq=seq)))
                    f.write(struct.pack('<IIII', seq, 0, len(packet), len(packet)) + packet)
        r2 = C.analyze(cooked)
    print("any/SLL2:", r2["linktype"], dict(r2["proto"]), dict(r2["icmp"]))
    assert r2["linktype"] == 276 and r2["proto"]["ICMP"] == 6 and r2["icmp"]["echo request"] == 3
    if '--live' in sys.argv:
        if sys.platform != 'linux' or os.geteuid() != 0:
            raise SystemExit('Live capture requires Linux and root')
        c = C.Capture('any', 'icmp', dest_dir='/tmp/sll2test'); c.start(); time.sleep(1)
        subprocess.run(['ping', '-c', '3', '-i', '0.2', '127.0.0.1'], capture_output=True)
        time.sleep(0.8); c.stop(); c.join(10)
        live = C.analyze(c.path)
        assert live['linktype'] == 276 and live['proto']['ICMP'] == 6
    print("pcap analyze: ALL PASS")


if __name__ == "__main__":
    main()
