from .resultviews import ResultViews
import ipaddress
import json
import re
import socket
import ssl
import time
import urllib.parse
import urllib.request

from .. import netutil
from .. import theme as T
from ..theme import P
from ..widgets import LogView
from .ping import ToolScreen

TYPES = ["A", "AAAA", "MX", "TXT", "NS", "CNAME", "SOA", "SRV", "PTR", "ANY"]
RR_NAMES = {1: "A", 2: "NS", 5: "CNAME", 6: "SOA", 12: "PTR", 13: "HINFO", 15: "MX", 16: "TXT",
            28: "AAAA", 33: "SRV", 43: "DS", 46: "RRSIG", 47: "NSEC", 48: "DNSKEY", 64: "SVCB",
            65: "HTTPS", 257: "CAA"}
RCODES = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED"}
# DNS-over-HTTPS by IP, so it works even when DNS itself is broken or intercepted on port 53.
DOH_ENDPOINTS = [("https://1.1.1.1/dns-query", "1.1.1.1 DoH"),
                 ("https://8.8.8.8/resolve", "8.8.8.8 DoH")]
# Documentation-only address (RFC 5737): no real DNS server can answer here, so any reply
# means something on the path is intercepting port-53 traffic.
CANARY = "198.51.100.53"


def parse_dig(out):
    res = {"status": None, "flags": "", "sections": {}, "qtime": None, "server": None,
           "error": None, "answer_count": None, "raw": out}
    sect = None
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        m = re.search(r"status: (\w+)", s)
        if m:
            res["status"] = m.group(1)
            continue
        if s.startswith(";; flags:"):
            res["flags"] = s[3:].split(";")[0].replace("flags:", "").strip()
            m = re.search(r"ANSWER: (\d+)", s)
            if m:
                res["answer_count"] = int(m.group(1))
            continue
        m = re.match(r";; (\w+) SECTION:", s)
        if m:
            sect = m.group(1).title()
            if sect in ("Question", "Opt"):
                sect = None
            continue
        m = re.match(r";; Query time: (\d+) msec", s)
        if m:
            res["qtime"] = int(m.group(1))
            continue
        m = re.match(r";; SERVER: (\S+)", s)
        if m:
            res["server"] = m.group(1).split("#")[0]
            continue
        if "timed out" in s or "no servers could be reached" in s or "couldn't get address" in s:
            res["error"] = s.lstrip("; ")
            continue
        if s.startswith(";"):
            continue
        if sect:
            p = s.split(None, 4)
            if len(p) == 5:
                name, ttl, _cls, typ, data = p
                res["sections"].setdefault(sect, []).append((name, ttl, typ, data))
            else:
                res["sections"].setdefault(sect, []).append(("", "", "", s))
    return res


def parse_doh(js, label):
    """Google/Cloudflare JSON DNS response -> same shape as parse_dig()."""
    res = {"status": RCODES.get(js.get("Status"), f"rcode {js.get('Status')}"),
           "flags": " ".join(f for f, k in (("tc", "TC"), ("rd", "RD"), ("ra", "RA"), ("ad", "AD"))
                             if js.get(k)),
           "sections": {}, "qtime": None, "server": label, "error": None, "raw": json.dumps(js)}
    for key, sect in (("Answer", "Answer"), ("Authority", "Authority")):
        for rr in js.get(key) or []:
            res["sections"].setdefault(sect, []).append(
                (rr.get("name", ""), str(rr.get("TTL", "")),
                 RR_NAMES.get(rr.get("type"), str(rr.get("type"))), str(rr.get("data", ""))))
    res["answer_count"] = len(res["sections"].get("Answer", []))
    return res


def doh_query(name, typ, timeout=6):
    qname = ipaddress.ip_address(name).reverse_pointer if (typ == "PTR" or netutil.is_ip(name)) else name
    qtype = "PTR" if netutil.is_ip(name) else typ
    last = None
    for url, label in DOH_ENDPOINTS:
        q = urllib.parse.urlencode({"name": qname, "type": qtype})
        req = urllib.request.Request(f"{url}?{q}", headers={"accept": "application/dns-json",
                                                            "User-Agent": "netmon"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
                res = parse_doh(json.loads(r.read().decode()), label)
            res["qtime"] = int((time.time() - t0) * 1000)
            return res
        except Exception as e:
            last = f"{type(e).__name__}: {getattr(e, 'reason', e)}"
    return {"status": None, "error": f"DNS-over-HTTPS unreachable ({last})", "sections": {},
            "server": "DoH", "qtime": None, "flags": "", "answer_count": None, "raw": ""}


def answer_set(r):
    return sorted(d.rstrip(".").lower() for _n, _t, rt, d in r["sections"].get("Answer", []))


class DnsScreen(ResultViews, ToolScreen):
    result_kind = "dns"
    title = "DNS Lookup"
    cfg_key = "dns_name"

    def build(self):
        self.job = None
        self.idx = 0
        self._was_running = None
        self.type_i = 0
        self.raw = False
        self.dns_results = []
        self.servers = (["system"] + list(self.cfg.get("dns_extra_servers")) +
                        ["gateway", "doh", "compare"])
        self.srv_i = 0
        y = self.make_target_row(self.hdr + self.m, "▶ Query")
        chips, y = self.make_chips(y, [("Type A", self.cycle_type),
                                       ("Server: System", self.cycle_server),
                                       ("Raw off", self.toggle_raw)])
        self.btn_type, self.btn_srv, self.btn_raw = chips
        self.log = self.add(LogView((self.m, y, self.W - 2 * self.m, self.H - y - self.m),
                                    cont_indent=4))
        sysdns = ", ".join(netutil.dns_servers(self.iface)) or "none"
        self.log.append(f"System DNS: {sysdns}", T.DIM)
        self.log.append("Empty answers are cross-checked against public DNS over HTTPS.", T.DIM)

    def cycle_type(self):
        self.type_i = (self.type_i + 1) % len(TYPES)
        self.btn_type.label = "Type " + TYPES[self.type_i]

    def cycle_server(self):
        self.srv_i = (self.srv_i + 1) % len(self.servers)
        v = self.servers[self.srv_i]
        self.btn_srv.label = "Server: " + {"system": "System", "gateway": "Gateway",
                                           "doh": "DoH (HTTPS)", "compare": "Compare all"}.get(v, v)

    def toggle_raw(self):
        self.raw = not self.raw
        self.btn_raw.label = "Raw on" if self.raw else "Raw off"

    def toggle(self):
        if self.running():
            self.job.stop()          # cancels a long "Compare all"
        else:
            self.start()

    def start(self):
        self.dns_results = []
        name = self.target.strip().rstrip(".") or self.target
        typ = TYPES[self.type_i]
        srv = self.servers[self.srv_i]
        self.begin(netutil.ThreadJob(self._run, name, typ, srv), f"{name}  {typ}  @{srv}")

    def _server_ip(self, srv):
        if srv == "system":
            return None
        if srv == "gateway":
            return netutil.gateway_for(self.iface)
        return srv

    def _dig(self, name, typ, server):
        cmd = ["dig", "+time=3", "+tries=1", "+nocmd"]
        if server:
            cmd.append("@" + server)
        if typ == "PTR" or netutil.is_ip(name):
            cmd += ["-x", name]
        else:
            cmd += [name, typ]
        t0 = time.time()
        rc, out = netutil.sh(cmd, 12)
        res = parse_dig(out)
        res["elapsed"] = (time.time() - t0) * 1000
        res["rc"] = rc
        return res

    def _query(self, name, typ, srv):
        result = doh_query(name, typ) if srv == "doh" else self._dig(name, typ, self._server_ip(srv))
        self.dns_results.append((srv, result))
        return result

    def intercepted(self):
        """True if a DNS query to an address with no DNS server still gets an answer."""
        rc, out = netutil.sh(["dig", "+time=2", "+tries=1", f"@{CANARY}", "example.com", "A"], 6)
        return parse_dig(out)["status"] is not None

    def _fallback(self, job, name, typ):
        job.emit("dig not installed - using system resolver (A/AAAA only)", T.WARN)
        t0 = time.time()
        fam = socket.AF_INET6 if typ == "AAAA" else socket.AF_INET
        try:
            infos = socket.getaddrinfo(name, None, fam, socket.SOCK_STREAM)
            for ip in sorted({i[4][0] for i in infos}):
                job.emit(f"  {name}  {typ}  {ip}", T.GOOD)
        except socket.gaierror as e:
            job.emit(f"  {e}", T.BAD)
        job.emit(f"  {(time.time() - t0) * 1000:.0f} ms", T.DIM)

    # ------------------------------------------------------------------ output
    def _emit_raw(self, job, r):
        job.emit("── raw ──", T.HEAD)
        for line in (r.get("raw") or "").splitlines():
            if line.strip():
                job.emit(line, T.DIM)

    def _emit_result(self, job, r):
        ok = r["status"] == "NOERROR"
        job.emit(f"Status: {r['status']}   flags: {r['flags']}", T.GOOD if ok else T.WARN)
        job.emit(f"Server: {r['server']}   time: {r['qtime']} ms", T.DIM)
        if ok and not r["sections"].get("Answer"):
            job.emit("(no records of this type)", T.WARN)
        for sect in ("Answer", "Authority", "Additional"):
            recs = r["sections"].get(sect)
            if not recs:
                continue
            job.emit(f"── {sect} ──", T.HEAD)
            for n, ttl, rt, data in recs:
                job.emit(f"{rt:<5} {data}", T.FG)
                job.emit(f"      {n}  ttl {ttl}", T.DIM)

    def _diagnose(self, job, name, typ, r):
        """The network's DNS returned nothing useful: compare with public DNS and explain."""
        job.emit("", None)
        job.emit("── Cross-check: public DNS over HTTPS ──", T.HEAD)
        pub = doh_query(name, typ)
        self.dns_results.append(("doh", pub))
        if pub["error"] or pub["status"] is None:
            job.emit(pub["error"] or "no response", T.WARN)
            job.emit("(DoH may be blocked by a web filter.)", T.DIM)
            return
        recs = pub["sections"].get("Answer", [])
        if not recs:
            job.emit(f"Public DNS agrees: {pub['status']}, no {typ} records ({pub['server']}).",
                     T.GOOD)
            return
        job.emit(f"⚠ Public DNS has {len(recs)} record(s) your DNS did not return:", T.WARN)
        for _n, _ttl, rt, data in recs[:8]:
            job.emit(f"{rt:<5} {data}", T.FG)
        soa = [d for _n, _t, rt, d in r["sections"].get("Authority", []) if rt == "SOA"]
        if self.intercepted():
            job.emit(f"⚠ DNS INTERCEPTION: a query to {CANARY} (where no DNS server exists) was "
                     "answered. Something on this network (firewall / DNS filter) answers all "
                     "port-53 traffic itself, so 'Server: 1.1.1.1' etc. still reach your local "
                     "DNS. Use the DoH server option to see real public answers.", T.BAD)
        else:
            job.emit("No port-53 interception detected, so the DNS server you queried has its own "
                     "copy of this zone without these records: typically an internal "
                     "Active Directory zone with the same name as the public domain "
                     "(split-horizon). Add the record internally if internal clients need it.",
                     T.WARN)
        if soa:
            job.emit(f"Zone answered by: {soa[0].split()[0]}", T.DIM)

    def _run(self, job, name, typ, srv):
        if not netutil.have("dig") and srv != "doh":
            return self._fallback(job, name, typ)
        if srv == "compare":
            return self._compare(job, name, typ)
        r = self._query(name, typ, srv)
        if r["error"] or r["status"] is None:
            job.emit(r["error"] or "No response", T.BAD)
            if self.raw:
                self._emit_raw(job, r)
            return
        self._emit_result(job, r)
        parsed = len(r["sections"].get("Answer", []))
        if r.get("answer_count") and parsed < r["answer_count"]:
            job.emit(f"⚠ Header says {r['answer_count']} answer(s) but {parsed} were read; "
                     "raw output below.", T.BAD)
            self._emit_raw(job, r)
        elif self.raw:
            self._emit_raw(job, r)
        if srv != "doh" and (r["status"] in ("NXDOMAIN", "SERVFAIL", "REFUSED") or
                             (r["status"] == "NOERROR" and not parsed)):
            self._diagnose(job, name, typ, r)

    def _compare(self, job, name, typ):
        targets = ["system"] + list(self.cfg.get("dns_extra_servers")) + ["gateway", "doh"]
        results = {}
        for t in targets:
            if job.cancel:
                return
            ip = self._server_ip(t)
            if t == "gateway" and not ip:
                continue
            r = self._query(name, typ, t)
            if t == "doh":
                label = r["server"] or "DoH"
            else:
                label = r["server"] if t == "system" and r["server"] else (ip or t)
                if t == "system":
                    label = f"system ({label})"
            if r["error"] or r["status"] is None:
                job.emit(f"✗ {label}: {r['error'] or 'no response'}", T.BAD)
                continue
            results[t] = r
            ok = r["status"] == "NOERROR" and r["sections"].get("Answer")
            qt = r["qtime"] if r["qtime"] is not None else int(r.get("elapsed", 0))
            empty = "" if r["sections"].get("Answer") or r["status"] != "NOERROR" else " (empty)"
            job.emit(f"{'✓' if ok else '✗'} {label}: {r['status']}{empty}  {qt} ms",
                     T.GOOD if ok else T.WARN)
            for _n, _ttl, rt, data in r["sections"].get("Answer", [])[:6]:
                job.emit(f"    {rt:<5} {data}")
        pub = results.get("doh")
        if pub is None or job.cancel:
            return
        differ = [t for t, r in results.items() if t != "doh" and answer_set(r) != answer_set(pub)]
        if not differ:
            job.emit("All servers agree with public DNS.", T.GOOD)
            return
        job.emit("", None)
        job.emit(f"⚠ {len(differ)} server(s) disagree with public DNS (DoH).", T.WARN)
        if self.intercepted():
            job.emit(f"⚠ DNS INTERCEPTION detected (a query to {CANARY} was answered): "
                     "port-53 queries to 1.1.1.1/8.8.8.8 are being answered by your network, "
                     "not by those servers.", T.BAD)
        else:
            job.emit("No interception detected: the disagreeing servers hold their own copy of "
                     "the zone (split-horizon / internal DNS) or cached old data.", T.WARN)
