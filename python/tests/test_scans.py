"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    """Unit tests for port/network scan helpers (+ live tests when the nmtest namespace exists)."""
    import os, socket, struct, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon import netutil as N
    from netmon.tools import netscan as NS
    from netmon.tools import portscan as PS

    # ---- port parsing
    assert PS.parse_ports("22, 80,443 8000-8002") == [22, 80, 443, 8000, 8001, 8002]
    assert PS.parse_ports("100-98") == [98, 99, 100]
    for bad in ("", "abc", "0", "70000"):
        try:
            PS.parse_ports(bad); raise AssertionError(bad)
        except ValueError:
            pass
    assert PS.service(22) == "ssh" and PS.service(9100) == "jetdirect" and PS.service(3389) == "rdp"
    assert PS.clean_banner(b"SSH-2.0-OpenSSH_9.2\r\n\x00") == "SSH-2.0-OpenSSH_9.2"

    # ---- targets
    N.ipv4_cidr = lambda i: {"eth0": "10.100.12.6/24", "big": "10.0.5.9/16"}.get(i, "")
    net, note = NS.target_network("eth0")
    assert str(net) == "10.100.12.0/24" and not note
    net, note = NS.target_network("big")
    assert str(net) == "10.0.5.0/24" and "large" in note
    assert len(NS.hosts_of(NS.target_network("eth0", "10.1.1.0/28")[0])) == 14
    assert NS.hosts_of(NS.target_network("eth0", "10.1.1.10-20")[0])[::10] == ["10.1.1.10", "10.1.1.20"]
    assert NS.hosts_of(NS.target_network("eth0", "10.1.1.5")[0]) == ["10.1.1.5"]
    for bad in ("10.0.0.0/8", "fe80::/64", "nonsense"):
        try:
            NS.target_network("eth0", bad); raise AssertionError(bad)
        except ValueError:
            pass
    try:
        NS.target_network("none"); raise AssertionError
    except ValueError as e:
        assert "no IPv4" in str(e)

    # ---- packets
    pkt = NS.arp_request("b8:27:eb:01:02:03", "10.0.0.5", "10.0.0.9")
    assert len(pkt) == 42 and NS.parse_arp(pkt) == (1, "b8:27:eb:01:02:03", "10.0.0.5")
    reply = b"\0" * 6 + bytes.fromhex("001122334455") + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x800, 6, 4, 2) + \
        bytes.fromhex("001122334455") + socket.inet_aton("10.0.0.9") + bytes(10)
    assert NS.parse_arp(reply) == (2, "00:11:22:33:44:55", "10.0.0.9")
    q = NS.nbstat_query()
    assert len(q) == 50 and q[12] == 0x20 and q[13:15] == b"CK"           # '*' encodes to CK
    assert NS.parse_ptr_answer(b"bad") is None and NS.parse_nbstat(b"x") is None
    dq = NS.dns_ptr_query("10.0.0.9", 7)
    assert b"\x019\x010\x010\x0210\x07in-addr\x04arpa\x00" in dq

    # ---- hints
    h = {"ip": "10.0.0.9", "mac": "00:26:73:aa:bb:cc", "vendor": "RICOH COMPANY,LTD.", "ports": [80, 9100]}
    assert NS.hints_for(h)[0] == "printer" and "printer?" not in NS.hints_for(h)
    assert "Windows/RDP" in NS.hints_for({"ip": "x", "ports": [445, 3389], "vendor": "Dell Inc."})
    assert "random MAC" in NS.hints_for({"ip": "x", "mac": "da:a1:19:00:00:01", "ports": []})
    assert NS.hints_for({"ip": "x", "is_gateway": True, "ports": [53, 80]})[0] == "gateway"
    print("scan units: PASS")

    # ---- live tests against the nmtest namespace (vtest0 10.77.0.1 <-> .23/.42)
    if os.environ.get('NETMON_LIVE_TESTS') != '1' or not os.path.exists("/sys/class/net/vtest0"):
        print("(namespace not present: live tests skipped)")
        sys.exit(0)
    import importlib
    importlib.reload(N)
    import netmon.tools.netscan as NS2
    importlib.reload(NS2)
    sc = NS2.NetScan("vtest0", "auto", quick_ports=True)
    sc.start(); sc.join(40)
    hosts = sc.hosts
    print("netscan:", sc.method, sc.net_label, f"{sc.elapsed:.1f}s")
    for ip, h in sorted(hosts.items()):
        print(f"   {ip:<11} {h.get('mac'):<17} name={h.get('name')!r:<22} ports={h['ports']} hints={h.get('hints')}"
              f" names={h['names']} wg={h.get('workgroup')}")
    assert sc.method == "ARP" and sc.error is None
    assert {"10.77.0.1", "10.77.0.23", "10.77.0.42"} <= set(hosts)
    assert hosts["10.77.0.1"].get("is_self")
    assert hosts["10.77.0.23"]["mac"] and hosts["10.77.0.23"]["rtt"] is not None
    assert hosts["10.77.0.23"]["ports"] == [22, 80]
    assert hosts["10.77.0.23"]["names"].get("mdns") == "pi-hole-box.local"
    assert hosts["10.77.0.42"]["names"].get("netbios") == "OFFICE-MFP01"
    assert hosts["10.77.0.42"].get("workgroup") == "CORP"
    assert "printer" in hosts["10.77.0.42"]["hints"]

    ps = PS.PortScan("10.77.0.23", PS.parse_ports("20-25,80,443,8080"), timeout=0.5)
    ps.start(); ps.join(20)
    print("portscan:", {p: o for p, o in ps.open.items()}, "closed", ps.closed, "filtered", ps.filtered)
    assert sorted(ps.open) == [22, 80] and ps.closed == 7 and ps.filtered == 0
    assert ps.open[22]["banner"].startswith("SSH-2.0-OpenSSH_9.2p1")
    assert ps.open[80]["banner"].startswith("200") and "lighttpd" in ps.open[80]["banner"]
    pf = PS.PortScan("10.77.0.99", [80, 443], timeout=0.4)     # no such host on the link: no reply
    pf.start(); pf.join(10)
    assert pf.filtered == 2 and not pf.open
    print("scans live: ALL PASS")


if __name__ == "__main__":
    main()
