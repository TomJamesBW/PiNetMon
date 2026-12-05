"""Passive layer-2 discovery: LLDP, CDP, STP/RSTP/PVST+, DTP, VTP, LACP, 802.1X, VLAN tags.

Parsers return {"kv": [(label, value), ...], "s": {summary fields}} so the UI can show
everything that was received, while still pulling out the headline facts.
"""
import ipaddress
import socket
import struct
import threading
import time

ETH_P_ALL = 0x0003
SOL_PACKET = 263
PACKET_ADD_MEMBERSHIP = 1
PACKET_MR_PROMISC = 1
PACKET_AUXDATA = 8
TP_STATUS_VLAN_VALID = 1 << 4
PACKET_OUTGOING = 4

STP_MAC = bytes.fromhex("0180c2000000")
CISCO_MAC = bytes.fromhex("01000ccccccc")
PVST_MAC = bytes.fromhex("01000ccccccd")
SNAP = b"\xaa\xaa\x03"
CISCO_OUI = b"\x00\x00\x0c"


def mac(b):
    return ":".join(f"{x:02x}" for x in b)


def _txt(b):
    return b.split(b"\0")[0].decode("utf-8", "replace").strip()


def _ip(b):
    try:
        return str(ipaddress.ip_address(bytes(b)))
    except ValueError:
        return b.hex()


def _bits(val, names):
    return ", ".join(n for i, n in enumerate(names) if n and val & (1 << i)) or "none"


# ============================================================================ LLDP
LLDP_CAPS = ["Other", "Repeater", "Bridge", "WLAN AP", "Router", "Telephone", "DOCSIS",
             "Station", "C-VLAN", "S-VLAN", "TPMR"]
MAU = {10: "10BASE-T half", 11: "10BASE-T full", 15: "100BASE-TX half",
       16: "100BASE-TX full", 29: "1000BASE-T half", 30: "1000BASE-T full"}
MED_APPS = {1: "Voice", 2: "Voice signaling", 3: "Guest voice", 4: "Guest voice signaling",
            5: "Softphone voice", 6: "Video conferencing", 7: "Streaming video",
            8: "Video signaling"}
MED_INV = {5: "HW revision", 6: "FW revision", 7: "SW revision", 8: "Serial number",
           9: "Manufacturer", 10: "Model", 11: "Asset ID"}
MED_CLASS = {0: "not defined", 1: "Endpoint class I", 2: "Endpoint class II",
             3: "Endpoint class III", 4: "Network connectivity"}


def _lldp_id(sub, v, chassis):
    mac_sub = 4 if chassis else 3
    net_sub = 5 if chassis else 4
    if sub == mac_sub and len(v) == 6:
        return mac(v), "MAC"
    if sub == net_sub and len(v) >= 5:
        return _ip(v[1:]), "IP"
    names = ({1: "chassis component", 2: "interface alias", 3: "port component",
              6: "interface name", 7: "local"} if chassis else
             {1: "interface alias", 2: "port component", 5: "interface name",
              6: "agent circuit ID", 7: "local"})
    return _txt(v), names.get(sub, f"subtype {sub}")


def parse_lldp(p):
    kv, s = [], {}
    i = 0
    while i + 2 <= len(p):
        h = struct.unpack("!H", p[i:i + 2])[0]
        t, ln = h >> 9, h & 0x1FF
        v = p[i + 2:i + 2 + ln]
        i += 2 + ln
        if t == 0:
            break
        try:
            _lldp_tlv(t, v, kv, s)
        except (IndexError, struct.error):
            kv.append((f"TLV {t} (malformed)", v.hex()))
    return {"kv": kv, "s": s}


def _lldp_tlv(t, v, kv, s):
    if t == 1:
        val, kind = _lldp_id(v[0], v[1:], True)
        kv.append(("Chassis ID", f"{val} ({kind})"))
        s["chassis"] = val
    elif t == 2:
        val, kind = _lldp_id(v[0], v[1:], False)
        kv.append(("Port ID", f"{val} ({kind})"))
        s["port_id"] = val
    elif t == 3:
        kv.append(("TTL", f"{struct.unpack('!H', v[:2])[0]}s"))
    elif t == 4:
        s["port_descr"] = _txt(v)
        kv.append(("Port descr", s["port_descr"]))
    elif t == 5:
        s["name"] = _txt(v)
        kv.append(("System name", s["name"]))
    elif t == 6:
        kv.append(("System descr", _txt(v)))
        s["descr"] = _txt(v)
    elif t == 7:
        cap, en = struct.unpack("!HH", v[:4])
        kv.append(("Capabilities", _bits(cap, LLDP_CAPS)))
        kv.append(("Enabled caps", _bits(en, LLDP_CAPS)))
    elif t == 8:
        alen = v[0]
        sub = v[1]
        addr = v[2:1 + alen]
        a = _ip(addr) if sub in (1, 2) else addr.hex()
        kv.append(("Mgmt address", a))
        s.setdefault("mgmt", a)
        rest = v[1 + alen:]
        if len(rest) >= 5:
            kv.append(("Mgmt ifindex", str(struct.unpack("!I", rest[1:5])[0])))
    elif t == 127:
        _lldp_org(v[:3], v[3], v[4:], kv, s)
    else:
        kv.append((f"TLV type {t}", v.hex()))


def _lldp_org(oui, sub, d, kv, s):
    o = oui.hex()
    if o == "0080c2":                       # IEEE 802.1
        if sub == 1:
            pvid = struct.unpack("!H", d[:2])[0]
            kv.append(("Port VLAN (PVID)", str(pvid)))
            s["pvid"] = pvid
        elif sub == 2:
            fl, vid = d[0], struct.unpack("!H", d[1:3])[0]
            kv.append(("Proto VLAN", f"{vid} ({'enabled' if fl & 2 else 'disabled'})"))
        elif sub == 3:
            vid, nl = struct.unpack("!H", d[:2])[0], d[2]
            name = _txt(d[3:3 + nl])
            kv.append(("VLAN name", f"{vid} = {name}"))
            s.setdefault("vlan_names", {})[vid] = name
        elif sub == 4:
            kv.append(("Protocol identity", d[1:].hex()))
        elif sub == 7:
            st, pid = d[0], struct.unpack("!I", d[1:5])[0]
            kv.append(("Link aggregation", f"{'capable' if st & 1 else 'not capable'}, "
                                           f"{'aggregated' if st & 2 else 'not aggregated'}"
                                           + (f", agg port {pid}" if pid else "")))
        else:
            kv.append((f"802.1 subtype {sub}", d.hex()))
    elif o == "00120f":                     # IEEE 802.3
        if sub == 1:
            an, adv, mau = d[0], struct.unpack("!H", d[1:3])[0], struct.unpack("!H", d[3:5])[0]
            kv.append(("Autoneg", f"{'supported' if an & 1 else 'not supported'}, "
                                  f"{'enabled' if an & 2 else 'disabled'}"))
            kv.append(("Advertised caps", f"0x{adv:04x}"))
            mtxt = MAU.get(mau, f"MAU type {mau}")
            kv.append(("Switch port speed", mtxt))
            s["mau"] = mtxt
        elif sub == 2:
            sup, pair, cls = d[0], d[1], d[2]
            role = "PSE (switch supplies power)" if sup & 1 else "PD"
            parts = [role, f"class {cls - 1}" if cls else "class ?",
                     "pairs " + {1: "signal", 2: "spare"}.get(pair, str(pair))]
            if not sup & 4:
                parts.append("power disabled")
            if len(d) >= 8:
                req, alloc = struct.unpack("!HH", d[4:8])
                tsp = d[3]
                ptype = "Type 1" if tsp & 0x80 else "Type 2"
                prio = {1: "critical", 2: "high", 3: "low"}.get(tsp & 3, "unknown")
                parts += [ptype, f"priority {prio}", f"requested {req / 10:.1f} W",
                          f"allocated {alloc / 10:.1f} W"]
                s["poe"] = f"{alloc / 10:.1f} W allocated"
            else:
                s.setdefault("poe", "PoE capable" if sup & 2 else "PoE info")
            kv.append(("PoE (802.3)", ", ".join(parts)))
        elif sub == 4:
            kv.append(("Max frame size", str(struct.unpack("!H", d[:2])[0])))
        elif sub == 3:
            kv.append(("Link aggregation", d.hex()))
        else:
            kv.append((f"802.3 subtype {sub}", d.hex()))
    elif o == "0012bb":                     # LLDP-MED
        if sub == 1:
            caps, dev = struct.unpack("!H", d[:2])[0], d[2]
            kv.append(("MED device", MED_CLASS.get(dev, str(dev))))
            kv.append(("MED caps", _bits(caps, ["Capabilities", "Network policy", "Location",
                                                "Ext power PSE", "Ext power PD", "Inventory"])))
        elif sub == 2:
            app = d[0]
            val = int.from_bytes(d[1:4], "big")
            unknown, tagged = val >> 23 & 1, val >> 22 & 1
            vid, prio, dscp = (val >> 9) & 0xFFF, (val >> 6) & 7, val & 0x3F
            name = MED_APPS.get(app, f"app {app}")
            if unknown:
                kv.append((f"Policy {name}", "unknown/not configured"))
            else:
                kv.append((f"Policy {name}", f"VLAN {vid} {'tagged' if tagged else 'untagged'}, "
                                             f"CoS {prio}, DSCP {dscp}"))
                if app == 1:
                    s["voice_vlan"] = vid
        elif sub == 3:
            kv.append(("MED location", f"format {d[0]}: {d[1:].hex()}"))
        elif sub == 4:
            w = struct.unpack("!H", d[1:3])[0] / 10
            kv.append(("MED power", f"{w:.1f} W"))
            s.setdefault("poe", f"{w:.1f} W (MED)")
        elif sub in MED_INV:
            kv.append((MED_INV[sub], _txt(d)))
        else:
            kv.append((f"MED subtype {sub}", d.hex()))
    else:
        kv.append((f"Org {oui.hex('-')} #{sub}", d.hex()))


# ============================================================================ CDP
CDP_CAPS = ["Router", "Trans-bridge", "SR-bridge", "Switch", "Host", "IGMP", "Repeater",
            "VoIP phone", "Remotely managed", "CVTA", "MAC relay"]


def _cdp_addrs(v):
    out = []
    n = struct.unpack("!I", v[:4])[0]
    i = 4
    for _ in range(n):
        plen = v[i + 1]
        i += 2 + plen
        alen = struct.unpack("!H", v[i:i + 2])[0]
        addr = v[i + 2:i + 2 + alen]
        i += 2 + alen
        out.append(_ip(addr) if alen in (4, 16) else addr.hex())
    return out


def parse_cdp(p):
    kv, s = [("CDP version", str(p[0])), ("TTL", f"{p[1]}s")], {}
    i = 4
    while i + 4 <= len(p):
        t, ln = struct.unpack("!HH", p[i:i + 4])
        if ln < 4:
            break
        v = p[i + 4:i + ln]
        i += ln
        try:
            _cdp_tlv(t, v, kv, s)
        except (IndexError, struct.error):
            kv.append((f"TLV 0x{t:04x} (malformed)", v.hex()))
    return {"kv": kv, "s": s}


def _cdp_tlv(t, v, kv, s):
    if t == 0x01:
        s["name"] = _txt(v)
        kv.append(("Device ID", s["name"]))
    elif t == 0x02:
        a = _cdp_addrs(v)
        kv.append(("Addresses", ", ".join(a)))
        if a:
            s.setdefault("mgmt", a[0])
    elif t == 0x03:
        s["port_id"] = _txt(v)
        kv.append(("Port ID", s["port_id"]))
    elif t == 0x04:
        kv.append(("Capabilities", _bits(struct.unpack("!I", v[:4])[0], CDP_CAPS)))
    elif t == 0x05:
        lines = [l.strip() for l in v.decode("utf-8", "replace").splitlines() if l.strip()]
        kv.append(("Software", "\n".join(lines[:4])))
        s["descr"] = lines[0] if lines else ""
    elif t == 0x06:
        s["platform"] = _txt(v)
        kv.append(("Platform", s["platform"]))
    elif t == 0x07:
        kv.append(("IP prefixes", v.hex()))
    elif t == 0x08:
        kv.append(("Protocol hello", v.hex()[:32]))
    elif t == 0x09:
        kv.append(("VTP domain", _txt(v) or "(none)"))
    elif t == 0x0A:
        s["native_vlan"] = struct.unpack("!H", v[:2])[0]
        kv.append(("Native VLAN", str(s["native_vlan"])))
    elif t == 0x0B:
        s["duplex"] = "full" if v[0] else "half"
        kv.append(("Duplex", s["duplex"]))
    elif t == 0x0E:
        vids = []
        for j in range(0, len(v) - 2, 3):
            vids.append(struct.unpack("!H", v[j + 1:j + 3])[0])
        if vids:
            s["voice_vlan"] = vids[0]
        kv.append(("Voice VLAN", ", ".join(map(str, vids))))
    elif t == 0x0F:
        kv.append(("Voice VLAN query", v.hex()))
    elif t == 0x10:
        mw = struct.unpack("!H", v[:2])[0]
        kv.append(("Power", f"{mw / 1000:.1f} W"))
        s["poe"] = f"{mw / 1000:.1f} W"
    elif t == 0x11:
        kv.append(("MTU", str(struct.unpack("!I", v[:4])[0])))
    elif t == 0x12:
        kv.append(("Trust bitmap", f"0x{v[0]:02x}"))
    elif t == 0x13:
        kv.append(("Untrusted CoS", str(v[0])))
    elif t == 0x14:
        kv.append(("System name", _txt(v)))
        s.setdefault("name", _txt(v))
    elif t == 0x15:
        kv.append(("System OID", v.hex()))
    elif t == 0x16:
        kv.append(("Mgmt addresses", ", ".join(_cdp_addrs(v))))
    elif t == 0x17:
        kv.append(("Location", _txt(v[1:])))
    elif t == 0x19:
        kv.append(("Power requested", v.hex()))
    elif t == 0x1A:
        if len(v) >= 12:
            avail = struct.unpack("!I", v[4:8])[0]
            kv.append(("Power available", f"{avail / 1000:.1f} W"))
            s.setdefault("poe", f"{avail / 1000:.1f} W available")
        else:
            kv.append(("Power available", v.hex()))
    else:
        kv.append((f"TLV 0x{t:04x}", (_txt(v) if all(32 <= c < 127 for c in v) else v.hex())[:80]))


# ============================================================================ STP
def _bid(b):
    pri = struct.unpack("!H", b[:2])[0]
    return pri & 0xF000, pri & 0x0FFF, mac(b[2:8])


def parse_bpdu(b, pvst=False):
    if len(b) < 4:
        return None
    _proto, ver, typ = struct.unpack("!HBB", b[:4])
    if typ == 0x80:
        return {"kv": [("BPDU", "Topology change notification")], "s": {"key": ("TCN", 0)}}
    if len(b) < 35:
        return None
    flags = b[4]
    rp, rext, rmac = _bid(b[5:13])
    cost = struct.unpack("!I", b[13:17])[0]
    bp, bext, bmac = _bid(b[17:25])
    port = struct.unpack("!H", b[25:27])[0]
    age, maxage, hello, fwd = (x / 256 for x in struct.unpack("!HHHH", b[27:35]))
    proto = {0: "STP (802.1D)", 2: "RSTP (802.1w)", 3: "MSTP (802.1s)"}.get(ver, f"v{ver}")
    if pvst:
        proto = ("Rapid-PVST+" if ver >= 2 else "PVST+")
    kv = [("Protocol", proto),
          ("VLAN / instance", str(rext) if rext else "0 (CST/MST0)"),
          ("Root bridge", f"{rp + rext} ({rp}+{rext}) {rmac}"),
          ("Root path cost", str(cost)),
          ("Switch bridge ID", f"{bp + bext} {bmac}"),
          ("Switch port ID", f"0x{port:04x} (prio {(port >> 12) * 16}, port {port & 0xFFF})"),
          ("Timers", f"hello {hello:.0f}s, max age {maxage:.0f}s, fwd delay {fwd:.0f}s, "
                     f"msg age {age:.0f}s")]
    if ver >= 2:
        role = ["unknown", "alternate/backup", "root", "designated"][(flags >> 2) & 3]
        kv.append(("Port role", role))
        kv.append(("Flags", _bits(flags, ["TC", "proposal", "", "", "learning",
                                          "forwarding", "agreement", "TC-ack"])))
    elif flags & 1:
        kv.append(("Flags", "topology change"))
    s = {"key": ("PVST" if pvst else "IEEE", rext), "vlan": rext,
         "root": rmac, "root_is_switch": rmac == bmac, "cost": cost}
    if rmac == bmac:
        kv.append(("Note", "this switch is the root bridge"))
    return {"kv": kv, "s": s}


# ============================================================================ others
def parse_dtp(p):
    kv, s = [("DTP version", str(p[0]))], {}
    i = 1
    while i + 4 <= len(p):
        t, ln = struct.unpack("!HH", p[i:i + 4])
        if ln < 4:
            break
        v = p[i + 4:i + ln]
        i += ln
        if t == 1:
            kv.append(("VTP domain", _txt(v) or "(none)"))
        elif t == 2 and v:
            tos = "trunk" if v[0] & 0x80 else "access"
            tas = {1: "on (trunk)", 2: "off", 3: "dynamic desirable", 4: "dynamic auto"}.get(
                v[0] & 7, f"0x{v[0]:02x}")
            kv.append(("Admin mode", tas))
            kv.append(("Oper status", tos))
            s["mode"], s["oper"] = tas, tos
        elif t == 3 and v:
            kv.append(("Trunk encapsulation", f"0x{v[0]:02x}"))
        elif t == 4:
            kv.append(("Neighbor", mac(v[:6])))
    return {"kv": kv, "s": s}


def parse_vtp(p):
    if len(p) < 4:
        return None
    ver, code, dlen = p[0], p[1], p[3]
    dom = _txt(p[4:4 + min(dlen, 32)])
    kind = {1: "summary advert", 2: "subset advert", 3: "advert request", 4: "join"}.get(code, code)
    return {"kv": [("VTP version", str(ver)), ("Domain", dom or "(none)"), ("Message", str(kind))],
            "s": {"domain": dom}}


LACP_STATE = ["activity", "short timeout", "aggregatable", "in sync", "collecting",
              "distributing", "defaulted", "expired"]


def parse_lacp(p):
    if len(p) < 22 or p[0] != 1 or p[2] != 1:
        return None
    sp, smac, key, pp, port, st = struct.unpack("!H6sHHHB", p[4:19])
    return {"kv": [("Actor system", f"{mac(smac)} (prio {sp})"), ("Actor key", str(key)),
                   ("Actor port", f"{port} (prio {pp})"),
                   ("Actor state", _bits(st, LACP_STATE))],
            "s": {"key": key}}


def parse_eapol(p):
    if len(p) < 4:
        return None
    ver, typ = p[0], p[1]
    kind = {0: "EAP packet", 1: "EAPOL-Start", 2: "EAPOL-Logoff", 3: "EAPOL-Key"}.get(typ, typ)
    kv = [("EAPOL version", str(ver)), ("Frame", str(kind))]
    if typ == 0 and len(p) >= 9:
        code = {1: "Request", 2: "Response", 3: "Success", 4: "Failure"}.get(p[4], p[4])
        etype = {1: "Identity", 4: "MD5", 13: "TLS", 21: "TTLS", 25: "PEAP"}.get(p[8], p[8]) \
            if p[4] in (1, 2) else ""
        kv.append(("EAP", f"{code} {etype}".strip()))
    return {"kv": kv, "s": {}}


# ============================================================================ sniffer
class Sniffer(threading.Thread):
    def __init__(self, iface, duration=65):
        super().__init__(daemon=True)
        self.iface = iface
        self.duration = duration
        self.cancel = False
        self.version = 0
        self.error = None
        self.started = time.time()
        self.lldp = {}      # src mac -> parsed (+ "seen")
        self.cdp = {}
        self.stp = {}       # key -> parsed
        self.dtp = None
        self.vtp = None
        self.lacp = None
        self.eapol = None
        self.vlans = {}     # vid -> count
        self.frames = 0
        self.untagged = 0
        self.macs = set()

    def elapsed(self):
        return time.time() - self.started

    def _set(self, store, key, val):
        val["seen"] = time.strftime("%H:%M:%S")
        old = store.get(key)
        store[key] = val
        if old is None or old["kv"] != val["kv"]:
            self.version += 1

    def run(self):
        try:
            sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_ALL))
        except PermissionError:
            self.error = "capture needs root (runs as root under the service)"
            self.version += 1
            return
        except (AttributeError, OSError) as e:
            self.error = f"capture unavailable: {e}"
            self.version += 1
            return
        try:
            sock.bind((self.iface, 0))
            idx = socket.if_nametoindex(self.iface)
            mreq = struct.pack("iHH8s", idx, PACKET_MR_PROMISC, 0, b"\0" * 8)
            try:
                sock.setsockopt(SOL_PACKET, PACKET_ADD_MEMBERSHIP, mreq)
            except OSError:
                pass
            sock.setsockopt(SOL_PACKET, PACKET_AUXDATA, 1)
            sock.settimeout(0.5)
            end = self.started + self.duration
            while not self.cancel and time.time() < end:
                try:
                    data, anc, _fl, addr = sock.recvmsg(4096, socket.CMSG_SPACE(32))
                except socket.timeout:
                    continue
                except OSError as e:
                    self.error = str(e)
                    break
                if addr[2] == PACKET_OUTGOING:
                    continue
                vlan = None
                for lvl, typ, cd in anc:
                    if lvl == SOL_PACKET and typ == PACKET_AUXDATA and len(cd) >= 20:
                        st, _l, _s, _m, _n, tci, _tp = struct.unpack("IIIHHHH", cd[:20])
                        if st & TP_STATUS_VLAN_VALID:
                            vlan = tci & 0xFFF
                try:
                    self.handle(data, vlan)
                except (IndexError, struct.error):
                    pass
        finally:
            sock.close()
            self.version += 1

    def handle(self, d, vlan=None):
        if len(d) < 14:
            return
        dst, src = d[0:6], d[6:12]
        et = struct.unpack("!H", d[12:14])[0]
        off = 14
        tags = {vlan} if vlan is not None else set()
        while et in (0x8100, 0x88A8, 0x9100) and len(d) >= off + 4:
            tci = struct.unpack("!H", d[off:off + 2])[0]
            tags.add(tci & 0xFFF)
            et = struct.unpack("!H", d[off + 2:off + 4])[0]
            off += 4
        self.frames += 1
        if len(self.macs) < 5000:
            self.macs.add(src)
        if tags:
            for tag in tags:
                if tag not in self.vlans:
                    self.version += 1
                self.vlans[tag] = self.vlans.get(tag, 0) + 1
        else:
            self.untagged += 1
        p = d[off:]
        if et == 0x88CC:
            self._set(self.lldp, src, parse_lldp(p))
        elif et == 0x888E:
            r = parse_eapol(p)
            if r:
                r["s"]["src"] = mac(src)
                self.eapol = r
                self.version += 1
        elif et == 0x8809:
            r = parse_lacp(p)
            if r and self.lacp is None:
                self.lacp = r
                self.version += 1
        elif et <= 1500 or et == 0x8870:
            if dst == STP_MAC and p[:2] == b"\x42\x42":
                r = parse_bpdu(p[3:])
                if r:
                    self._set(self.stp, r["s"]["key"], r)
            elif p[:3] == SNAP and p[3:6] == CISCO_OUI:
                pid = struct.unpack("!H", p[6:8])[0]
                body = p[8:]
                if pid == 0x2000:
                    self._set(self.cdp, src, parse_cdp(body))
                elif pid == 0x2004:
                    r = parse_dtp(body)
                    if self.dtp is None or self.dtp["kv"] != r["kv"]:
                        self.dtp = r
                        self.version += 1
                elif pid == 0x2003:
                    r = parse_vtp(body)
                    if r and self.vtp is None:
                        self.vtp = r
                        self.version += 1
                elif pid == 0x010B and dst == PVST_MAC:
                    r = parse_bpdu(body, pvst=True)
                    if r:
                        self._set(self.stp, r["s"]["key"], r)
