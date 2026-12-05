"""Static IP / DHCP configuration for an Ethernet interface.

Backends, picked automatically:
  nm      NetworkManager (Raspberry Pi OS Bookworm/Trixie default). A static config is a separate
          profile "netmon-<iface>", so the original DHCP profile is never modified; reverting just
          deletes the netmon profile. "Until reboot" = profile with autoconnect off.
  dhcpcd  Older Raspberry Pi OS. Permanent = a marked block in /etc/dhcpcd.conf.
  ip      Anything else: runtime-only via `ip` (lost on reboot / DHCP renewal).
"""
import ipaddress
import os
import re
import time

from .. import netutil as N

DHCPCD_CONF = "/etc/dhcpcd.conf"


# ------------------------------------------------------------------ validation
def parse_mask(m):
    """'255.255.255.0' | '/24' | '24' -> 24. Raises ValueError."""
    m = (m or "").strip().lstrip("/")
    if not m:
        raise ValueError("subnet mask is required")
    if m.isdigit():
        p = int(m)
        if not 1 <= p <= 32:
            raise ValueError("prefix must be 1–32")
        return p
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{m}").prefixlen
    except ValueError:
        raise ValueError(f"invalid subnet mask '{m}'") from None


def validate(ip, mask, gw="", dns=""):
    """Returns {"addr","prefix","cidr","gw","dns":[...]}; raises ValueError with a readable reason."""
    try:
        addr = ipaddress.IPv4Address((ip or "").strip())
    except ValueError:
        raise ValueError(f"invalid IP address '{ip}'") from None
    if "/" in (ip or ""):
        raise ValueError("enter the mask in the Subnet field")
    prefix = parse_mask(mask)
    iface = ipaddress.IPv4Interface(f"{addr}/{prefix}")
    net = iface.network
    if addr.is_multicast or addr.is_loopback or addr.is_unspecified:
        raise ValueError(f"{addr} can't be used as a host address")
    if prefix < 31 and addr in (net.network_address, net.broadcast_address):
        kind = "network" if addr == net.network_address else "broadcast"
        raise ValueError(f"{addr} is the {kind} address of {net}")
    g = None
    if gw and gw.strip():
        try:
            g = ipaddress.IPv4Address(gw.strip())
        except ValueError:
            raise ValueError(f"invalid gateway '{gw}'") from None
        if g not in net:
            raise ValueError(f"gateway {g} is not inside {net}")
        if g == addr:
            raise ValueError("gateway can't be the same as the IP address")
    servers = []
    for d in re.split(r"[,\s]+", dns or ""):
        if not d:
            continue
        try:
            servers.append(str(ipaddress.ip_address(d)))
        except ValueError:
            raise ValueError(f"invalid DNS server '{d}'") from None
    return {"addr": str(addr), "prefix": prefix, "cidr": f"{addr}/{prefix}",
            "mask": str(net.netmask), "gw": str(g) if g else "", "dns": servers}


# ------------------------------------------------------------------ backend detection
def backend():
    if N.have("nmcli"):
        rc, out = N.sh(["nmcli", "-t", "-f", "RUNNING", "general"], 5)
        if rc == 0 and out.strip() == "running":
            return "nm"
    if N.have("dhcpcd"):
        rc, out = N.sh(["systemctl", "is-active", "dhcpcd"], 5)
        if out.strip() == "active":
            return "dhcpcd"
    return "ip"


def profile_name(iface):
    return f"netmon-{iface}"


# ------------------------------------------------------------------ current state
def current(iface, be=None):
    """{"method": dhcp|static|unknown, "source", "persistent", "cidr", "gw", "dns"}."""
    be = be or backend()
    st = {"method": "unknown", "source": "", "persistent": None,
          "cidr": N.ipv4_cidr(iface), "gw": N.default_gateway(iface) or "",
          "dns": N.dns_servers(iface), "backend": be}
    if be == "nm":
        rc, out = N.sh(["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", iface], 5)
        con = out.strip()
        if con and con != "--":
            st["source"] = con
            rc, m = N.sh(["nmcli", "-g", "ipv4.method,connection.autoconnect", "connection",
                          "show", con], 5)
            parts = m.strip().splitlines()
            meth = parts[0] if parts else ""
            st["method"] = {"auto": "dhcp", "manual": "static"}.get(meth, meth or "unknown")
            if len(parts) > 1:
                st["persistent"] = parts[1].strip() == "yes"
        else:
            st["source"] = "not connected"
    elif be == "dhcpcd":
        block = _dhcpcd_block(N.readf(DHCPCD_CONF), iface)
        st["method"] = "static" if block else "dhcp"
        st["source"] = DHCPCD_CONF if block else "dhcpcd"
        st["persistent"] = bool(block) or None
    return st


# ------------------------------------------------------------------ NetworkManager
def nm_static_cmds(iface, c, persistent=True):
    name = profile_name(iface)
    add = ["nmcli", "connection", "add", "type", "ethernet", "ifname", iface,
           "con-name", name, "ipv4.method", "manual", "ipv4.addresses", c["cidr"],
           "connection.autoconnect", "yes" if persistent else "no",
           "connection.autoconnect-priority", "100"]
    if c["gw"]:
        add += ["ipv4.gateway", c["gw"]]
    if c["dns"]:
        add += ["ipv4.dns", " ".join(c["dns"]), "ipv4.ignore-auto-dns", "yes"]
    return [["nmcli", "connection", "delete", "id", name], add,
            ["nmcli", "--wait", "20", "connection", "up", "id", name, "ifname", iface]]


def nm_dhcp_cmds(iface):
    return [["nmcli", "connection", "delete", "id", profile_name(iface)],
            ["nmcli", "--wait", "30", "device", "connect", iface]]


# ------------------------------------------------------------------ dhcpcd
def _markers(iface):
    return f"# netmon-begin {iface}", f"# netmon-end {iface}"


def _dhcpcd_block(text, iface):
    b, e = _markers(iface)
    m = re.search(re.escape(b) + r"\n(.*?)" + re.escape(e), text, re.S)
    return m.group(1) if m else ""


def dhcpcd_conf_set(text, iface, c=None):
    """Return dhcpcd.conf text with this interface's netmon block replaced (c=None removes it)."""
    b, e = _markers(iface)
    text = re.sub(r"\n?" + re.escape(b) + r"\n.*?" + re.escape(e) + r"\n?", "\n", text,
                  flags=re.S).rstrip("\n") + "\n"
    if c:
        lines = [b, f"interface {iface}", f"static ip_address={c['cidr']}"]
        if c["gw"]:
            lines.append(f"static routers={c['gw']}")
        if c["dns"]:
            lines.append(f"static domain_name_servers={' '.join(c['dns'])}")
        lines.append(e)
        text += "\n" + "\n".join(lines) + "\n"
    return text


# ------------------------------------------------------------------ plain ip (runtime only)
def ip_static_cmds(iface, c):
    cmds = [["ip", "addr", "flush", "dev", iface, "scope", "global"],
            ["ip", "addr", "add", c["cidr"], "dev", iface],
            ["ip", "link", "set", iface, "up"]]
    if c["gw"]:
        cmds.append(["ip", "route", "replace", "default", "via", c["gw"], "dev", iface])
    return cmds


def _write_resolv(servers, job):
    path = "/etc/resolv.conf"
    if os.path.islink(path):
        job.emit("DNS not changed: /etc/resolv.conf is managed by a resolver service", (242, 182, 52))
        return
    try:
        if not os.path.exists(path + ".netmon-bak") and os.path.exists(path):
            with open(path) as f, open(path + ".netmon-bak", "w") as g:
                g.write(f.read())
        with open(path, "w") as f:
            f.write("# written by NetMon\n" + "".join(f"nameserver {s}\n" for s in servers))
    except OSError as e:
        job.emit(f"Could not write DNS: {e}", (236, 84, 84))


# ------------------------------------------------------------------ apply
def _run(job, cmds, ok_rc=(0,), ignore_first=False):
    from .. import theme as T
    for i, cmd in enumerate(cmds):
        if job.cancel:
            return False
        rc, out = N.sh(cmd, 40)
        if rc not in ok_rc and not (ignore_first and i == 0):
            msg = out.strip().splitlines()[-1] if out.strip() else f"exit {rc}"
            job.emit(f"✗ {' '.join(cmd[:4])}…: {msg}", T.BAD)
            return False
    return True


def apply(job, iface, c=None, persistent=True, be=None):
    """Run in a ThreadJob. c=None means switch back to DHCP."""
    from .. import theme as T
    be = be or backend()
    mode = "DHCP" if c is None else f"static {c['cidr']}"
    job.emit(f"Applying {mode} on {iface} via {dict(nm='NetworkManager', dhcpcd='dhcpcd', ip='ip (runtime only)')[be]}…",
             T.ACCENT)
    if be == "nm":
        ok = _run(job, nm_dhcp_cmds(iface) if c is None else nm_static_cmds(iface, c, persistent),
                  ignore_first=True)
    elif be == "dhcpcd":
        if c is None or persistent:
            try:
                text = N.readf(DHCPCD_CONF)
                with open(DHCPCD_CONF, "w") as f:
                    f.write(dhcpcd_conf_set(text, iface, c))
            except OSError as e:
                job.emit(f"✗ cannot write {DHCPCD_CONF}: {e}", T.BAD)
                return False
            ok = _run(job, [["ip", "addr", "flush", "dev", iface, "scope", "global"],
                            ["systemctl", "restart", "dhcpcd"]])
        else:
            ok = _run(job, [["dhcpcd", "-x", iface]] + ip_static_cmds(iface, c), ignore_first=True)
            if ok and c["dns"]:
                _write_resolv(c["dns"], job)
    else:
        if c is None:
            ok, msg = N.renew_dhcp(iface)
            job.emit(msg, T.DIM)
        else:
            ok = _run(job, ip_static_cmds(iface, c))
            if ok and c["dns"]:
                _write_resolv(c["dns"], job)
            if ok and persistent:
                job.emit("Note: no NetworkManager/dhcpcd here, so this lasts until reboot.", T.WARN)
    if not ok:
        return False
    return verify(job, iface, c)


def verify(job, iface, c=None, wait=15):
    from .. import theme as T
    cidr = ""
    for _ in range(wait * 2):
        if job.cancel:
            return False
        cidr = N.ipv4_cidr(iface)
        if cidr and (c is None or cidr == c["cidr"]):
            break
        time.sleep(0.5)
    if c is not None and cidr != c["cidr"]:
        job.emit(f"✗ {iface} shows '{cidr or 'no IP'}' (is the cable connected?)", T.BAD)
        return False
    if not cidr:
        job.emit(f"✗ no DHCP lease on {iface} yet", T.WARN)
        return False
    gw = (c["gw"] if c else "") or N.default_gateway(iface) or ""
    job.emit(f"✓ {iface} is {cidr}" + (f", gateway {gw}" if gw else ""), T.GOOD)
    if gw:
        rc, out = N.sh(["ping", "-n", "-c", "2", "-W", "1", "-I", iface, gw], 6)
        m = re.search(r"= [\d.]+/([\d.]+)/", out)
        if rc == 0:
            job.emit(f"✓ gateway answers ping ({m.group(1) if m else '?'} ms)", T.GOOD)
        else:
            job.emit("! gateway did not answer ping (wrong gateway/VLAN, or ICMP blocked)", T.WARN)
    dns = N.dns_servers(iface)
    if dns:
        job.emit(f"DNS: {', '.join(dns)}", T.DIM)
    return True
