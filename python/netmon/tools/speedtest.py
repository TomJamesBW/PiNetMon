"""Speed test engines: Cloudflare (built in, no extra deps), Ookla CLI, iperf3."""
import http.client
import json
import os
import re
import socket
import ssl
import statistics
import subprocess
import threading
import time

from .. import __version__, netutil
from .. import theme as T
from . import publicip as PIP

SO_BINDTODEVICE = getattr(socket, "SO_BINDTODEVICE", 25)
CF_HOST = "speed.cloudflare.com"
UA = {"User-Agent": f"netmon/{__version__}", "Referer": "https://speed.cloudflare.com/"}


class SpeedTask(threading.Thread):
    name_ = "speed"

    def __init__(self, iface=None):
        super().__init__(daemon=True)
        self.iface = iface
        self.cancel = False
        self.version = 0
        self.phase = "init"     # ping | down | up | done | error
        self.ping = self.jitter = self.down = self.up = None
        self.live = None
        self.progress = 0.0
        self.lines = []
        self.raw_lines = []
        self.error = None
        self.done = False
        self.server = ""
        self.public_ip = ""
        self.isp = ""            # 'Provider (ASnnnn)' when known
        self.place = ""

    def emit(self, t, c=None):
        self.lines.append((t, c))
        self.bump()

    def bump(self):
        self.version += 1

    def stop(self):
        self.cancel = True

    def run(self):
        try:
            self.execute()
        except Exception as e:
            self.error = str(e)
            self.emit(f"Error: {e}", T.BAD)
        finally:
            self.done = True
            self.live = None
            self.phase = "error" if self.error else ("cancelled" if self.cancel else "done")
            self.bump()

    def execute(self):
        raise NotImplementedError


# --------------------------------------------------------------------- Cloudflare
def _bound_conn(host, iface, timeout=10):
    ctx = ssl.create_default_context()

    class Conn(http.client.HTTPSConnection):
        def connect(self):
            infos = socket.getaddrinfo(self.host, self.port, 0, socket.SOCK_STREAM)
            infos.sort(key=lambda i: i[0] != socket.AF_INET)
            err = None
            for af, st, pr, _, sa in infos:
                s = socket.socket(af, st, pr)
                try:
                    if iface:
                        try:
                            s.setsockopt(socket.SOL_SOCKET, SO_BINDTODEVICE, iface.encode() + b"\0")
                        except OSError:
                            pass
                    s.settimeout(self.timeout)
                    s.connect(sa)
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    self.sock = ctx.wrap_socket(s, server_hostname=self.host)
                    return
                except OSError as e:
                    err = e
                    s.close()
            raise err or OSError("connect failed")

    return Conn(host, 443, timeout=timeout)


class CloudflareTask(SpeedTask):
    name_ = "Cloudflare"

    def __init__(self, iface=None, duration=10, streams=4):
        super().__init__(iface)
        self.duration = duration
        self.streams = streams

    def execute(self):
        self.phase = "ping"
        self.bump()
        c = _bound_conn(CF_HOST, self.iface)
        c.request("GET", "/cdn-cgi/trace", headers=UA)
        info = dict(l.split("=", 1) for l in c.getresponse().read().decode().splitlines() if "=" in l)
        self.raw_lines.append(json.dumps({"trace": info}))
        self.server = f"Cloudflare {info.get('colo', '?')}"
        self.emit(f"Server: {self.server}  ({info.get('loc', '?')})", T.HEAD)
        self.public_ip = info.get("ip", "")
        meta, meta_raw = PIP.lookup(lambda h: _bound_conn(h, self.iface), UA)
        self.raw_lines.append(json.dumps({"meta": meta_raw}))
        if meta:
            self.public_ip = meta["ip"] or self.public_ip
            self.isp = PIP.isp_text(meta)
            self.place = PIP.place_text(meta)
        self.emit(f"Public IP: {self.public_ip or '?'}", T.DIM)
        if self.isp:
            self.emit(f"ISP: {self.isp}" + (f"  ·  {self.place}" if self.place else ""), T.DIM)
        rtts = []
        n = 12
        for i in range(n):
            if self.cancel:
                return
            t0 = time.perf_counter()
            c.request("GET", "/__down?bytes=0", headers=UA)
            r = c.getresponse()
            r.read()
            dt = (time.perf_counter() - t0) * 1000
            m = re.search(r"dur=([\d.]+)", r.getheader("Server-Timing", "") or "")
            if m:
                dt -= float(m.group(1))
            self.raw_lines.append(json.dumps({"latency_ms": max(0.1, dt)}))
            rtts.append(max(0.1, dt))
            self.live = rtts[-1]
            self.progress = (i + 1) / n
            self.bump()
        c.close()
        rtts = rtts[1:]
        self.ping = statistics.median(rtts)
        self.jitter = statistics.mean(abs(a - b) for a, b in zip(rtts, rtts[1:]))
        self.emit(f"Ping {self.ping:.1f} ms  jitter {self.jitter:.1f} ms")
        for phase in ("down", "up"):
            if self.cancel:
                return
            self.phase = phase
            self.progress = 0
            val = self._transfer(phase == "up")
            if self.cancel:
                return
            setattr(self, phase, val)
            self.emit(f"{'Download' if phase == 'down' else 'Upload'} {val:.1f} Mbps", T.GOOD)

    def _transfer(self, upload):
        total = [0] * self.streams
        start = time.monotonic()
        stop_at = start + self.duration
        payload = os.urandom(65536)
        size = 10_000_000 if upload else 25_000_000
        errors = []

        def worker(i):
            while not self.cancel and time.monotonic() < stop_at:
                try:
                    c = _bound_conn(CF_HOST, self.iface)
                    while not self.cancel and time.monotonic() < stop_at:
                        if upload:
                            c.putrequest("POST", "/__up")
                            c.putheader("Content-Type", "application/octet-stream")
                            c.putheader("Content-Length", str(size))
                            for k, v in UA.items():
                                c.putheader(k, v)
                            c.endheaders()
                            sent = 0
                            while sent < size and not self.cancel and time.monotonic() < stop_at:
                                k = min(65536, size - sent)
                                c.send(payload[:k])
                                sent += k
                                total[i] += k
                            if sent < size:
                                c.close()
                                return
                            c.getresponse().read()
                        else:
                            c.request("GET", f"/__down?bytes={size}", headers=UA)
                            r = c.getresponse()
                            while True:
                                if self.cancel or time.monotonic() >= stop_at:
                                    c.close()
                                    return
                                chunk = r.read(65536)
                                if not chunk:
                                    break
                                total[i] += len(chunk)
                except Exception as e:
                    errors.append(e)
                    if len(errors) > 8:
                        return
                    time.sleep(0.3)

        threads = [threading.Thread(target=worker, args=(i,), daemon=True)
                   for i in range(self.streams)]
        for t in threads:
            t.start()
        warm = 1.5
        base = None
        last_b, last_t = 0, start
        ema = None
        while any(t.is_alive() for t in threads):
            time.sleep(0.25)
            now = time.monotonic()
            b = sum(total)
            inst = (b - last_b) * 8 / max(1e-3, now - last_t) / 1e6
            last_b, last_t = b, now
            ema = inst if ema is None else ema * 0.6 + inst * 0.4
            self.raw_lines.append(json.dumps({"phase": "upload" if upload else "download", "elapsed_s": now-start, "bytes": b, "mbps": ema}))
            self.live = ema
            self.progress = min(1.0, (now - start) / self.duration)
            if base is None and now - start >= warm:
                base = (b, now)
            self.bump()
        end, b = time.monotonic(), sum(total)
        if b == 0 and errors:
            raise errors[-1]
        if base and end - base[1] > 0.5:
            return (b - base[0]) * 8 / (end - base[1]) / 1e6
        return b * 8 / max(1e-3, end - start) / 1e6


# --------------------------------------------------------------------- Ookla
_ookla = None


def ookla_available():
    global _ookla
    if _ookla is None:
        _ookla = False
        if netutil.have("speedtest"):
            rc, out = netutil.sh(["speedtest", "--version"], 5)
            _ookla = "Ookla" in out
    return _ookla


class OoklaTask(SpeedTask):
    name_ = "Ookla"

    def execute(self):
        cmd = ["speedtest", "--accept-license", "--accept-gdpr", "-f", "jsonl", "-p", "yes"]
        if self.iface:
            cmd += ["-I", self.iface]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             bufsize=1, errors="replace")
        self.phase = "ping"
        mb = lambda bw: bw * 8 / 1e6
        for line in p.stdout:
            self.raw_lines.append(line.rstrip())
            if self.cancel:
                p.terminate()
                break
            try:
                j = json.loads(line)
            except ValueError:
                if line.strip():
                    self.emit(line.strip(), T.DIM)
                continue
            t = j.get("type")
            if t == "testStart":
                s = j.get("server", {})
                self.server = f"{s.get('name', '?')} ({s.get('location', '')})"
                self.emit(f"Server: {self.server}", T.HEAD)
                self.isp = j.get("isp") or ""
                self.public_ip = (j.get("interface") or {}).get("externalIp") or ""
                if self.public_ip:
                    self.emit(f"Public IP: {self.public_ip}", T.DIM)
                self.emit(f"ISP: {self.isp or '?'}", T.DIM)
            elif t == "ping":
                self.phase = "ping"
                self.live = j["ping"].get("latency")
                self.progress = j["ping"].get("progress", 0)
            elif t in ("download", "upload"):
                self.phase = "down" if t == "download" else "up"
                self.live = mb(j[t].get("bandwidth", 0))
                self.progress = j[t].get("progress", 0)
            elif t == "result":
                self.ping = j["ping"].get("latency")
                self.jitter = j["ping"].get("jitter")
                self.down = mb(j["download"]["bandwidth"])
                self.up = mb(j["upload"]["bandwidth"])
                self.emit(f"Ping {self.ping:.1f} ms  jitter {self.jitter:.1f} ms")
                self.emit(f"Download {self.down:.1f} Mbps", T.GOOD)
                self.emit(f"Upload {self.up:.1f} Mbps", T.GOOD)
                if j.get("packetLoss") is not None:
                    self.emit(f"Packet loss {j['packetLoss']:.1f}%")
                ext = (j.get("interface") or {}).get("externalIp")
                if ext and ext != self.public_ip:
                    self.public_ip = ext
                    self.emit(f"Public IP: {ext}", T.DIM)
                if not self.isp and j.get("isp"):
                    self.isp = j["isp"]
                url = j.get("result", {}).get("url")
                if url:
                    self.emit(url, T.DIM)
            elif t in ("log", "error"):
                self.emit(j.get("message") or j.get("error") or str(j), T.WARN)
            self.bump()
        p.wait()
        if p.returncode not in (0, None) and self.down is None and not self.cancel:
            self.error = f"speedtest exited {p.returncode}"


# --------------------------------------------------------------------- iperf3
IPERF_RE = re.compile(r"\[\s*(\w+)\]\s+([\d.]+)-([\d.]+)\s+sec\s+[\d.]+\s+[KMGT]?Bytes\s+"
                      r"([\d.]+)\s+([KMGT]?)bits/sec(.*)$")
SCALE = {"": 1e-6, "K": 1e-3, "M": 1.0, "G": 1e3, "T": 1e6}


def parse_iperf_line(line):
    m = IPERF_RE.search(line)
    if not m:
        return None
    mbps = float(m.group(4)) * SCALE[m.group(5)]
    tail = m.group(6)
    kind = "sender" if "sender" in tail else ("receiver" if "receiver" in tail else "interval")
    return {"id": m.group(1), "t0": float(m.group(2)), "t1": float(m.group(3)),
            "mbps": mbps, "kind": kind}


class IperfTask(SpeedTask):
    name_ = "iperf3"

    def __init__(self, host, port=5201, duration=10, iface=None):
        super().__init__(iface)
        self.host, self.port, self.duration = host, port, duration
        self.server = f"{host}:{port}"
        self.proc = None

    def stop(self):
        self.cancel = True
        if self.proc:
            try:
                self.proc.terminate()
            except OSError:
                pass

    def _run_iperf(self, phase):
        """One iperf3 pass. Returns (mbps|None, error|None)."""
        self.progress = 0
        self.live = None
        cmd = ["iperf3", "-c", self.host, "-p", str(self.port), "-t", str(self.duration),
               "-f", "m", "--forceflush"] + (["-R"] if phase == "down" else [])
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, bufsize=1, errors="replace")
        result = sender = err = None
        for line in self.proc.stdout:
            self.raw_lines.append(line.rstrip())
            r = parse_iperf_line(line)
            if r is None:
                if "error" in line.lower():
                    err = line.strip()
                continue
            if r["kind"] == "interval":
                self.live = r["mbps"]
                self.progress = min(1.0, r["t1"] / self.duration)
            elif r["kind"] == "receiver":
                result = r["mbps"]
            else:
                sender = r["mbps"]
            self.bump()
        self.proc.wait()
        val = result if result is not None else sender
        return val, (None if val is not None else err)

    def execute(self):
        if not netutil.have("iperf3"):
            raise RuntimeError("iperf3 not installed")
        self.phase = "ping"
        self.emit(f"iperf3 server {self.host}:{self.port}", T.HEAD)
        rc, out = netutil.sh(["ping", "-n", "-c", "5", "-i", "0.2", "-W", "1", self.host], 10)
        m = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms", out)
        if m:
            self.ping, self.jitter = float(m.group(2)), float(m.group(4))
            self.emit(f"Ping {self.ping:.2f} ms (mdev {self.jitter:.2f})")
        else:
            self.emit("Ping: no reply (ICMP blocked?)", T.WARN)
        for phase in ("down", "up"):
            if self.cancel:
                return
            self.phase = phase
            val = None
            for attempt in range(3):
                if self.cancel:
                    return
                if phase == "up" or attempt:
                    time.sleep(1.5)   # iperf3 server needs a moment between tests
                val, err = self._run_iperf(phase)
                if val is not None or not err or "busy" not in err and "control" not in err \
                        and "connect" not in err:
                    break
                self.emit(f"Server not ready, retrying ({attempt + 1})…", T.WARN)
            if val is None:
                if not self.cancel:
                    self.error = err or "iperf3 failed"
                    self.emit(self.error, T.BAD)
                return
            setattr(self, phase, val)
            self.emit(f"{'Download (server→Pi)' if phase == 'down' else 'Upload (Pi→server)'} "
                      f"{val:.1f} Mbps", T.GOOD)

