"""Isolated adapter for the original standalone regression script."""
from _script_runner import load_script_tests


def load_tests(loader, tests, pattern):
    return load_script_tests(__file__)


def main():
    import os, sys, shutil
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from netmon import netutil as N

    R = "/tmp/fakesys"
    shutil.rmtree(R, ignore_errors=True)
    NET = f"{R}/class/net"
    os.makedirs(NET)

    def dev(name, devpath, driver, carrier="0", wireless=False, usb_strings=None, arptype="1"):
        d = f"{R}/devices/{devpath}"
        os.makedirs(d, exist_ok=True)
        drv = f"{R}/bus/drivers/{driver}"
        os.makedirs(drv, exist_ok=True)
        if not os.path.exists(d + "/driver"):
            os.symlink(drv, d + "/driver")
        if usb_strings:
            parent = os.path.dirname(d)
            for k, v in usb_strings.items():
                open(f"{parent}/{k}", "w").write(v + "\n")
        n = f"{NET}/{name}"
        os.makedirs(n)
        os.symlink(d, n + "/device")
        open(n + "/carrier", "w").write(carrier)
        open(n + "/type", "w").write(arptype)
        if wireless:
            os.makedirs(n + "/wireless")

    dev("eth0", "platform/soc/usb1/1-1/1-1.1/1-1.1:1.0", "smsc95xx", carrier="0")
    dev("eth1", "platform/soc/usb1/1-1/1-1.3/1-1.3:1.0", "r8152", carrier="1",
        usb_strings={"manufacturer": "Realtek", "product": "USB 10/100/1000 LAN"})
    dev("wlan0", "platform/soc/mmc1/mmc1:0001/mmc1:0001:1", "brcmfmac", wireless=True)
    dev("wlan1", "platform/soc/usb1/1-1/1-1.2/1-1.2:1.0", "rtl8xxxu", wireless=True,
        usb_strings={"manufacturer": "TP-Link", "product": "TL-WN722N"})
    for v in ("lo", "docker0", "veth12ab", "tailscale0"):
        os.makedirs(f"{NET}/{v}"); open(f"{NET}/{v}/type", "w").write("1")

    L = N.list_ifaces(NET)
    for d in L:
        print(f"  {d['name']:<6} {d['label']:<17} bus={d['bus']:<8} drv={d['driver']:<9} {d['product']}")
    names = [d["name"] for d in L]
    assert names == ["eth0", "eth1", "wlan0", "wlan1"], names
    by = {d["name"]: d for d in L}
    assert by["eth0"]["label"] == "Onboard Ethernet"
    assert by["eth1"]["label"] == "USB Ethernet" and by["eth1"]["product"] == "Realtek USB 10/100/1000 LAN"
    assert by["wlan0"]["label"] == "Onboard Wi-Fi" and by["wlan1"]["label"] == "USB Wi-Fi"
    assert by["wlan1"]["product"] == "TP-Link TL-WN722N"
    # auto: onboard has no link, USB has link -> USB chosen
    assert N.pick_auto(L, NET) == "eth1"
    open(f"{NET}/eth0/carrier", "w").write("1")
    assert N.pick_auto(L, NET) == "eth0"          # onboard preferred when both have link
    open(f"{NET}/eth0/carrier", "w").write("0"); open(f"{NET}/eth1/carrier", "w").write("0")
    assert N.pick_auto(L, NET) == "eth0"          # nothing linked -> first wired
    print("ifaces: ALL PASS")


if __name__ == "__main__":
    main()
