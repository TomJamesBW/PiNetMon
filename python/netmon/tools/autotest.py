"""Repeatable, bounded, adapter-specific AutoTest without changing IP configuration."""
import copy
import ipaddress
import json
import re
import secrets
import socket
import struct
import time
from pathlib import Path

from .. import netutil as N, reports as R, theme as T
from . import diagnostics as D, portinfo as P
from .dhcptest import DhcpTest, describe_options
from .discovery import Sniffer

CHECKS = ("wifi_connect", "link", "address", "switch", "dhcp", "gateway", "dns", "tcp", "https", "stability", "counters", "wifi")
LABELS = dict(link="Link", address="IPv4 addressing", switch="Switch / VLAN", dhcp="DHCP offers",
              wifi_connect="Wi-Fi connection",
              gateway="Gateway reachability", dns="DNS lookup", tcp="TCP service", https="HTTPS / TLS",
              stability="Ping stability", counters="Interface health", wifi="Wi-Fi link")
BASE = dict(speed=0, subnet="", gateway="", dns_server="", vlan="", vlan_source="advertised", hostname="example.com",
            internal_hostname="", discovery_seconds=15, ping_count=5, tcp_port=443,
            wifi_ssid="", wifi_security="wpa-psk", wifi_hidden=False)
PROFILES = [
    dict(BASE, id="quick", name="Quick connection", checks=["link", "address", "gateway", "dns", "tcp", "https"]),
    dict(BASE, id="office", name="Office network", discovery_seconds=30,
         checks=["link", "address", "switch", "dhcp", "gateway", "dns", "tcp", "https", "stability", "counters"]),
    dict(BASE, id="wifi", name="Wi-Fi connection",
         checks=["wifi_connect", "link", "address", "wifi", "gateway", "dns", "tcp", "https", "stability", "counters"]),
]
COLOURS = dict(pass_=T.GOOD, fail=T.BAD, warning=T.WARN, unknown=T.WARN, skipped=T.DIM, cancelled=T.WARN)
# How the expected VLAN is judged: from LLDP/CDP advertisements, or from 802.1Q tags seen on
# the wire (switches such as UniFi tag VLANs but do not advertise a native VLAN).
VLAN_SOURCES = {"advertised": "Switch advertisement (LLDP / CDP)",
                "tagged": "Tagged traffic (e.g. UniFi)"}
HOST_RE = re.compile(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?")


def profiles(cfg):
    custom = cfg.get("autotest_profiles") or []
    if not isinstance(custom,list):
        custom=[]
    valid = []
    for p in custom:
        try:
            if isinstance(p,dict) and isinstance(p.get("id"),str):
                valid.append(validate_profile(p))
        except (ValueError, TypeError):
            continue
    return copy.deepcopy(PROFILES) + valid


def validate_profile(profile):
    allowed=set(BASE) | {"id","name","checks"}
    p = dict(BASE, **{k:copy.deepcopy(v) for k,v in profile.items() if k in allowed})
    if not isinstance(p.get("name"), str) or not p["name"].strip():
        raise ValueError("Enter a profile name")
    if not isinstance(p.get("checks"), list) or not p["checks"] or any(c not in CHECKS for c in p["checks"]):
        raise ValueError("Choose at least one supported test")
    p["checks"] = list(dict.fromkeys(p["checks"]))
    if "wifi_connect" in p["checks"]:
        p["checks"] = ["wifi_connect"]+[c for c in p["checks"] if c!="wifi_connect"]
        if not isinstance(p["wifi_ssid"],str) or not 1<=len(p["wifi_ssid"].encode("utf-8"))<=32:
            raise ValueError("Choose a Wi-Fi SSID in Profile (1–32 bytes)")
        if p["wifi_security"] not in ("open","wpa-psk","sae"):
            raise ValueError("Wi-Fi connection tests support Open, WPA2/WPA3 Personal or WPA3 Personal")
        if not isinstance(p["wifi_hidden"],bool):
            raise ValueError("Choose visible or hidden SSID")
    for field, low, high in (("speed", 0, 10000), ("discovery_seconds", 3, 65), ("ping_count", 2, 30), ("tcp_port",1,65535)):
        try:
            p[field] = int(p[field])
        except (TypeError, ValueError):
            raise ValueError("Invalid " + field) from None
        if not low <= p[field] <= high:
            raise ValueError(f"{field}: enter {low}–{high}")
    for field in ("hostname", "internal_hostname"):
        if not isinstance(p[field], str) or (p[field] and not HOST_RE.fullmatch(p[field])):
            raise ValueError("Enter a hostname for " + field)
    if any(c in p["checks"] for c in ("dns","tcp","https")) and not p["hostname"]:
        raise ValueError("A hostname is required for DNS / HTTPS")
    for field in ("gateway", "dns_server"):
        if p[field]:
            p[field] = str(ipaddress.IPv4Address(p[field]))
    if p["subnet"]:
        p["subnet"] = str(ipaddress.IPv4Network(p["subnet"], strict=False))
    if p["vlan_source"] not in VLAN_SOURCES:
        raise ValueError("Choose how the VLAN is checked")
    if p["vlan"]:
        p["vlan"] = int(p["vlan"])
        if not 1 <= p["vlan"] <= 4094:
            raise ValueError("VLAN must be 1–4094")
    return p


def validate_wifi_password(profile,password):
    if profile["wifi_security"]=="open":
        return
    if not isinstance(password,str) or not password:
        raise ValueError("Enter the Wi-Fi password for this session")
    if profile["wifi_security"]=="wpa-psk":
        if not (8<=len(password.encode("utf-8"))<=63 or re.fullmatch(r"[A-Fa-f0-9]{64}",password)):
            raise ValueError("Personal Wi-Fi requires 8–63 bytes or a 64-digit hex key")


# ---------------------------------------------------------------- profile files (USB import)
# AutoTest-ProfileCreator.html writes one profile per file to PiNetMon/profiles/ on a USB drive.
PROFILE_SCHEMA = "pinetmon.autotest_profile"
PROFILE_DIR = Path("PiNetMon") / "profiles"
MAX_PROFILE_BYTES = 64 * 1024
MAX_PROFILE_FILES = 200
PROFILE_ID_RE = re.compile(r"custom-[a-z0-9][a-z0-9-]{3,39}")
SECRET_KEYS = ("password", "wifi_password", "psk", "passphrase", "secret")


def parse_profile_file(data):
    """Validate a profile file's JSON (bytes or dict). Returns the profile, ready to store."""
    doc = json.loads(data) if isinstance(data, (bytes, str)) else data
    if not isinstance(doc, dict) or doc.get("schema") != PROFILE_SCHEMA or doc.get("schema_version") != 1:
        raise ValueError("Not a PiNetMon AutoTest profile")
    profile = doc.get("profile")
    if not isinstance(profile, dict):
        raise ValueError("Profile is missing")
    if any(str(key).lower() in SECRET_KEYS for key in profile):
        raise ValueError("Profile files must not contain Wi-Fi passwords")
    profile = validate_profile(profile)
    if not (isinstance(profile.get("id"), str) and PROFILE_ID_RE.fullmatch(profile["id"])):
        profile["id"] = "custom-" + secrets.token_hex(5)
    profile["name"] = profile["name"].strip()[:60]
    return profile


def usb_profiles(root):
    """[(filename, profile)] from PiNetMon/profiles/ on a mounted drive, plus [warnings]."""
    directory = R._inside(root, PROFILE_DIR)
    found, warnings = [], []
    if not directory.is_dir():
        return found, warnings
    for path in sorted(directory.glob("*.json"))[:MAX_PROFILE_FILES]:
        if path.name.startswith("."):
            continue                      # macOS ._ AppleDouble files
        try:
            if path.is_symlink() or path.stat().st_size > MAX_PROFILE_BYTES:
                raise ValueError("symlink or file exceeds 64 KB")
            found.append((path.name, parse_profile_file(path.read_bytes())))
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
            warnings.append(path.name + ": " + str(error))
    return found, warnings


def import_profile(cfg, profile):
    """Add or replace (same id) a profile in the on-device library and select it."""
    profile = validate_profile(profile)
    if not PROFILE_ID_RE.fullmatch(str(profile.get("id", ""))):
        raise ValueError("Imported profiles need a custom ID")
    custom = [p for p in (cfg.get("autotest_profiles") or []) if isinstance(p, dict) and p.get("id") != profile["id"]]
    replaced = len(custom) != len(cfg.get("autotest_profiles") or [])
    custom.append(profile)
    cfg.set("autotest_profiles", custom, save=False)
    cfg.set("autotest_profile", profile["id"])
    return replaced


def overall(statuses):
    """Fail or Warning if any check says so; otherwise Pass when anything passed. Unknown
    checks (ICMP silence, nothing advertised) no longer turn an otherwise passing run Unknown:
    the report shows "Pass (with Unknown)" instead (see status_label)."""
    statuses = set(statuses)
    return next((s for s in ("fail", "warning") if s in statuses), "pass" if "pass" in statuses else "unknown")


def status_label(report):
    """Overall result for display. Older reports saved as Unknown under the previous rule
    read the same way as new ones."""
    checks = [c.get("status") for c in report.get("checks", [])]
    status = report.get("status", "unknown")
    if status == "unknown" and overall(checks) == "pass":
        status = "pass"
    if status == "pass" and "unknown" in checks:
        return "Pass (with Unknown)"
    return status.capitalize()


def record(job, name, status, value, detail="", expected=None, evidence=""):
    check = dict(name=name, status=status, value=value, detail=detail)
    if expected is not None:
        check["expected"] = expected
    if evidence:
        check["evidence"] = str(evidence)[:32768]
    job.report["checks"].append(check)
    colour = T.GOOD if status == "pass" else COLOURS.get(status, T.WARN)
    row = dict(title=name, value=str(value), detail=detail, colour=colour)
    for key in ("expected","evidence"):
        if key in check:
            row[key] = check[key]
    job.results = job.results + [row]
    job.emit(name + ": " + str(value) + (". " + detail if detail else ""), colour)
    if evidence:
        job.emit(str(evidence)[:32768],T.DIM)


def cancelled(job):
    if job.cancel:
        raise D.Cancelled()


def wait_child(job, child, timeout):
    child.start()
    try:
        until = time.monotonic() + timeout
        while child.is_alive():
            cancelled(job)
            if time.monotonic() >= until:
                raise TimeoutError("Probe exceeded its time limit")
            child.join(.1)
    finally:
        if hasattr(child, "stop"):
            child.stop()
        else:
            child.cancel = True
        child.join(2)


def _skip_name(data, position):
    count = 0
    while position < len(data):
        size = data[position]
        position += 1
        if size == 0:
            return position
        if size & 0xc0 == 0xc0:
            if position >= len(data):
                raise ValueError("Truncated DNS pointer")
            return position + 1
        if size > 63 or position + size > len(data):
            raise ValueError("Malformed DNS name")
        position += size
        count += 1
        if count > 128:
            break
    raise ValueError("Truncated DNS name")


def parse_dns(data, transaction):
    if len(data) < 12:
        raise ValueError("Truncated DNS reply")
    xid, flags, questions, answers, _, _ = struct.unpack("!6H", data[:12])
    if xid != transaction or not flags & 0x8000:
        raise ValueError("Unexpected DNS reply")
    if flags & 0x0200:
        raise ValueError("DNS response truncated; use DNS Lookup for TCP fallback")
    rcode = flags & 15
    if rcode:
        raise ValueError("DNS response code " + str(rcode))
    position, ips = 12, []
    for _ in range(questions):
        position = _skip_name(data, position) + 4
    for _ in range(answers):
        position = _skip_name(data, position)
        typ, cls, _, length = struct.unpack("!HHIH", data[position:position+10])
        position += 10
        if position + length > len(data):
            raise ValueError("Truncated DNS answer")
        if typ == 1 and cls == 1 and length == 4:
            ips.append(socket.inet_ntoa(data[position:position+4]))
        position += length
    return ips


def bound_socket(iface, source, kind):
    sock = socket.socket(socket.AF_INET, kind)
    try:
        sock.settimeout(2)
        sock.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_BINDTODEVICE", 25), iface.encode() + b"\0")
        sock.bind((str(source), 0))
        return sock
    except BaseException:
        sock.close()
        raise


def dns_query(job, iface, source, server, hostname):
    cancelled(job)
    labels = hostname.rstrip(".").split(".")
    encoded = [label.encode("idna") for label in labels]
    if any(not label or len(label) > 63 for label in encoded):
        raise ValueError("Invalid DNS hostname")
    transaction = secrets.randbelow(65536)
    query = struct.pack("!6H", transaction, 0x0100, 1, 0, 0, 0)
    query += b"".join(bytes([len(label)]) + label for label in encoded) + b"\0\0\1\0\1"
    with bound_socket(iface, source, socket.SOCK_DGRAM) as sock:
        sock.connect((server, 53))
        start = time.monotonic()
        sock.send(query)
        reply = sock.recv(65535)
    ips = parse_dns(reply, transaction)
    if not ips:
        raise ValueError("No IPv4 A answer")
    return ips, (time.monotonic() - start) * 1000


def resolver(iface, profile):
    if profile["dns_server"]:
        return profile["dns_server"]
    # Prefer the selected link's configuration over the machine-wide resolver.
    servers = []
    if N.have("nmcli"):
        rc, output = N.sh(["nmcli", "-g", "IP4.DNS", "device", "show", iface], 3)
        if rc == 0:
            # nmcli -g joins multiple values on one line ("192.0.2.53 | 198.51.100.53"),
            # which is the normal case for a manual config with primary and secondary DNS.
            servers = [s for s in re.split(r"[\s|,]+", output) if s]
    if not servers:
        servers = N.dns_servers(iface)
    for server in servers:
        try:
            address = ipaddress.IPv4Address(server)
            if not address.is_loopback:
                return str(address)
        except ValueError:
            pass
    return None


def counters(iface):
    values = {}
    for name in ("rx_errors", "tx_errors", "rx_crc_errors", "rx_dropped", "tx_dropped"):
        raw = N.readf(f"/sys/class/net/{iface}/statistics/{name}")
        if raw.isdigit():
            values[name] = int(raw)
    raw = N.readf(f"/sys/class/net/{iface}/carrier_changes")
    if raw.isdigit():
        values["carrier_changes"] = int(raw)
    return values


def clock_synced():
    rc, output = N.sh(["timedatectl", "show", "--property=NTPSynchronized", "--value"], 3)
    return output.strip() == "yes" if rc == 0 and output.strip() in ("yes", "no") else None


def switch_check(job, iface, profile):
    sniffer = Sniffer(iface, profile["discovery_seconds"])
    wait_child(job, sniffer, profile["discovery_seconds"] + 3)
    entries = [v["s"] for v in list(sniffer.lldp.values()) + list(sniffer.cdp.values())]
    entries += [v["s"] for v in (P.lldpd_neighbors(iface) or [])]
    name = next((v.get("name") or v.get("chassis") for v in entries if v.get("name") or v.get("chassis")), None)
    port = next((v.get("port_id") for v in entries if v.get("port_id")), None)
    vlan = next((v.get("pvid") or v.get("native_vlan") for v in entries if v.get("pvid") or v.get("native_vlan")), None)
    evidence = json.dumps(dict(neighbours=entries, tagged_vlans=sorted(sniffer.vlans), error=sniffer.error), default=str)
    record(job, "Switch / port", "pass" if name or port else "unknown",
           f"{name or 'Not advertised'} / {port or 'Port unknown'}",
           "Observed LLDP/CDP information; absence is inconclusive.", evidence=evidence)
    expected = profile["vlan"]
    tagged = sorted(v for v in sniffer.vlans if v)
    untagged = getattr(sniffer, "untagged", 0) or 0
    if profile.get("vlan_source") == "tagged":
        # Advertisements are informational only; the expectation is judged from the wire.
        record(job, "Advertised VLAN", "pass" if vlan is not None else "skipped",
               vlan if vlan is not None else "Not advertised (not required)",
               "This profile checks the VLAN from tagged traffic, so a missing LLDP/CDP VLAN is expected.")
        status, value, detail = tagged_vlan_verdict(expected, tagged, untagged, sniffer.frames)
        record(job, "Expected VLAN (tagged traffic)", status, value, detail, expected=expected or None)
    else:
        status = "unknown" if vlan is None else "fail" if expected and str(vlan) != str(expected) else "pass"
        record(job, "Advertised VLAN", status, vlan if vlan is not None else "Not advertised",
               "Advertised native/PVID information, not an active VLAN or trunk qualification.", expected=expected or None)
    tagged_ok = profile.get("vlan_source") == "tagged" and (tagged or (untagged and str(expected or 1) == "1"))
    record(job, "Tagged VLANs observed", "pass" if tagged or tagged_ok else "unknown",
           ", ".join(map(str, tagged)) if tagged else "None (untagged traffic only)" if untagged else "Not observed",
           "Passive 802.1Q tags, including NIC-stripped tags recovered from Linux capture metadata. "
           "No tagged traffic during this window does not prove tagging is absent.",
           evidence=json.dumps(dict(tagged_vlans=tagged, captured_frames=sniffer.frames, capture_error=sniffer.error)))
    job.report["checks"][-1]["tagged_vlans"] = tagged


def tagged_vlan_verdict(expected, tagged, untagged, frames):
    """Judge an expected VLAN from observed 802.1Q tags. VLAN 1 is normally the untagged
    native VLAN, so untagged traffic satisfies it."""
    seen = ", ".join(map(str, tagged)) if tagged else "none"
    if not frames:
        return "unknown", "No traffic observed", "Nothing was received during the discovery window."
    if not expected:
        return "pass", f"Tagged: {seen}", "No expected VLAN set; observed tags are listed for reference."
    expected = int(expected)
    if expected in tagged:
        return "pass", f"VLAN {expected} tagged", f"802.1Q frames for VLAN {expected} observed (all tags: {seen})."
    if expected == 1 and untagged:
        return "pass", "VLAN 1 (untagged native)", f"Untagged traffic observed on the native VLAN; tagged: {seen}."
    return ("warning", f"VLAN {expected} not seen",
            f"Tagged VLANs observed: {seen}. An access port carries its VLAN untagged, and a quiet "
            "VLAN may send nothing during the window, so check the switch port profile.")


def dhcp_check(job, iface):
    test = DhcpTest(iface, dora=False, wait=5)
    wait_child(job, test, 9)
    offers = [r for r in test.replies if r[1]["type"] == "OFFER"]
    servers = sorted({socket.inet_ntoa(p["opts"][54]) if len(p["opts"].get(54,b"")) == 4 else src
                      for _, p, src in offers})
    evidence = "\n".join(line for line, _ in test.lines)
    for _, packet, _ in offers:
        evidence += "\n" + str(describe_options(packet["opts"]))
    record(job, "DHCP offers", "warning" if len(servers) > 1 else "pass" if servers else "unknown",
           ", ".join(servers) or "No OFFER observed",
           "DISCOVER only, random test MAC; existing lease unchanged. Multiple servers may be intentional.",
           evidence=evidence)


def ping_check(job, iface, target, count, name):
    rc, output = D.command(job, ["ping", "-4", "-n", "-I", iface, "-c", str(count),
                                "-W", "1", "-w", str(count + 2), target], count + 3)
    counts = re.search(r"(\d+) packets transmitted,\s*(\d+) (?:packets )?received", output)
    latency = re.search(r"(?:rtt|round-trip).*?=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)", output)
    if counts:
        sent, received = map(int, counts.groups())
        loss = 100 * (sent-received) / sent if sent else None
        metrics = dict(sent=sent, received=received, loss_percent=loss)
        if latency:
            metrics.update(zip(("minimum_ms", "average_ms", "maximum_ms", "deviation_ms"), map(float, latency.groups())))
        state = "pass" if loss == 0 else "warning" if received else "unknown"
        record(job, name, state, f"{received}/{sent} replies · {loss:.1f}% loss" if loss is not None else "No packets",
               "ICMP silence does not prove an outage.", evidence=output)
        job.report["checks"][-1]["metrics"] = metrics
    else:
        record(job, name, "unknown", "Ping unavailable or inconclusive", f"Command exit {rc}", evidence=output)


def run(job, iface, adapter, profile, metadata, wifi_password=None):
    """Populate job.report even on cancellation or an unexpected probe failure."""
    profile = validate_profile(profile)
    job.results = []
    job.report = R.new_report(metadata.get("site",""), metadata.get("outlet",""),
                              metadata.get("device_name",""), dict(adapter, name=iface),
                              profile["name"], metadata.get("notes",""), metadata.get("technician",""))
    job.report["profile_settings"] = copy.deepcopy(profile)
    start = time.monotonic()
    before = {}
    wifi_session = None
    wifi_ready = True
    job.phase = "Starting"
    completed = set()
    try:
        job.report["clock_synchronised"] = clock_synced()
        if "wifi_connect" in profile["checks"]:
            cancelled(job)
            job.phase = "Wi-Fi connection"
            if not N.link_info(iface).get("wireless"):
                record(job,"Wi-Fi connection","fail","Select a Wi-Fi adapter for this profile")
                wifi_ready=False
            else:
                from .autowifi import WifiSession
                try:
                    validate_wifi_password(profile,wifi_password)
                    wifi_session=WifiSession(job,iface,profile,wifi_password,record)
                    wifi_ready=wifi_session.connect()
                except ValueError:
                    record(job,"Wi-Fi connection","unknown","Wi-Fi credentials were not supplied or are invalid",
                           "Enter credentials again; passwords are never saved with profiles or reports.")
                    wifi_ready=False
            wifi_password=None
            completed.add("wifi_connect")
        before = counters(iface)
        info = N.link_info(iface) if wifi_ready else dict(wireless=True)
        job.report["adapter"].update(info)
        address,gateway,server=None,None,None
        if wifi_ready:
            try:
                address = ipaddress.IPv4Interface(N.ipv4_cidr(iface))
            except ValueError:
                pass
            gateway = N.default_gateway(iface)  # Never fall back to another adapter's gateway.
            server = resolver(iface, profile)
        if "wifi_connect" in profile["checks"]:
            job.report["adapter"].update(requested_ssid=profile["wifi_ssid"],wifi_target_ready=wifi_ready)
        job.report["adapter"].update(ipv4=str(address) if address else None, gateway=gateway,dns_server=server)
        resolved = {}
        for check in profile["checks"]:
            cancelled(job)
            if check == "wifi_connect":
                continue
            job.phase = LABELS[check]
            job.emit("── " + job.phase + " ──", T.HEAD)
            if wifi_session and wifi_ready:
                target_state=wifi_session.on_target()
                if target_state is not True:
                    record(job,"Wi-Fi connection","fail" if target_state is False else "unknown",
                           "Requested Wi-Fi connection was lost" if target_state is False else "Could not confirm requested Wi-Fi connection",
                           "Remaining probes are skipped to avoid testing another SSID.")
                    wifi_ready=False
            if "wifi_connect" in profile["checks"] and not wifi_ready:
                record(job,LABELS[check],"skipped","Requested Wi-Fi did not become ready")
                completed.add(check)
                continue
            if check not in ("link", "counters") and not info.get("carrier"):
                record(job, LABELS[check], "skipped", "No link on selected adapter")
                completed.add(check)
                continue
            try:
                if check == "link":
                    expected, speed = profile["speed"], info.get("speed")
                    state = "fail" if not info.get("exists") or not info.get("carrier") else (
                        "unknown" if expected and speed is None else
                        "fail" if expected and speed < expected else
                        "warning" if info.get("duplex") == "half" else "pass")
                    record(job, "Link", state, (f"{speed or 'Unknown'} Mb/s · {info.get('duplex') or 'duplex unknown'}"
                           if info.get("carrier") else "No link"), iface,
                           expected=f"At least {expected} Mb/s" if expected else "Active link")
                elif check == "address":
                    state = "fail" if address is None else "warning" if address.ip.is_link_local else "pass"
                    if address and profile["subnet"] and address.ip not in ipaddress.IPv4Network(profile["subnet"]):
                        state = "fail"
                    record(job, "IPv4 address", state, str(address) if address else "No IPv4 address",
                           "Current configuration; AutoTest does not renew or replace the lease.",
                           expected=profile["subnet"] or None)
                    record(job, "Default gateway", "fail" if profile["gateway"] and gateway != profile["gateway"] else
                           "pass" if gateway else "unknown", gateway or "Not configured", iface,
                           expected=profile["gateway"] or None)
                    record(job, "DNS resolver", "pass" if server else "unknown", server or "Not configured",
                           "Profile override" if profile["dns_server"] else "Selected link configuration, then system resolver fallback")
                elif check == "switch":
                    if info.get("wireless"):
                        record(job, LABELS[check], "skipped", "Ethernet discovery is not applicable to Wi-Fi")
                    else:
                        switch_check(job, iface, profile)
                elif check == "dhcp":
                    dhcp_check(job, iface)
                elif check in ("gateway", "stability"):
                    if not address or not gateway:
                        record(job, LABELS[check], "unknown", "IPv4 address and selected-link gateway required")
                    else:
                        ping_check(job, iface, gateway, 2 if check == "gateway" else profile["ping_count"], LABELS[check])
                elif check in ("dns", "tcp", "https"):
                    if not address or not server:
                        record(job, LABELS[check], "unknown", "IPv4 address and DNS resolver required")
                    else:
                        hosts = [profile["hostname"]]
                        if check == "dns" and profile["internal_hostname"]:
                            hosts.append(profile["internal_hostname"])
                        for host in hosts:
                            cancelled(job)
                            if host not in resolved:
                                ips, ms = dns_query(job, iface, address.ip, server, host)
                                resolved[host] = ips
                                record(job, "DNS · " + host, "pass", ", ".join(ips),
                                       f"{ms:.1f} ms · resolver {server} · bound to {iface}")
                            if check == "tcp":
                                try:
                                    with bound_socket(iface,address.ip,socket.SOCK_STREAM) as sock:
                                        sock.connect((resolved[host][0],profile["tcp_port"]))
                                    record(job,"TCP service","pass",f"{host}:{profile['tcp_port']} connected",
                                           f"{resolved[host][0]} · bound to {iface}")
                                except OSError as error:
                                    record(job,"TCP service","fail",f"{host}:{profile['tcp_port']} unavailable",str(error))
                            elif check == "https":
                                rc, output = D.command(job, ["curl", "-4", "--interface", iface, "--noproxy", "*",
                                    "--proto", "=https", "--connect-timeout", "3", "--max-time", "6", "--silent",
                                    "--show-error", "--output", "/dev/null", "--write-out", "%{http_code}",
                                    "--resolve", f"{host}:443:{resolved[host][0]}", "--", f"https://{host}/"], 7)
                                code = output.strip()
                                good = rc == 0 and bool(re.fullmatch(r"[1-5]\d{2}", code))
                                state = "pass" if good else "unknown" if rc in (51,60) and job.report["clock_synchronised"] is not True else "fail"
                                record(job, "HTTPS / TLS", state,
                                       "HTTP " + code if good else "Request failed",
                                       "Certificate verified; HTTP errors still establish HTTPS connectivity." if good else
                                       "See evidence. Check time synchronisation before diagnosing certificate failures.",
                                       evidence=output)
                elif check == "wifi":
                    if not info.get("wireless"):
                        record(job, LABELS[check], "skipped", "Selected adapter is not Wi-Fi")
                    else:
                        rc, output = D.command(job, ["iw", "dev", iface, "link"], 4)
                        record(job, LABELS[check], "pass" if rc == 0 and "Connected to" in output else "unknown",
                               "Associated" if "Connected to" in output else "Not associated / unavailable", evidence=output)
                elif check == "counters":
                    after = counters(iface)
                    delta = {k: after[k]-before[k] for k in before.keys() & after.keys() if after[k] >= before[k]}
                    record(job, "Interface health", "warning" if any(delta.values()) else "pass" if delta else "unknown",
                           "Counters increased" if any(delta.values()) else "No increase" if delta else "Counters unavailable",
                           "Selected NIC only; driver counters do not certify cabling.", evidence=json.dumps(dict(before=before, after=after, delta=delta)))
            except D.Cancelled:
                raise
            except Exception as error:
                record(job, LABELS[check], "unknown", "Could not establish result", str(error))
            completed.add(check)
    except D.Cancelled:
        job.report["status"] = "cancelled"
        for check in profile["checks"]:
            if check not in completed:
                record(job, LABELS[check], "skipped", "Stopped by technician")
    except Exception as error:
        record(job, "AutoTest", "unknown", "Test interrupted", str(error))
    finally:
        wifi_password=None
        if wifi_session:
            job.phase="Restoring previous Wi-Fi connection"
            wifi_session.cleanup()
        job.report["finished_at"] = R.utc_now()
        job.report["duration_seconds"] = round(time.monotonic()-start, 3)
        if job.report["status"] != "cancelled":
            job.report["status"] = overall([c["status"] for c in job.report["checks"]])
        job.phase = "Cancelled" if job.cancel else "Complete"
