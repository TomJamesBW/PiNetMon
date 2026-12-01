"""Public (external) IP and ISP lookup.

Uses Cloudflare's speed-test metadata endpoint, which reports the address a request arrived
from plus the network (AS number and organisation) that owns it. The endpoint is not formally
documented, so every caller treats the lookup as best-effort and carries on without it.
"""
import json

META_HOST = "speed.cloudflare.com"
META_PATH = "/meta"
TRACE_PATH = "/cdn-cgi/trace"


def parse_meta(data):
    """Normalise a /meta response (dict or JSON text) into
    {ip, asn, isp, city, country, colo}; missing values are ''/None."""
    if isinstance(data, (bytes, str)):
        try:
            data = json.loads(data)
        except ValueError:
            return None
    if not isinstance(data, dict) or not data.get("clientIp"):
        return None
    colo = data.get("colo")
    if isinstance(colo, dict):
        colo = colo.get("iata", "")
    asn = data.get("asn")
    try:
        asn = int(asn) if asn not in (None, "") else None
    except (TypeError, ValueError):
        asn = None
    return {"ip": str(data.get("clientIp", "")), "asn": asn,
            "isp": str(data.get("asOrganization") or ""), "city": str(data.get("city") or ""),
            "country": str(data.get("country") or ""), "colo": str(colo or "")}


def isp_text(info):
    """'BT (AS2856)' / 'AS2856' / '' for display."""
    if not info:
        return ""
    isp, asn = info.get("isp") or "", info.get("asn")
    if isp and asn:
        return f"{isp} (AS{asn})"
    return isp or (f"AS{asn}" if asn else "")


def place_text(info):
    if not info:
        return ""
    return ", ".join(x for x in (info.get("city"), info.get("country")) if x)


def lookup(conn_factory, headers):
    """Fetch /meta over a connection from conn_factory(host). Falls back to the trace endpoint
    for the address alone. Returns (info|None, raw_text)."""
    raw = ""
    try:
        c = conn_factory(META_HOST)
        c.request("GET", META_PATH, headers=headers)
        r = c.getresponse()
        raw = r.read().decode("utf-8", "replace")
        c.close()
        info = parse_meta(raw) if r.status == 200 else None
        if info:
            return info, raw
    except OSError as e:
        raw = f"meta lookup failed: {e}"
    try:
        c = conn_factory(META_HOST)
        c.request("GET", TRACE_PATH, headers=headers)
        text = c.getresponse().read().decode("utf-8", "replace")
        c.close()
        kv = dict(l.split("=", 1) for l in text.splitlines() if "=" in l)
        if kv.get("ip"):
            return {"ip": kv["ip"], "asn": None, "isp": "", "city": "",
                    "country": kv.get("loc", ""), "colo": kv.get("colo", "")}, raw + "\n" + text
    except OSError as e:
        raw += f"\ntrace lookup failed: {e}"
    return None, raw
