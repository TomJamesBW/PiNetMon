"""Tests → Port Spoof: listeners open and shut, banners, hit counts and the screen."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, socket, sys, tempfile, time
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    cfg_path = os.path.join(tempfile.mkdtemp(), "netmon.json")
    os.environ["NETMON_CONFIG"] = cfg_path
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon.tools import portspoof as PSF

    assert PSF.parse_custom("9000-9002, 8000") == [8000, 9000, 9001, 9002]
    for bad in ("", "abc", "0", "70000", "1-100"):
        try:
            PSF.parse_custom(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert PSF.custom_to_text([9001, 8000, 9001]) == "8000,9001"
    assert PSF.name(3389) == "RDP"

    proc = tempfile.mkdtemp()
    with open(os.path.join(proc, "tcp"), "w") as f:
        f.write("  sl  local_address rem_address   st\n"
                "   0: 00000000:0016 00000000:0000 0A 0\n"          # 22 listening
                "   1: 0100007F:1F90 0100007F:9C40 01 0\n")         # 8080 established
    with open(os.path.join(proc, "tcp6"), "w") as f:
        f.write("  sl  local_address rem_address   st\n"
                "   0: 00000000000000000000000000000000:01BD 00000000000000000000000000000000:0000 0A 0\n")
    assert PSF.system_listeners(proc) == {22, 445}

    sp = PSF.Spoofer()
    sp.label = "Lab-Unit"
    with socket.socket() as probe:                     # find a free high port
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    assert sp.toggle(port) is None and sp.is_open(port)
    with socket.create_connection(("127.0.0.1", port), 2) as c:
        assert c.recv(100) == f"Lab-Unit port spoof tcp/{port}\r\n".encode()
    for _ in range(50):
        if sp.hits:
            break
        time.sleep(0.02)
    assert sp.hits == 1 and sp.ports[port]["hits"] == 1 and sp.ports[port]["last"] == "127.0.0.1"
    other = PSF.Spoofer()
    assert other.open(port) == "in use by another service" and other.errors[port]
    sp.toggle(port)
    assert not sp.is_open(port)
    try:
        socket.create_connection(("127.0.0.1", port), 1).close()
        raise AssertionError("still open after shut")
    except ConnectionRefusedError:
        pass
    assert sp.open(port) is None, "reopen right after shut"
    sp.shut_all()
    assert sp.open_ports() == []
    print("portspoof units: PASS")

    import pygame
    pygame.font.init()
    from netmon.config import Config
    from netmon.display import HeadlessDisplay
    from netmon.app import App
    from netmon.screens.portspoof import PortSpoofScreen
    for size in [(480, 320), (320, 480)]:
        cfg = Config()
        cfg.data["interface"] = "lo"
        app = App(cfg, HeadlessDisplay(size))
        s = PortSpoofScreen(app)
        app.push(s)
        assert [r["port"] for r in s.list.items][:3] == [21, 22, 23]
        s.set_custom(str(port))
        assert cfg.get("portspoof_custom") == str(port) and PSF.SPOOFER.is_open(port)
        assert s.list.items[0] == {"port": port, "name": PSF.name(port), "added": True}
        app.step(0.02)
        app.render()
        s.tap_port(s.list.items[0])
        assert not PSF.SPOOFER.is_open(port)
        s.set_custom("nope")
        assert "Invalid" in s.message[0]
        s.clear_custom()
        assert cfg.get("portspoof_custom") == "" and s.list.items[0]["port"] == 21
        s.shut_all()
    print("portspoof screen: PASS")


if __name__ == "__main__":
    main()
