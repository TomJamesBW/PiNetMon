"""Pulsed unicast traffic to make the connected switch's activity LED identifiable."""
import socket
import time

from .. import netutil as N, theme as T


def blink(job, iface, seconds=10):
    li = N.link_info(iface)
    if not li.get("exists") or N.is_wireless(iface):
        job.emit("Blink needs a wired Ethernet interface.", T.WARN)
        return
    if not li.get("carrier"):
        job.emit(f"{iface}: no link; the switch activity LED cannot be pulsed.", T.WARN)
        return
    # Never use a gateway on a different interface or broadcast across the LAN.
    target = N.default_gateway(iface)
    if not N.ipv4_cidr(iface) or not target:
        job.emit(f"{iface} needs an IPv4 address and its own gateway for traffic blinking.", T.WARN)
        return
    job.emit(f"Pulsing traffic on {iface} to {target} for {seconds}s.", T.HEAD)
    job.emit("Look for a half-second activity pulse each second. Other traffic and switch LED settings can hide the pattern.", T.DIM)
    job.emit("This pulses traffic; it does not command the switch's locate LED or blink the Pi adapter's identify LED.", T.DIM)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        # Fail closed if binding isn't supported; traffic must use the requested port.
        s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_BINDTODEVICE", 25), iface.encode() + b"\0")
        s.settimeout(0.2)
        payload = b"NetMon port blink\0".ljust(1024, b"\0")
        end = time.monotonic() + seconds
        packets = 0
        while not job.cancel and time.monotonic() < end:
            cycle = time.monotonic()
            while not job.cancel and time.monotonic() < min(cycle + 0.5, end):
                s.sendto(payload, (target, 9))
                packets += 1
                time.sleep(0.01)
            while not job.cancel and time.monotonic() < min(cycle + 1, end):
                time.sleep(0.02)
    job.emit(f"{'Stopped' if job.cancel else 'Finished'}: {packets} packets sent. LED behaviour is switch-dependent.", T.DIM)
