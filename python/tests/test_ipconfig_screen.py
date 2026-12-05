"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    """End-to-end: Interfaces -> IP settings -> type a static config -> apply (simulated NM) -> DHCP."""
    import os, sys
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["NETMON_CONFIG"] = "/tmp/netmon-ipc-test.json"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    if os.path.exists("/tmp/netmon-ipc-test.json"):
        os.remove("/tmp/netmon-ipc-test.json")
    import pygame
    pygame.font.init()
    from netmon import netutil as N
    from netmon.tools import ipconfig as IPC
    from netmon.config import Config
    from netmon.display import HeadlessDisplay
    from netmon.app import App
    from netmon.screens.interfaces import InterfaceScreen
    from netmon.screens.ipconfig import IpConfigScreen
    OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/ipcshots"
    os.makedirs(OUT, exist_ok=True)

    IFS = [{"name": "eth0", "kind": "ethernet", "bus": "onboard", "driver": "smsc95xx", "product": "", "label": "Onboard Ethernet"},
           {"name": "eth1", "kind": "ethernet", "bus": "usb", "driver": "r8152", "product": "Realtek USB 10/100/1000 LAN", "label": "USB Ethernet"},
           {"name": "wlan0", "kind": "wifi", "bus": "onboard", "driver": "brcmfmac", "product": "", "label": "Onboard Wi-Fi"}]
    state = {"cidr": {"eth0": "10.100.12.6/24", "eth1": ""}, "calls": []}
    N.list_ifaces = lambda *a: IFS
    N.pick_auto = lambda *a: "eth0"
    N.link_info = lambda i: {"exists": True, "carrier": True, "oper": "up", "speed": 100, "duplex": "full", "mac": "b8:27:eb:00:00:01", "mtu": "1500", "wireless": i.startswith("w")}
    N.ipv4_cidr = lambda i: state["cidr"].get(i, "")
    N.default_gateway = lambda i=None: "10.100.12.1"
    N.gateway_for = lambda i: "10.100.12.1"
    N.dns_servers = lambda i=None: ["10.100.12.10"]

    def fake_sh(cmd, timeout=8):
        state["calls"].append(cmd)
        if cmd[:3] == ["nmcli", "connection", "add"]:
            a = cmd[cmd.index("ipv4.addresses") + 1]
            state["cidr"][cmd[cmd.index("ifname") + 1]] = a
        if cmd[:3] == ["nmcli", "--wait", "30"]:
            state["cidr"][cmd[-1]] = "10.100.12.6/24"
        if cmd[0] == "ping":
            return 0, "rtt min/avg/max/mdev = 0.4/0.5/0.6/0.1 ms"
        return 0, ""
    N.sh = fake_sh
    IPC.backend = lambda: "nm"
    IPC.current = lambda iface, be=None: {"method": "dhcp", "source": "Wired connection 1", "persistent": None,
                                          "cidr": state["cidr"].get(iface, ""), "gw": "10.100.12.1",
                                          "dns": ["10.100.12.10"], "backend": "nm"}

    def tap(app, w):
        x, y = w.rect.center
        app.handle(("down", x, y, x, y)); app.handle(("up", x, y, x, y)); app.step(0.01)

    def type_text(app, txt):
        kb = app.stack[-1]
        keys = {b.label: b for b in kb.keys}
        tap(app, kb.mod["Clr"])
        for ch in txt:
            tap(app, kb.mod["space"] if ch == " " else keys[ch])
        tap(app, kb.mod["OK"])

    def wait_job(app, scr):
        for _ in range(300):
            app.step(0.01)
            if scr.job is None:
                break

    def snap(app, n):
        app.render(); pygame.image.save(app.display.frame, f"{OUT}/{n}.png")

    for size in [(480, 320), (320, 480)]:
        t = f"{size[0]}x{size[1]}"
        if os.path.exists("/tmp/netmon-ipc-test.json"):
            os.remove("/tmp/netmon-ipc-test.json")
        state["cidr"] = {"eth0": "10.100.12.6/24", "eth1": ""}
        cfg = Config(); cfg.data["interface"] = "auto"
        app = App(cfg, HeadlessDisplay(size)); app.refresh_status()
        ifs = InterfaceScreen(app); app.push(ifs); app.step(0.01); snap(app, t + "_interfaces")
        tap(app, [w for w in ifs.widgets if getattr(w, "label", "") == "IP settings…"][0])
        ip = app.stack[-1]; assert isinstance(ip, IpConfigScreen) and ip.ifc == "eth0"
        assert ip.mode == "dhcp" and ip.fields["ip"].label == "10.100.12.6" and not ip.fields["ip"].enabled
        snap(app, t + "_ip_dhcp")
        tap(app, ip.b_iface); assert ip.ifc == "eth1"               # cycle to the USB adapter
        tap(app, ip.b_static); assert ip.mode == "static" and ip.fields["ip"].enabled
        tap(app, ip.fields["ip"]); type_text(app, "192.168.50.20")
        assert ip.vals["ip"] == "192.168.50.20" and ip.vals["gw"] == "192.168.50.1"   # gateway guessed
        tap(app, ip.fields["mask"]); type_text(app, "/24")
        tap(app, ip.fields["gw"]); type_text(app, "192.168.60.1")  # wrong subnet -> rejected
        tap(app, ip.b_apply); app.step(0.02)
        assert any("not inside 192.168.50.0/24" in x for x, _ in ip.log.src) and ip.job is None
        tap(app, ip.fields["gw"]); type_text(app, "192.168.50.254")
        tap(app, ip.fields["dns"]); type_text(app, "192.168.50.10 1.1.1.1")
        tap(app, ip.b_persist); assert not ip.persistent        # until reboot
        snap(app, t + "_ip_static_form")
        state["calls"].clear()
        tap(app, ip.b_apply); wait_job(app, ip)
        shown = [x for x, _ in ip.log.src]
        add = [c for c in state["calls"] if c[:3] == ["nmcli", "connection", "add"]][0]
        kv = dict(zip(add[3::2], add[4::2]))
        assert kv["ifname"] == "eth1" and kv["ipv4.addresses"] == "192.168.50.20/24"
        assert kv["ipv4.gateway"] == "192.168.50.254" and kv["ipv4.dns"] == "192.168.50.10 1.1.1.1"
        assert kv["connection.autoconnect"] == "no"
        assert any("✓ eth1 is 192.168.50.20/24" in x for x in shown) and any("gateway answers ping" in x for x in shown), shown
        assert app.cfg.get("ip_static")["eth1"]["ip"] == "192.168.50.20"
        snap(app, t + "_ip_applied")
        # back to DHCP
        tap(app, ip.b_dhcp); state["calls"].clear()
        tap(app, ip.b_apply); wait_job(app, ip)
        assert ["nmcli", "connection", "delete", "id", "netmon-eth1"] in state["calls"]
        assert ["nmcli", "--wait", "30", "device", "connect", "eth1"] in state["calls"]
        assert any("✓ eth1 is 10.100.12.6/24" in x for x, _ in ip.log.src)
        # reopening remembers the last static settings for eth1
        app.pop(); tap(app, [w for w in ifs.widgets if getattr(w, "label", "") == "IP settings…"][0])
        ip2 = app.stack[-1]; tap(app, ip2.b_iface); tap(app, ip2.b_static)
        assert ip2.vals["gw"] == "192.168.50.254" and ip2.vals["dns"] == "192.168.50.10 1.1.1.1", ip2.vals
        print(t, "ok")
    print("ipconfig screen: ALL PASS")


if __name__ == "__main__":
    main()
