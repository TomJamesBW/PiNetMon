"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon.tools import ipconfig as I

    # ---- masks / validation
    assert I.parse_mask("255.255.255.0") == 24 and I.parse_mask("/22") == 22 and I.parse_mask("30") == 30
    assert I.parse_mask("255.255.254.0") == 23
    for bad in ("", "255.0.255.0", "33", "abc"):
        try: I.parse_mask(bad); raise AssertionError(bad)
        except ValueError: pass
    c = I.validate("10.100.12.50", "255.255.255.0", "10.100.12.1", "10.100.12.10, 1.1.1.1")
    assert c == {"addr": "10.100.12.50", "prefix": 24, "cidr": "10.100.12.50/24", "mask": "255.255.255.0",
                 "gw": "10.100.12.1", "dns": ["10.100.12.10", "1.1.1.1"]}, c
    assert I.validate("192.168.1.5", "/24")["gw"] == "" and I.validate("192.168.1.5", "24", "", "")["dns"] == []
    errors = {
        ("10.0.0.0", "24", "", ""): "network address",
        ("10.0.0.255", "24", "", ""): "broadcast address",
        ("10.0.0.5", "24", "10.0.1.1", ""): "not inside",
        ("10.0.0.5", "24", "10.0.0.5", ""): "same as",
        ("10.0.0.300", "24", "", ""): "invalid IP",
        ("10.0.0.5", "24", "", "8.8.8"): "invalid DNS",
        ("10.0.0.5/24", "24", "", ""): "invalid IP",
        ("224.0.0.5", "4", "", ""): "can't be used",
    }
    for args, want in errors.items():
        try:
            I.validate(*args); raise AssertionError(args)
        except ValueError as e:
            assert want in str(e), (args, str(e))
    assert I.validate("10.0.0.1", "31")["cidr"] == "10.0.0.1/31"        # /31 point-to-point allowed

    # ---- NetworkManager commands
    cmds = I.nm_static_cmds("eth1", c, persistent=False)
    assert cmds[0] == ["nmcli", "connection", "delete", "id", "netmon-eth1"]
    add = cmds[1]
    kv = dict(zip(add[3::2], add[4::2]))
    assert kv["ifname"] == "eth1" and kv["con-name"] == "netmon-eth1" and kv["ipv4.method"] == "manual"
    assert kv["ipv4.addresses"] == "10.100.12.50/24" and kv["ipv4.gateway"] == "10.100.12.1"
    assert kv["ipv4.dns"] == "10.100.12.10 1.1.1.1" and kv["ipv4.ignore-auto-dns"] == "yes"
    assert kv["connection.autoconnect"] == "no"
    assert cmds[2][-4:] == ["id", "netmon-eth1", "ifname", "eth1"]
    assert dict(zip(I.nm_static_cmds("eth0", c)[1][3::2], I.nm_static_cmds("eth0", c)[1][4::2]))["connection.autoconnect"] == "yes"
    nogw = I.nm_static_cmds("eth0", I.validate("10.0.0.5", "24"))[1]
    assert "ipv4.gateway" not in nogw and "ipv4.dns" not in nogw
    assert I.nm_dhcp_cmds("eth0")[1] == ["nmcli", "--wait", "30", "device", "connect", "eth0"]

    # ---- dhcpcd.conf editing: add, replace, remove; other content and other ifaces untouched
    base = "hostname\nclientid\n# my own settings\ninterface wlan0\nstatic ip_address=192.168.9.9/24\n"
    t1 = I.dhcpcd_conf_set(base, "eth0", c)
    assert "# netmon-begin eth0\ninterface eth0\nstatic ip_address=10.100.12.50/24\nstatic routers=10.100.12.1\nstatic domain_name_servers=10.100.12.10 1.1.1.1\n# netmon-end eth0" in t1
    assert I._dhcpcd_block(t1, "eth0") and not I._dhcpcd_block(t1, "eth1")
    t2 = I.dhcpcd_conf_set(t1, "eth0", I.validate("10.1.1.9", "16"))
    assert t2.count("netmon-begin eth0") == 1 and "10.1.1.9/16" in t2 and "10.100.12.50" not in t2
    assert "routers" not in I._dhcpcd_block(t2, "eth0")
    t3 = I.dhcpcd_conf_set(t2, "eth0", None)
    assert "netmon" not in t3 and "static ip_address=192.168.9.9/24" in t3 and t3.startswith("hostname")
    assert I.dhcpcd_conf_set(t3, "eth0", None) == t3                    # idempotent
    print("ipconfig units: PASS")

    # ---- live 'ip' backend on a veth. It REPLACES THE DEFAULT ROUTE, so it only runs when asked,
    # inside a throwaway namespace:  NETMON_LIVE_NETNS=1 ip netns exec nmA python3 tests/test_ipconfig.py
    if os.environ.get("NETMON_LIVE_NETNS") == "1" and os.path.exists("/sys/class/net/vtest0"):
        from netmon import netutil as N
        class J:
            cancel = False; lines = []
            def emit(self, t, c=None): self.lines.append(t); print("   ", t)
        j = J()
        ok = I.apply(j, "vtest0", I.validate("10.77.0.50", "255.255.255.0", "10.77.0.23", ""), True, be="ip")
        assert ok and N.ipv4_cidr("vtest0") == "10.77.0.50/24"
        assert any("gateway answers ping" in t for t in j.lines), j.lines
        assert any("until reboot" in t for t in j.lines)
        j.lines = []
        ok = I.apply(j, "vtest0", I.validate("10.77.0.51", "24", "10.77.0.99", ""), True, be="ip")
        assert ok and N.ipv4_cidr("vtest0") == "10.77.0.51/24"
        assert any("did not answer" in t for t in j.lines)
        print("ipconfig live: ALL PASS")


if __name__ == "__main__":
    main()
