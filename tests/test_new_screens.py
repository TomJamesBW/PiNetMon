"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    """End-to-end (needs the lab namespaces): DHCP Test, Capture, Wake-on-LAN screens + menu."""
    import os, shutil, sys, time, subprocess
    if os.environ.get('NETMON_LIVE_TESTS') != '1' or not os.path.exists('/sys/class/net/vtest0'):
        print('SKIP: DHCP/Capture/WOL integration requires NETMON_LIVE_TESTS=1 and the Linux vtest0 lab')
        sys.exit(77)
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["NETMON_CONFIG"] = "/tmp/netmon-new.json"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    import pygame
    pygame.font.init()
    from netmon.config import Config
    from netmon.display import HeadlessDisplay
    from netmon.app import App
    from netmon.screens.menu import MenuScreen
    from netmon.screens.dhcp import DhcpScreen
    from netmon.screens.capture import CaptureScreen
    from netmon.screens.wol import WolScreen
    OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/newshots"
    os.makedirs(OUT, exist_ok=True)

    def tap(app, w):
        x, y = w.rect.center
        app.handle(("down", x, y, x, y)); app.handle(("up", x, y, x, y)); app.step(0.01)

    def until(app, cond, secs):
        end = time.time() + secs
        while time.time() < end and not cond():
            app.step(0.02)
        for _ in range(5): app.step(0.02)

    def snap(app, n):
        app.render(); pygame.image.save(app.display.frame, f"{OUT}/{n}.png")

    def shown(scr):
        return [t for t, _ in scr.log.src]

    for size in [(480, 320), (320, 480)]:
        t = f"{size[0]}x{size[1]}"
        if os.path.exists("/tmp/netmon-new.json"): os.remove("/tmp/netmon-new.json")
        cfg = Config(); cfg.data["interface"] = "eth0"
        app = App(cfg, HeadlessDisplay(size)); app.refresh_status()
        app.push(MenuScreen(app)); snap(app, t + "_menu")
        labels = [row[0] for page in app.stack[-1].pages for row in page[3]]
        assert {"DHCP Test", "Capture", "Wake-on-LAN"} <= set(labels), labels

        # ---- DHCP: broadcast (two servers -> rogue warning), then relay to one server
        d = DhcpScreen(app); app.push(d)
        tap(app, d.b_go); until(app, lambda: d.test and d.test.finished, 20)
        out = shown(d)
        assert any("ROGUE" in x for x in out) and any("OFFER from 10.77.0.2" in x for x in out), out
        assert d.b_go.label == "▶ Test"
        snap(app, t + "_dhcp_rogue")
        d.server = "10.77.0.2"; d.refresh(); tap(app, d.b_mode)      # full DORA via relay
        tap(app, d.b_go); until(app, lambda: d.test and d.test.finished, 30)
        out = shown(d)
        assert any("relay to 10.77.0.2" in x for x in out) and any("✓ ACK" in x for x in out), out
        assert not any("ROGUE" in x for x in out)
        snap(app, t + "_dhcp_dora")
        app.pop()

        # ---- Capture: record straight to a (pre-mounted) USB stick, then the results screen opens
        import netmon.tools.capture as CT
        from netmon.screens.capture import CaptureResultsScreen
        stick = "/tmp/nmt/fakestick"; shutil.rmtree(stick, ignore_errors=True); os.makedirs(stick)
        CT.usb_partitions = lambda *a: [{"path": "/dev/sdz1", "label": "USB-STICK", "fstype": "exfat",
                                         "size": 8 << 30, "mountpoint": stick}]
        c = CaptureScreen(app); app.push(c)
        c.expr = "icmp"; c.scan_drives(); c.refresh()
        assert "USB-STICK" in c.b_drive.label, c.b_drive.label
        tap(app, c.b_go); until(app, lambda: False, 1.0)
        subprocess.run(["ping", "-c", "5", "-i", "0.2", "10.77.0.2"], capture_output=True)
        until(app, lambda: False, 1.0); snap(app, t + "_capture_running")
        tap(app, c.b_go); until(app, lambda: isinstance(app.stack[-1], CaptureResultsScreen), 10)
        out = shown(c)
        assert any("ICMP echo request" in x for x in out) and any(x.startswith("Saved 10 packets") for x in out), out[-3:]
        files = os.listdir(stick + "/netmon-captures")
        assert len(files) == 1 and files[0].endswith(".pcap"), files
        rs = app.stack[-1]; until(app, lambda: rs.shown, 10)
        res = shown(rs)
        assert any("ICMP" in x for x in res) and any("10 packets" in x for x in res), res[:8]
        snap(app, t + "_capture_results")
        app.pop(); assert c.b_go.label == "● Record to USB"
        app.pop()

        # ---- Wake-on-LAN: enter MAC via keyboard, send, wait for an awake host
        w = WolScreen(app); app.push(w)
        tap(app, w.b_mac)
        kb = app.stack[-1]; keys = {b.label: b for b in kb.keys}
        tap(app, kb.mod["Clr"])
        for ch in "00:11:22:33:44:55": tap(app, keys[ch])
        tap(app, kb.mod["OK"])
        assert w.mac == "00:11:22:33:44:55"
        w.ip = "10.77.0.2"; w.name = "Test PC"; w.refresh()
        tap(app, w.b_go); until(app, lambda: w.job and not w.job.running, 15)
        out = shown(w)
        assert any("UDP 10.77.0.255:9" in x for x in out) and any("0x0842" in x for x in out)
        assert any("is awake" in x for x in out), out
        assert app.cfg.get("wol_targets")[0]["mac"] == "00:11:22:33:44:55" and w.list.items
        snap(app, t + "_wol")
        print(t, "ok")
    print("new screens: ALL PASS")


if __name__ == "__main__":
    main()
