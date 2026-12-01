"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, shutil, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon import netutil as N

    R = "/tmp/fakespeed"
    shutil.rmtree(R, ignore_errors=True)
    NET, DEV, BUS = f"{R}/class/net", f"{R}/devices", f"{R}/bus/usb/devices"
    os.makedirs(NET); os.makedirs(BUS)

    def nic(name, path, usb=None):
        """usb = (speed, version) puts a 'speed'/'version' on the parent USB device dir."""
        d = f"{DEV}/{path}"
        os.makedirs(d, exist_ok=True)
        if usb:
            parent = os.path.dirname(d)
            open(f"{parent}/speed", "w").write(f"{usb[0]}\n")
            open(f"{parent}/version", "w").write(f" {usb[1]}\n")
        os.makedirs(f"{NET}/{name}")
        os.symlink(d, f"{NET}/{name}/device")

    def roothub(name, speed):
        os.makedirs(f"{BUS}/{name}", exist_ok=True)
        open(f"{BUS}/{name}/speed", "w").write(f"{speed}\n")

    roothub("usb1", 480)
    nic("pi3b", "platform/soc/usb1/1-1/1-1.1/1-1.1:1.0", (480, "2.00"))          # smsc95xx 100M
    nic("pi3bplus", "platform/soc/usb1/1-1/1-1.1/1-1.1.1/1-1.1.1:1.0", (480, "2.10"))  # lan78xx 1G
    nic("pi4", "platform/scb/fd580000.ethernet")                                    # bcmgenet 1G
    nic("usb3in3", "platform/scb/pcie/usb2/2-1/2-1:1.0", (5000, "3.20"))
    nic("usb3in2", "platform/scb/pcie/usb1/1-1/1-1.3/1-1.3:1.0", (480, "3.20"))
    nic("usb2only", "platform/scb/pcie/usb1/1-1/1-1.4/1-1.4:1.0", (480, "2.10"))
    pm = lambda n, s: N.practical_max(n, s, NET, BUS)

    assert N.usb_link("pi4", NET) is None and N.usb_link("usb3in3", NET) == {"mbps": 5000.0, "version": "3.20"}
    cases = {"pi3b": (100,), "pi3bplus": (1000,), "pi4": (1000,), "usb3in3": (1000,), "usb3in2": (1000,), "usb2only": (1000,)}
    out = {}
    for n, (s,) in cases.items():
        out[n] = pm(n, s)
        print(f"  {n:<9} {s:>5}M -> {out[n]}")
    assert out["pi3b"] == (94, "≈94 Mbps (via USB 2.0)", "")
    assert out["pi3bplus"][0] == 300 and "limited by its USB 2.0" in out["pi3bplus"][1] and not out["pi3bplus"][2]
    assert out["pi4"] == (940, "≈940 Mbps", "")
    assert out["usb3in3"] == (940, "≈940 Mbps (via USB 3)", "")
    assert out["usb3in2"][0] == 300 and not out["usb3in2"][2]          # no USB3 root hub yet -> no tip
    roothub("usb2", 5000)
    assert "blue USB 3 port" in pm("usb3in2", 1000)[2]                  # now there is one -> tip
    assert pm("usb2only", 1000)[2] == ""                                 # USB 2-only adapter: no tip
    assert pm("pi4", None) == (None, "", "")
    print("practical max: ALL PASS")


if __name__ == "__main__":
    main()
