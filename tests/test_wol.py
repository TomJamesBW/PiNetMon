"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon.tools import wol as W
    for s in ("AA:BB:CC:DD:EE:FF", "aa-bb-cc-dd-ee-ff", "aabb.ccdd.eeff", "AABBCCDDEEFF", " aa:bb:cc:dd:ee:ff "):
        assert W.normalize_mac(s) == "aa:bb:cc:dd:ee:ff", s
    for bad in ("aa:bb:cc:dd:ee", "zz:bb:cc:dd:ee:ff", "01:00:5e:00:00:01", ""):
        try: W.normalize_mac(bad); raise AssertionError(bad)
        except ValueError: pass
    p = W.magic_packet("aa:bb:cc:dd:ee:ff")
    assert len(p) == 102 and p[:6] == b"\xff" * 6 and p[6:12] == bytes.fromhex("aabbccddeeff") and p.count(bytes.fromhex("aabbccddeeff")) == 16
    print("wol units: PASS")
    if len(sys.argv) > 1 and sys.argv[1] == "send":
        for line in W.send("00:11:22:33:44:55", "eth0", "subnet", 9, repeat=1):
            print("  sent:", line)


if __name__ == "__main__":
    main()
