"""Gathers everything knowable about the port the Pi is plugged into."""
import glob
import json
import re
import ssl
import threading
import time
import urllib.request

from .. import __version__
from .. import netutil as N
from .discovery import Sniffer


def ethtool_info(iface):
    rc, out = N.sh(["ethtool", iface], 5)
    kv, cur = [], None
    if rc == 127:
        return [("ethtool", "not installed")]
    for line in out.splitlines()[1:]:
        if not line.strip():
            continue
        body = line.lstrip("\t")
        if body.startswith(" ") and cur is not None:
            kv[cur] = (kv[cur][0], kv[cur][1] + " " + body.strip())
            continue
        if ":" in body:
            k, v = body.split(":", 1)
            kv.append((k.strip(), v.strip()))
            cur = len(kv) - 1
    keep = ("Speed", "Duplex", "Auto-negotiation", "Port", "Link detected", "MDI-X",
            "Supported link modes", "Advertised link modes", "Link partner advertised link modes",
            "Link partner advertised auto-negotiation", "Supports Wake-on", "Wake-on",
            "Supported pause frame use", "Link partner advertised pause frame use")
    return [(k, v) for k, v in kv if k in keep]


def driver_info(iface):
    rc, out = N.sh(["ethtool", "-i", iface], 5)
    kv = []
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            if k.strip() in ("driver", "version", "firmware-version", "bus-info") and v.strip():
                kv.append((k.strip().capitalize(), v.strip()))
    return kv


def counters(iface):
    base = f"/sys/class/net/{iface}"
    g = lambda n: N.readf(f"{base}/statistics/{n}", "?")
    return [("RX / TX bytes", f"{_hb(g('rx_bytes'))} / {_hb(g('tx_bytes'))}"),
            ("RX / TX errors", f"{g('rx_errors')} / {g('tx_errors')}"),
            ("CRC / frame err", f"{g('rx_crc_errors')} / {g('rx_frame_errors')}"),
            ("Drops / collisions", f"{g('rx_dropped')} / {g('collisions')}"),
            ("Link flaps", N.readf(f"{base}/carrier_changes", "?"))]


def _hb(v):
    try:
        n = float(v)
    except ValueError:
        return v
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} PB"


def dhcp_info(iface):
    """Return list of (label, value) from NetworkManager, dhcpcd or dhclient."""
    labels = {"dhcp_server_identifier": "DHCP server", "dhcp_lease_time": "Lease time",
              "expiry": "Lease expiry", "domain_name": "Domain", "domain_search": "Search",
              "domain_name_servers": "DNS (DHCP)", "ntp_servers": "NTP servers",
              "routers": "Router", "subnet_mask": "Subnet mask", "ip_address": "Address",
              "broadcast_address": "Broadcast", "interface_mtu": "MTU (DHCP)",
              "host_name": "Hostname", "tftp_server_name": "TFTP (66)", "bootfile_name": "Bootfile (67)",
              "vendor_encapsulated_options": "Vendor opts (43)", "wpad": "WPAD (252)",
              "dhcp_renewal_time": "Renew (T1)", "dhcp_rebinding_time": "Rebind (T2)"}
    opts = {}
    if N.have("nmcli"):
        rc, out = N.sh(["nmcli", "-t", "-f", "DHCP4", "device", "show", iface], 5)
        for line in out.splitlines():
            if ":" in line and "=" in line:
                k, v = line.split(":", 1)[1].split("=", 1)
                opts[k.strip()] = v.strip()
    if not opts and N.have("dhcpcd"):
        rc, out = N.sh(["dhcpcd", "-U", iface], 5)
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                opts[k.strip()] = v.strip().strip("'")
    if not opts:
        files = sorted(glob.glob(f"/var/lib/dhcp/dhclient*{iface}*.lease*") +
                       glob.glob("/var/lib/dhcp/dhclient.leases"))
        for f in files[-1:]:
            txt = N.readf(f)
            block = txt.split("lease {")[-1]
            for m in re.finditer(r"option ([\w-]+) (.+?);", block):
                opts[m.group(1).replace("-", "_")] = m.group(2).strip('"')
            m = re.search(r"expire \d+ (.+?);", block)
            if m:
                opts["expiry"] = m.group(1)
    if not opts:
        return []
    if "dhcp_lease_time" in opts and opts["dhcp_lease_time"].isdigit():
        s = int(opts["dhcp_lease_time"])
        opts["dhcp_lease_time"] = f"{s}s ({s / 3600:.1f} h)"
    if "expiry" in opts and opts["expiry"].isdigit():
        opts["expiry"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(int(opts["expiry"])))
    first = ["dhcp_server_identifier", "ip_address", "subnet_mask", "routers",
             "domain_name_servers", "domain_name", "domain_search", "dhcp_lease_time", "expiry",
             "ntp_servers"]
    skip = {"requested_" + k for k in labels} | {"next_server", "network_number"}
    order = [k for k in first if k in opts] + sorted(k for k in opts if k not in first)
    return [(labels.get(k, k), opts[k]) for k in order
            if not k.startswith("requested_") and k not in skip]


def lldpd_neighbors(iface):
    if not N.have("lldpcli"):
        return None
    rc, out = N.sh(["lldpcli", "-f", "keyvalue", "show", "neighbors", "details", "ports", iface], 5)
    if rc != 0:
        return None
    pre = f"lldp.{iface}."
    nbrs = []
    for line in out.splitlines():
        if not line.startswith(pre) or "=" not in line:
            continue
        k, v = line[len(pre):].split("=", 1)
        if k == "via" or not nbrs:
            nbrs.append({"via": v if k == "via" else "?", "kv": [], "s": {}})
        n = nbrs[-1]
        if k == "via":
            continue
        n["kv"].append((k, v))
        s = n["s"]
        if k == "chassis.name":
            s["name"] = v
        elif k in ("port.ifname", "port.local", "port.mac") and "port_id" not in s:
            s["port_id"] = v
        elif k == "port.descr":
            s["port_descr"] = v
        elif k == "chassis.mgmt-ip" and "mgmt" not in s:
            s["mgmt"] = v
        elif k in ("vlan.vlan-id", "vlan.vid") and v.isdigit():
            s.setdefault("pvid", int(v))
        elif k.startswith("port.auto-negotiation.current"):
            s["mau"] = v
    return nbrs


def public_info():
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request("https://speed.cloudflare.com/cdn-cgi/trace",
                                     headers={"User-Agent": f"netmon/{__version__}"})
        with urllib.request.urlopen(req, timeout=6, context=ctx) as r:
            d = dict(l.split("=", 1) for l in r.read().decode().splitlines() if "=" in l)
        return [("Internet", "reachable"), ("Public IP", d.get("ip", "?")),
                ("Edge / country", f"Cloudflare {d.get('colo', '?')} / {d.get('loc', '?')}")]
    except Exception as e:
        return [("Internet", f"unreachable ({type(e).__name__})")]


class PortScan:
    def __init__(self, iface, duration=65):
        self.iface = iface
        self.duration = duration
        self.sections = {}         # name -> kv list
        self.lldpd = None
        self._v = 0
        self.wireless = N.is_wireless(iface)
        self.wifi = {}
        # switches don't send LLDP/CDP/STP over Wi-Fi; a short capture still shows VLAN/broadcasts
        self.sniffer = Sniffer(iface, min(duration, 15) if self.wireless else duration)
        self.cancel = False

    @property
    def version(self):
        return self._v + self.sniffer.version

    @property
    def running(self):
        return self.sniffer.is_alive()

    def start(self):
        self.sniffer.start()
        threading.Thread(target=self._local, daemon=True).start()
        threading.Thread(target=self._public, daemon=True).start()
        threading.Thread(target=self._lldpd_loop, daemon=True).start()

    def stop(self):
        self.cancel = True
        self.sniffer.cancel = True

    def _put(self, name, kv):
        self.sections[name] = kv
        self._v += 1

    def _local(self):
        i = self.iface
        li = N.link_info(i)
        if not li.get("exists"):
            self._put("Link", [("Interface", f"{i} not found")])
            return
        vend = N.oui_vendor(li["mac"])
        link = [("Interface", i), ("State", f"{li['oper']} (carrier {'yes' if li['carrier'] else 'no'})"),
                ("MAC", f"{li['mac']}" + (f" ({vend})" if vend else "")), ("MTU", li["mtu"])]
        det = N.iface_details(i)
        link.insert(1, ("Type", det["label"] + (f" — {det['product']}" if det["product"] else "")))
        if li["wireless"]:
            from . import wifi as W
            lk = W.link(i)
            self.wifi = lk
            if lk.get("connected"):
                vend = N.oui_vendor(lk.get("bssid", ""))
                link += [("SSID", lk.get("ssid", "?")),
                         ("BSSID", lk.get("bssid", "?") + (f" ({vend})" if vend else "")),
                         ("Frequency", f"{lk.get('freq', 0):.0f} MHz, ch {lk.get('channel')} "
                                       f"({lk.get('band')})"),
                         ("Signal", f"{lk.get('signal')} dBm")]
                link += W.station_info(i)
            else:
                link.append(("Wi-Fi", "not associated"))
        else:
            link += ethtool_info(i)
        link += driver_info(i)
        self._put("Link", link)
        self._put("Counters", counters(i))
        ipkv = []
        for a in N.ip_addrs(i):
            fam = "IPv4" if a.get("family") == "inet" else "IPv6"
            extra = []
            if a.get("dynamic"):
                extra.append("dynamic")
            if a.get("scope") and a.get("scope") != "global":
                extra.append(a["scope"])
            ipkv.append((fam, f"{a.get('local')}/{a.get('prefixlen')}" +
                         (f" ({', '.join(extra)})" if extra else "")))
        if not ipkv:
            ipkv.append(("IPv4", "none (no DHCP lease?)"))
        gw = N.gateway_for(i)
        if gw:
            ipkv.append(("Gateway", gw))
            N.sh(["ping", "-n", "-c", "1", "-W", "1", gw], 3)
            rc, out = N.sh(["ip", "-j", "neigh", "show", gw, "dev", i], 3)
            try:
                lladdr = json.loads(out)[0].get("lladdr")
            except Exception:
                lladdr = None
            if lladdr:
                v = N.oui_vendor(lladdr)
                ipkv.append(("Gateway MAC", lladdr + (f" ({v})" if v else "")))
        else:
            ipkv.append(("Gateway", "none"))
        ipkv.append(("DNS servers", ", ".join(N.dns_servers(i)) or "none"))
        sd = N.search_domains()
        if sd:
            ipkv.append(("Search domain", " ".join(sd)))
        self._put("IP", ipkv)
        d = dhcp_info(i)
        self._put("DHCP", d or [("DHCP", "no lease info (static IP or unknown client)")])

    def _public(self):
        self._put("Internet", public_info())

    def _lldpd_loop(self):
        while not self.cancel:
            n = lldpd_neighbors(self.iface)
            if n is not None and n != self.lldpd:
                self.lldpd = n
                self._v += 1
            if not self.running and self.sections.get("Link"):
                break
            for _ in range(10):
                if self.cancel:
                    return
                time.sleep(0.5)

    # ------------------------------------------------------------------ views
    def summary(self):
        sn = self.sniffer
        lldp = [v["s"] for v in sn.lldp.values()]
        cdp = [v["s"] for v in sn.cdp.values()]
        lldpd = [n["s"] for n in (self.lldpd or [])]
        allsrc = lldp + cdp + lldpd

        def first(key):
            for s in allsrc:
                if s.get(key) not in (None, ""):
                    return s[key]
            return None

        out = {"name": first("name") or first("chassis"), "port": first("port_id"),
               "port_descr": first("port_descr"), "mgmt": first("mgmt"),
               "mau": first("mau"), "poe": first("poe")}
        vlan, vsrc = None, None
        for s, src in [(x, "LLDP") for x in lldp] + [(x, "CDP") for x in cdp] + \
                      [(x, "lldpd") for x in lldpd]:
            v = s.get("pvid") or s.get("native_vlan")
            if v:
                vlan, vsrc = v, src
                break
        names = {}
        for s in lldp:
            names.update(s.get("vlan_names", {}))
        if vlan is None:
            for st in sn.stp.values():
                v = st["s"].get("vlan")
                if v:
                    vlan, vsrc = v, "STP"
                    break
        out["vlan"] = vlan
        out["vlan_src"] = vsrc
        out["vlan_name"] = names.get(vlan) if vlan else None
        out["voice_vlan"] = first("voice_vlan")
        out["tagged"] = sorted(v for v in sn.vlans if v)
        return out

    def lines(self, T):
        L = []

        def head(t):
            L.append(("", None))
            L.append((f"── {t} ──", T.HEAD))

        def kvs(kv, color=None):
            for k, v in kv:
                v = str(v)
                for j, part in enumerate(v.split("\n")):
                    L.append((f"{(k if j == 0 else ''):<16} {part}", color))

        sn = self.sniffer
        if sn.error:
            L.append((f"Capture: {sn.error}", T.WARN))
        if sn.eapol:
            head("802.1X")
            L.append(("Port is asking for 802.1X authentication", T.WARN))
            kvs([("From", sn.eapol["s"].get("src", "?"))] + sn.eapol["kv"])
        for src, v in sn.lldp.items():
            head(f"Switch via LLDP ({v['seen']})")
            kvs(v["kv"])
        for src, v in sn.cdp.items():
            head(f"Switch via CDP ({v['seen']})")
            kvs(v["kv"])
        if self.lldpd:
            have = {"LLDP"} if sn.lldp else set()
            if sn.cdp:
                have.add("CDPv2")
                have.add("CDPv1")
            for n in self.lldpd:
                if n["via"] in have:
                    continue
                head(f"lldpd neighbour via {n['via']}")
                kvs(n["kv"])
        if sn.vlans or sn.frames:
            head("VLANs observed on wire")
            tagged = sorted(sn.vlans.items())
            if tagged:
                kvs([("Tagged VLANs", ", ".join(f"{v}" for v, _ in tagged))])
                L.append(("Tagged frames mean this port is a trunk (or has a tagged "
                          "voice VLAN).", T.DIM))
            else:
                kvs([("Tagged VLANs", "none seen (access port)")])
            kvs([("Frames seen", f"{sn.frames} ({sn.untagged} untagged)"),
                 ("Unique MACs", str(len(sn.macs)))])
        for key, v in sorted(sn.stp.items(), key=lambda kv: str(kv[0])):
            head(f"Spanning tree ({v['seen']})")
            kvs(v["kv"])
        if sn.dtp:
            head("DTP (Cisco trunk negotiation)")
            kvs(sn.dtp["kv"])
            L.append(("Port negotiates trunking - consider 'switchport nonegotiate'.", T.WARN))
        if sn.vtp:
            head("VTP")
            kvs(sn.vtp["kv"])
        if sn.lacp:
            head("LACP")
            L.append(("Switch port is configured for link aggregation.", T.WARN))
            kvs(sn.lacp["kv"])
        for name in ("Link", "Counters", "IP", "DHCP", "Internet"):
            if name in self.sections:
                head(name)
                kvs(self.sections[name])
        while L and L[0][0] == "":
            L.pop(0)
        return L
