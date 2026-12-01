"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    """End-to-end screen test for Network Scan -> Host -> Port Scan (needs the nmtest namespace)."""
    import os, sys, time
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["NETMON_CONFIG"] = "/tmp/netmon-scan-screens.json"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    if os.environ.get('NETMON_LIVE_TESTS') != '1' or not os.path.exists("/sys/class/net/vtest0"):
        print("SKIP: scan screen integration requires NETMON_LIVE_TESTS=1 and the Linux vtest0 lab"); sys.exit(77)
    if os.path.exists("/tmp/netmon-scan-screens.json"):
        os.remove("/tmp/netmon-scan-screens.json")
    import pygame
    pygame.font.init()
    from netmon.config import Config
    from netmon.display import HeadlessDisplay
    from netmon.app import App
    from netmon.screens.menu import MenuScreen
    from netmon.screens.netscan import NetScanScreen, HostScreen
    from netmon.screens.portscan import PortScanScreen
    OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/scanshots"
    os.makedirs(OUT, exist_ok=True)

    def tap(app, w):
        x, y = w.rect.center
        app.handle(("down", x, y, x, y)); app.handle(("up", x, y, x, y))

    def run_until(app, cond, secs):
        end = time.time() + secs
        while time.time() < end and not cond():
            app.step(0.02)
        app.step(0.02)

    def snap(app, name):
        app.render(); pygame.image.save(app.display.frame, f"{OUT}/{name}.png")

    for size in [(480, 320), (320, 480)]:
        t = f"{size[0]}x{size[1]}"
        cfg = Config(); cfg.data["interface"] = "vtest0"
        app = App(cfg, HeadlessDisplay(size)); app.refresh_status()
        app.push(MenuScreen(app)); snap(app, t + "_menu")
        menu = app.stack[-1]
        index = next(i for i, row in enumerate(menu.list.items) if row["label"] == "Network Scan")
        menu.list.offset = min(index * menu.list.row_h, menu.list.max_offset())
        x, y = menu.list.rect.x + 40, menu.list.rect.y + index * menu.list.row_h - menu.list.offset + 32
        app.handle(("down", x, y, x, y)); app.handle(("up", x, y, x, y)); app.step(0.01)
        ns = app.stack[-1]; assert isinstance(ns, NetScanScreen)
        assert "10.77.0.0/24" in ns.b_target.label, ns.b_target.label
        tap(app, ns.b_go)
        run_until(app, lambda: ns.scan and ns.scan.phase == "names", 15); snap(app, t + "_netscan_running")
        run_until(app, lambda: not ns.running(), 40)
        ips = [h["ip"] for h in ns.list.items]
        print(t, "list shows:", ips, "| button:", ns.b_go.label)
        assert ips == ["10.77.0.1", "10.77.0.23", "10.77.0.42"] and ns.b_go.label == "▶ Scan"
        snap(app, t + "_netscan")
        # tap the .42 row -> host detail
        ns.list.offset = min(2 * ns.list.row_h, ns.list.max_offset())
        row_y = ns.list.rect.y + 2 * ns.list.row_h - ns.list.offset + ns.list.row_h // 2
        app.handle(("down", 60, row_y, 60, row_y)); app.handle(("up", 60, row_y, 60, row_y)); app.step(0.02)
        hs = app.stack[-1]; assert isinstance(hs, HostScreen) and hs.h["ip"] == "10.77.0.42"
        shown = [x for x, _ in hs.log.src]
        assert any("OFFICE-MFP01" in x for x in shown) and any("9100/tcp  jetdirect" in x for x in shown), shown
        snap(app, t + "_host")
        app.pop()
        # .23 -> Port scan with custom ports
        ns.list.offset = min(ns.list.row_h, ns.list.max_offset())
        row_y = ns.list.rect.y + ns.list.row_h - ns.list.offset + ns.list.row_h // 2
        app.handle(("down", 60, row_y, 60, row_y)); app.handle(("up", 60, row_y, 60, row_y)); app.step(0.02)
        hs = app.stack[-1]
        tap(app, [w for w in hs.widgets if getattr(w, "label", "") == "Port scan"][0])
        ps = app.stack[-1]; assert isinstance(ps, PortScanScreen) and ps.target == "10.77.0.23"
        ps.set_i = 3; ps.set_custom("1-1024,8080")
        tap(app, ps.btn_go)
        run_until(app, lambda: ps.scan and ps.scan.finished, 30)
        shown = [x for x, _ in ps.log.src]
        print(t, "portscan shows:", [x.strip() for x in shown if "/tcp" in x or "SSH" in x or "lighttpd" in x])
        assert any("22/tcp  open   ssh" in x for x in shown) and any("OpenSSH_9.2p1" in x for x in shown)
        assert any("80/tcp  open   http" in x for x in shown) and any("lighttpd" in x for x in shown)
        assert any("1023 closed" in x for x in shown), shown[-4:]
        assert ps.btn_go.label == "▶ Scan"
        snap(app, t + "_portscan")
    print("scan screens: ALL PASS")


if __name__ == "__main__":
    main()
