"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    """End-to-end DNS screen tests: results reach the screen, empty answers are diagnosed."""
    import os, sys
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["NETMON_CONFIG"] = "/tmp/netmon-dns-test.json"
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    if os.path.exists("/tmp/netmon-dns-test.json"):
        os.remove("/tmp/netmon-dns-test.json")
    import pygame
    pygame.font.init()
    from netmon import netutil as N
    from netmon.config import Config
    from netmon.display import HeadlessDisplay
    from netmon.app import App
    from netmon.screens import dns as D
    from netmon.screens.dns import DnsScreen, parse_doh

    MX_OK = """;; Got answer:
;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1
;; flags: qr rd ra; QUERY: 1, ANSWER: 1, AUTHORITY: 0, ADDITIONAL: 1

;; ANSWER SECTION:
example.com.		3600	IN	MX	0 example-com.mail.protection.outlook.com.

;; Query time: 21 msec
;; SERVER: 10.100.12.10#53(10.100.12.10) (UDP)
"""
    # Internal AD zone with the same name: exists, but has no MX -> NOERROR/NODATA + SOA
    MX_NODATA = """;; Got answer:
;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 2
;; flags: qr aa rd ra; QUERY: 1, ANSWER: 0, AUTHORITY: 1, ADDITIONAL: 1

;; AUTHORITY SECTION:
example.com.		3600	IN	SOA	dc01.example.local. hostmaster.example.local. 812 900 600 86400 3600

;; Query time: 1 msec
;; SERVER: 10.100.12.10#53(10.100.12.10) (UDP)
"""
    # Header claims an answer but no section header follows (guards against parser gaps)
    MX_ODD = """;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 3
;; flags: qr rd ra; QUERY: 1, ANSWER: 2, AUTHORITY: 0, ADDITIONAL: 0
example.com. 300 IN MX 10 a.example.com.
"""
    PUBLIC = parse_doh({"Status": 0, "RD": True, "RA": True, "Answer": [
        {"name": "example.com.", "type": 15, "TTL": 3600, "data": "0 example-com.mail.protection.outlook.com."}]},
        "1.1.1.1 DoH")
    assert PUBLIC["sections"]["Answer"][0][2:] == ("MX", "0 example-com.mail.protection.outlook.com.")
    assert PUBLIC["status"] == "NOERROR" and PUBLIC["flags"] == "rd ra"
    assert parse_doh({"Status": 3}, "x")["status"] == "NXDOMAIN"

    state = {"dig": MX_OK, "intercepted": False, "calls": []}
    real_sh = N.sh
    N.sh = lambda cmd, timeout=8: (state["calls"].append(cmd), (0, state["dig"]))[1] \
        if cmd[0] == "dig" else real_sh(cmd, timeout)
    N.have = lambda c: True
    N.gateway_for = lambda i: "10.100.12.1"
    N.dns_servers = lambda i=None: ["10.100.12.10"]
    D.doh_query = lambda name, typ, timeout=6: dict(PUBLIC, qtime=30)
    DnsScreen.intercepted = lambda self: state["intercepted"]

    app = App(Config(), HeadlessDisplay((480, 320)))
    scr = DnsScreen(app)
    app.push(scr)
    scr.set_target("example.com")
    while scr.btn_type.label != "Type MX":
        scr.cycle_type()

    def query():
        x, y = scr.btn_go.rect.center
        app.handle(("down", x, y, x, y)); app.handle(("up", x, y, x, y))
        for _ in range(200):
            app.step(0.01)
            if scr.job and not scr.job.running and scr.idx == len(scr.job.lines):
                break
        return [t for t, _ in scr.log.src]

    def server(label):
        while scr.btn_srv.label != label:
            scr.cycle_server()

    # 1. normal answer: shown, no diagnosis
    shown = query()
    assert any("MX    0 example-com.mail.protection.outlook.com." in t for t in shown), shown
    assert not any("Cross-check" in t for t in shown) and scr.btn_go.label == "▶ Query"

    # 2. split-horizon internal zone: NOERROR/empty -> public records + split-horizon explanation
    state["dig"] = MX_NODATA
    shown = query()
    print("split-horizon:\n  " + "\n  ".join(shown))
    assert any("Public DNS has 1 record(s)" in t for t in shown)
    assert any("split-horizon" in t for t in shown) and any("Zone answered by: dc01.example.local." in t for t in shown)
    assert not any("INTERCEPTION" in t for t in shown)

    # 3. interception: same symptom, different verdict
    state["intercepted"] = True
    server("Server: 1.1.1.1")
    shown = query()
    assert any("DNS INTERCEPTION" in t for t in shown) and any("@1.1.1.1" in " ".join(c) for c in state["calls"])
    app.render(); pygame.image.save(app.display.frame, "/tmp/dns_intercept.png")

    # 4. compare all: includes DoH row and flags disagreement + interception
    server("Server: Compare all")
    shown = query()
    print("compare:\n  " + "\n  ".join(shown))
    assert any(t.startswith("✓ 1.1.1.1 DoH: NOERROR") for t in shown)
    assert sum(1 for t in shown if "(empty)" in t) == 5
    assert any("5 server(s) disagree" in t for t in shown) and any("INTERCEPTION" in t for t in shown)
    app.render(); pygame.image.save(app.display.frame, "/tmp/dns_compare.png")

    # 5. agreement: no warning
    state["dig"], state["intercepted"] = MX_OK, False
    shown = query()
    assert any("All servers agree with public DNS." in t for t in shown)

    # 6. DoH as the chosen server
    server("Server: DoH (HTTPS)")
    shown = query()
    assert any("Server: 1.1.1.1 DoH" in t for t in shown) and not any("Cross-check" in t for t in shown)

    # 7. parser safety net + raw toggle
    server("Server: System")
    state["dig"] = MX_ODD
    shown = query()
    assert any("Header says 2 answer(s) but 0 were read" in t for t in shown)
    assert any("example.com. 300 IN MX 10 a.example.com." in t for t in shown)
    state["dig"] = MX_OK
    scr.toggle_raw()
    shown = query()
    assert any(t == "── raw ──" for t in shown) and any(";; SERVER: 10.100.12.10" in t for t in shown)
    print("dns screen: ALL PASS")


if __name__ == "__main__":
    main()
