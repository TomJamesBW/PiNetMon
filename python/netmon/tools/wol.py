"""Wake-on-LAN magic packets."""
import ipaddress
import re
import socket
import time

from .. import netutil as N

SO_BINDTODEVICE = getattr(socket, "SO_BINDTODEVICE", 25)


def normalize_mac(s):
    """Accepts aa:bb:cc:dd:ee:ff, aa-bb-..., aabb.ccdd.eeff or aabbccddeeff."""
    h = re.sub(r"[^0-9a-fA-F]", "", s or "")
    if len(h) != 12 or re.search(r"[^0-9a-fA-F:\-. ]", (s or "").strip()):
        raise ValueError(f"'{s}' is not a MAC address")
    if int(h[:2], 16) & 1:
        raise ValueError("that's a multicast MAC, not a device")
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)).lower()


def magic_packet(mac):
    return b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16


def subnet_broadcast(iface):
    cidr = N.ipv4_cidr(iface)
    if not cidr:
        return None
    return str(ipaddress.ip_interface(cidr).network.broadcast_address)


def send(mac, iface, dest="subnet", port=9, repeat=3):
    """Send the magic packet. dest: 'subnet' | 'global' | an IP (directed broadcast or host).
    Returns a list of human-readable descriptions of what was sent."""
    mac = normalize_mac(mac)
    payload = magic_packet(mac)
    sent = []
    targets = []
    if dest == "subnet":
        b = subnet_broadcast(iface)
        targets = [b] if b else []
        targets.append("255.255.255.255")
    elif dest == "global":
        targets = ["255.255.255.255"]
    else:
        targets = [dest]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        s.setsockopt(socket.SOL_SOCKET, SO_BINDTODEVICE, iface.encode())
    except OSError:
        pass
    for t in dict.fromkeys(targets):
        for _ in range(repeat):
            try:
                s.sendto(payload, (t, port))
            except OSError as e:
                sent.append(f"✗ UDP to {t}:{port}: {e.strerror}")
                break
        else:
            sent.append(f"UDP {t}:{port} ×{repeat}")
    s.close()
    # raw Ethernet WoL frame (EtherType 0x0842): reaches NICs that only watch L2
    li = N.link_info(iface)
    if li.get("mac"):
        try:
            r = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
            r.bind((iface, 0))
            frame = b"\xff" * 6 + bytes.fromhex(li["mac"].replace(":", "")) + b"\x08\x42" + payload
            for _ in range(repeat):
                r.send(frame)
            r.close()
            sent.append(f"Ethernet 0x0842 broadcast ×{repeat}")
        except (PermissionError, OSError):
            pass
    return sent


def wait_awake(job, ip, iface, timeout=180):
    """Ping until the host answers (ThreadJob helper). Returns seconds taken or None."""
    from .. import theme as T
    t0 = time.time()
    job.emit(f"Waiting for {ip} to answer ping (up to {timeout // 60} min)…", T.DIM)
    while time.time() - t0 < timeout:
        if job.cancel:
            return None
        rc, _ = N.sh(["ping", "-n", "-c", "1", "-W", "1", ip], 3)
        if rc == 0:
            took = time.time() - t0
            job.emit(f"✓ {ip} is awake (answered after {took:.0f}s)", T.GOOD)
            return took
        time.sleep(1)
    job.emit(f"✗ {ip} did not answer within {timeout // 60} min. Check WoL is enabled in BIOS/NIC "
             "and the PC has standby power. Some only wake from sleep, not from full power-off.",
             T.BAD)
    return None
