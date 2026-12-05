"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys, mmap
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["NETMON_CONFIG"] = "/tmp/netmon-flow.json"
    sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), ".."))
    import numpy as np
    import pygame
    pygame.font.init()
    from netmon.config import Config
    from netmon.display import HeadlessDisplay, FBDisplay
    from netmon.app import App
    from netmon.screens.menu import MenuScreen
    from netmon.screens.ping import PingScreen
    from netmon.screens.dns import parse_dig
    from netmon.tools.speedtest import parse_iperf_line

    if os.path.exists("/tmp/netmon-flow.json"):
        os.remove("/tmp/netmon-flow.json")


    def tap(app, x, y):
        app.handle(("down", x, y, x, y)); app.step(0.01)
        app.handle(("up", x, y, x, y)); app.step(0.01)


    def center(btn):
        return btn.rect.center


    # ---------------- navigation + keyboard + config persistence
    cfg = Config()
    app = App(cfg, HeadlessDisplay((480, 320)))
    app.push(MenuScreen(app))
    menu = app.stack[-1]
    menu.select_tab(1)
    tap(app,*menu.tiles[0].rect.center)
    assert isinstance(app.stack[-1], PingScreen), app.stack
    ps = app.stack[-1]
    tap(app, *center(ps.btn_target))           # opens keyboard
    kb = app.stack[-1]
    assert kb.__class__.__name__ == "KeyboardScreen"
    btn = {w.label: w for w in kb.widgets if hasattr(w, "label")}
    tap(app, *center(btn["Clr"]))
    for ch in "10.0.0.1":
        tap(app, *center(btn[ch]))
    tap(app, *center(btn["OK"]))
    assert app.stack[-1] is ps and ps.target == "10.0.0.1", ps.target
    assert Config().get("ping_target") == "10.0.0.1"
    # preset chip + count cycle
    tap(app, *center(ps.btn_count)); assert ps.btn_count.label == "Count 5"
    # drag starting on a button then releasing elsewhere must NOT fire it
    before = ps.target
    x, y = center([w for w in ps.widgets if getattr(w, "label", None) == "8.8.8.8"][0])
    app.handle(("down", x, y, x, y)); app.handle(("move", x, y + 80, x, y + 80)); app.handle(("up", x, y + 80, x, y + 80))
    assert ps.target == before
    # start ping (ping not installed in sandbox -> graceful message)
    tap(app, *center(ps.btn_go))
    for _ in range(20):
        app.step(0.02)
    print("ping log:", [t for t, _ in ps.log.src][:3])
    tap(app, *center(ps.back_btn if hasattr(ps, "back_btn") else ps.widgets[0]))
    assert isinstance(app.stack[-1], MenuScreen)
    print("navigation/keyboard: OK")

    # ---------------- ping stats parsing
    ps2 = PingScreen(app)
    for l in ["64 bytes from 1.1.1.1: icmp_seq=1 ttl=57 time=11.2 ms",
              "no answer yet for icmp_seq=2",
              "64 bytes from 1.1.1.1: icmp_seq=3 ttl=57 time=13.0 ms",
              "64 bytes from 1.1.1.1: icmp_seq=4 ttl=57 time=12.1 ms"]:
        ps2.on_line(l)
    assert ps2.max_seq == 4 and ps2.recv == 3 and ps2.history[1] is None
    print("ping parse: OK")

    # ---------------- dig parsing
    dig_out = """
; <<>> DiG 9.18 <<>> google.com MX
;; global options: +cmd
;; Got answer:
;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 4242
;; flags: qr rd ra; QUERY: 1, ANSWER: 1, AUTHORITY: 0, ADDITIONAL: 1

;; OPT PSEUDOSECTION:
; EDNS: version: 0, flags:; udp: 1232
;; QUESTION SECTION:
;google.com.			IN	MX

;; ANSWER SECTION:
google.com.		300	IN	MX	10 smtp.google.com.

;; Query time: 14 msec
;; SERVER: 1.1.1.1#53(1.1.1.1) (UDP)
;; WHEN: Thu Nov 26 16:00:00 GMT 2026
;; MSG SIZE  rcvd: 60
"""
    r = parse_dig(dig_out)
    assert r["status"] == "NOERROR" and r["qtime"] == 14 and r["server"] == "1.1.1.1"
    assert r["sections"]["Answer"][0] == ("google.com.", "300", "MX", "10 smtp.google.com."), r
    assert parse_dig(";; communications error to 10.9.9.9#53: timed out\n;; no servers could be reached")["error"]
    print("dig parse: OK")

    # ---------------- iperf3 parsing
    a = parse_iperf_line("[  5]   1.00-2.00   sec  11.2 MBytes  93.9 Mbits/sec")
    b = parse_iperf_line("[  5]   0.00-10.00  sec   112 MBytes  94.1 Mbits/sec    0             sender")
    c = parse_iperf_line("[  5]   0.00-10.04  sec   111 MBytes  92.8 Mbits/sec                  receiver")
    d = parse_iperf_line("[SUM]   0.00-10.00  sec  1.10 GBytes   942 Mbits/sec  receiver")
    e = parse_iperf_line("[  5]   0.00-1.00   sec   640 KBytes  5.24 Kbits/sec")
    assert a["kind"] == "interval" and abs(a["mbps"] - 93.9) < 1e-6
    assert b["kind"] == "sender" and c["kind"] == "receiver" and abs(c["mbps"] - 92.8) < 1e-6
    assert d["mbps"] == 942 and abs(e["mbps"] - 0.00524) < 1e-9
    print("iperf parse: OK")

    # ---------------- framebuffer conversion (fake 480x320 RGB565 fb in anonymous mmap)
    fb = FBDisplay.__new__(FBDisplay)
    fb.rotation, fb.fbw, fb.fbh, fb.bpp, fb.Bpp = 0, 480, 320, 16, 2
    fb.roff, fb.goff, fb.boff = 11, 5, 0
    fb.stride, fb.base, fb.last, fb.size = 960, 0, None, (480, 320)
    fb.mm = mmap.mmap(-1, 960 * 320)
    writes = []
    orig = fb._write
    fb._write = lambda off, data: (writes.append((off, len(data))), orig(off, data))
    surf = pygame.Surface((480, 320)); surf.fill((255, 0, 0))
    surf.fill((0, 255, 0), (10, 100, 5, 5))
    fb.show(surf)
    px = np.frombuffer(fb.mm, "<u2").reshape(320, 480)
    assert px[0, 0] == 0xF800 and px[100, 10] == 0x07E0, (hex(px[0, 0]), hex(px[100, 10]))
    assert writes[-1] == (0, 960 * 320)
    fb.show(surf)                      # unchanged -> no write
    assert len(writes) == 1
    surf.fill((0, 0, 255), (0, 200, 1, 3))   # touch rows 200..202
    fb.show(surf)
    assert writes[-1] == (200 * 960, 3 * 960), writes[-1]
    assert px[200, 0] == 0x001F
    # 32bpp BGRA + rotation 90 (portrait logical on landscape panel)
    fb2 = FBDisplay.__new__(FBDisplay)
    fb2.rotation, fb2.fbw, fb2.fbh, fb2.bpp, fb2.Bpp = 90, 480, 320, 32, 4
    fb2.roff, fb2.goff, fb2.boff = 16, 8, 0
    fb2.stride, fb2.base, fb2.last = 1920, 0, None
    fb2.mm = mmap.mmap(-1, 1920 * 320)
    s2 = pygame.Surface((320, 480)); s2.fill((10, 20, 30))
    fb2.show(s2)
    p = np.frombuffer(fb2.mm, np.uint8).reshape(320, 480, 4)[5, 5]
    assert tuple(p) == (30, 20, 10, 255), p
    print("framebuffer: OK")
    print("ALL PASS")


if __name__ == "__main__":
    main()
