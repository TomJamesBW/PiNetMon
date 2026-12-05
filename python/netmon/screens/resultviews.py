"""Shared presentation-only Graphical/RAW switch. Switching never starts a network job."""
import json
import math
import os
import time

import pygame

from .. import netutil as N, theme as T
from ..theme import P
from ..widgets import Button, ListView, LogView, PagedGrid, PagedLogView, nice_title, text


def plain(value):
    """JSON-safe decoded measurements, including DHCP option bytes and tuple keys."""
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in list(value.items())}
    if isinstance(value, (list, tuple, set)):
        return [plain(v) for v in list(value)]
    return value


def card(title, value="", detail="", colour=T.ACCENT, fraction=None, action=None, stages=None, nodes=None):
    return dict(title=str(title), value=str(value), detail=str(detail), colour=colour,
                fraction=fraction, action=action, stages=stages, nodes=nodes)


def metric(value, unit=""):
    return "Not reported" if value is None else f"{value:.2f} {unit}".strip()


class ResultViews:
    """Mixin installed after a screen builds its controls and original result widget."""
    result_kind = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.raw_view = False
        self._result_snapshot = None
        self._raw_snapshot = None
        self.result_source = getattr(self, "log", None) or self.list
        r = self.result_source.rect.copy()
        if self.result_kind == "speed" and not self.portrait:
            self.status_r.w -= P(144)
            self.b_view = self.add(Button((self.W-P(140),self.status_r.y-P(3),P(136),P(28)),"",self.toggle_result_view,style="chip",font_size=12))
            r.y += P(4)
            r.h -= P(4)
        elif self.result_kind == "dns":
            self.b_view = self.btn_raw
            self.b_view.on_tap = self.toggle_result_view
        else:
            self.b_view = self.add(Button((r.x, r.y, r.w, P(28)), "", self.toggle_result_view,
                                          style="chip", font_size=13))
            r.y += P(32)
            r.h -= P(32)
        # Keep the source widget and its buffers, adjusting only its viewport.
        self.result_source.rect = r.copy()
        if isinstance(self.result_source, LogView):
            self.result_source.rows = max(1, (r.h - 2 * self.result_source.pad) // self.result_source.lh)
            self.result_source.top = min(self.result_source.top, self.result_source.max_top())
        self.result_graph = self.add(PagedGrid(r, self.render_result_card, self.open_result,
                                               columns=1 if self.portrait else 2))
        self.result_raw = self.add(PagedLogView(r, size=11, cont_indent=2))
        self.result_raw.MAX_LINES = 200000
        self.result_raw.follow = False
        self._apply_result_view()
        self.refresh_result_views()
        # Screens own their update methods; wrap the bound method after build so
        # presentation updates always follow their existing job/state processing.
        self._source_update = self.update
        self.update = self._update_result_views
        self._result_refresh_at = 0
        self._packet_version = -1

    def _apply_result_view(self):
        # Network/Wi-Fi cards retain their existing tap-to-detail navigation.
        native = self.result_kind in ("netscan", "wifi")
        self.result_source.visible = native and not self.raw_view
        self.result_graph.visible = not native and not self.raw_view
        self.result_raw.visible = self.raw_view
        self.b_view.label = ("View: RAW" if self.raw_view else "View: Cards") if self.result_kind in ("dns", "speed") else ("RAW evidence  ·  tap for cards" if self.raw_view else "Result cards  ·  tap for RAW")
        self.b_view.segments = (("Cards", "Raw"), 1 if self.raw_view else 0)

    def toggle_result_view(self):
        self.raw_view = not self.raw_view
        self._apply_result_view()
        if self.raw_view and self.result_kind == "capture_results":
            self.ensure_packet_output()
        self.refresh_result_views()
        self.app.dirty = True

    def open_result(self, item):
        if item.get("action"):
            item["action"]()
        else:
            from .resultdetail import ResultDetailScreen
            self.app.push(ResultDetailScreen(self.app, item))

    def render_result_card(self, s, r, item, pressed):
        colour = item["colour"]
        verdict = T.status_kind(colour)
        pygame.draw.rect(s, T.PANEL2 if pressed else T.PANEL, r, border_radius=P(7))
        pygame.draw.rect(s, colour, (r.x + P(4), r.y + P(7), P(3), r.h - P(14)), border_radius=P(2))
        title_w = r.w - P(22) - (P(18) if verdict else 0)
        text(s, nice_title(item["title"]), (r.x + P(13), r.y + P(4)), 10, T.DIM, max_w=title_w)
        if verdict:
            from ..icons import draw_glyph
            glyph = {"pass": "✓", "fail": "✗", "warn": "⚠"}[verdict]
            draw_glyph(s, glyph, pygame.Rect(r.right - P(20), r.y + P(6), P(12), P(11)), colour)
        value_colour = colour if verdict else T.FG
        content_bottom = r.y + P(22) + T.font(15, True).get_height()
        if item.get("nodes"):
            width = (r.w - P(52)) // 2
            left = pygame.Rect(r.x + P(13), r.y + P(21), width, P(20))
            right = pygame.Rect(r.right - P(10) - width, r.y + P(21), width, P(20))
            pygame.draw.line(s, colour, (left.right, left.centery), (right.x, right.centery), P(2))
            content_bottom = left.bottom
            for box, label in zip((left, right), item["nodes"]):
                pygame.draw.rect(s, T.PANEL2, box, border_radius=P(5))
                text(s, label, box.center, 11, T.FG, True, anchor="center", max_w=box.w - P(8))
        elif item.get("stages"):
            stages = item["stages"]
            gap = P(6)
            width = (r.w - P(20) - gap) // 2
            content_bottom = r.y + P(22)
            for i, (label, col) in enumerate(stages):
                box = pygame.Rect(r.x + P(10) + (i % 2) * (width + gap),
                                  r.y + P(22) + (i // 2) * P(21), width, P(18))
                done = col not in (T.DIM, T.FAINT)
                pygame.draw.rect(s, T.tint(col, .25) if done else T.PANEL2, box, border_radius=P(5))
                text(s, label, box.center, 10, col if done else T.DIM, True, anchor="center", max_w=box.w - P(6))
                content_bottom = max(content_bottom, box.bottom)
        else:
            text(s, item["value"], (r.x + P(13), r.y + P(20)), 15, value_colour, True, max_w=r.w - P(24))
        # The full detail remains available by tapping the card. Never place
        # its caption on top of stage badges or connected-path nodes.
        if r.bottom - P(20) >= content_bottom + 2:
            text(s, item["detail"], (r.x + P(13), r.bottom - P(21)), 10, T.DIM, max_w=r.w - P(24))
        frac = item.get("fraction")
        if frac is not None and math.isfinite(frac):
            track = pygame.Rect(r.x + P(13), r.bottom - P(6), r.w - P(24), P(3))
            pygame.draw.rect(s, T.PANEL2, track, border_radius=P(1))
            pygame.draw.rect(s, colour, (track.x, track.y, int(track.w * max(0, min(1, frac))), P(3)), border_radius=1)

    def _update_result_views(self):
        changed = self._source_update()
        packet_version = getattr(getattr(self, "packet_job", None), "version", -1)
        now = time.monotonic()
        if now >= self._result_refresh_at or packet_version != self._packet_version:
            self._result_refresh_at = now + 0.2
            self._packet_version = packet_version
            changed = self.refresh_result_views() or changed
        return changed

    def refresh_result_views(self):
        cards, raw = result_data(self)
        # Suppress rebuilds when background data has not changed; retain both scroll positions.
        signature = repr([{k: v for k, v in row.items() if k != "action"} for row in cards])
        changed = signature != self._result_snapshot
        if changed:
            self.result_graph.set_items(cards)
            self._result_snapshot = signature
        if self.raw_view and raw != self._raw_snapshot:
            self.result_raw.set_lines([(line, T.FG) for line in raw.splitlines()])
            self._raw_snapshot = raw
            changed = True
        return changed

    def ensure_packet_output(self):
        if getattr(self, "packet_job", None) is not None:
            return
        def decode(job):
            job.emit("Decoded packet listing (first 1,000 packets). Full capture remains in the PCAP.", T.HEAD)
            rc, output = N.sh(["tcpdump", "-n", "-tttt", "-v", "-r", self.path, "-c", "1000"], 20)
            job.emit(output or f"tcpdump exited {rc}", T.FG if rc == 0 else T.WARN)
        self.packet_job = N.ThreadJob(decode)


def source_lines(screen):
    source = getattr(screen, "log", None)
    return list(source.src) if source else []


def alerts(screen):
    return [card("Notice", line, "See RAW for full details", col)
            for line, col in source_lines(screen) if line and col in (T.BAD, T.WARN)][-6:]


def dump(label, value):
    return label + "\n" + json.dumps(plain(value), indent=2, ensure_ascii=False)


def result_data(s):
    kind = s.result_kind
    if kind in ("netscan", "wifi") and not s.raw_view:
        return [], ""
    cards = []
    raw = "\n".join(line for line, _ in source_lines(s))
    if kind == "diagnostics":
        cards = list(getattr(getattr(s, "job", None), "results", []))
        if not cards:
            cards = [card("Ready", s.title, "Start a test; see RAW for usage notes", T.HEAD)]
    elif kind == "portinfo":
        sc = s.scan
        if sc:
            sm = sc.summary()
            cards = [card("CONNECTED PATH", f"Pi ({sc.iface}) → {sm['name'] or 'Switch unknown'}",
                          f"Port {sm['port'] or 'not advertised'}", T.HEAD,
                          nodes=(f"Pi · {sc.iface}", sm['name'] or 'Switch unknown')),
                     card("DATA VLAN", sm["vlan"] or "Not advertised", sm.get("vlan_name") or "", T.ACCENT),
                     card("TAGGED VLANs OBSERVED", ", ".join(map(str, sm.get("tagged") or [])) or "Not observed",
                          "Passive 802.1Q tags; no observed tags is inconclusive",
                          T.HEAD if sm.get("tagged") else T.WARN),
                     card("VOICE VLAN", sm["voice_vlan"] or "Not advertised", "From switch advertisements", T.WARN),
                     card("POWER / PoE", sm["poe"] or "Not advertised", "Reported allocation; not a power measurement", T.GOOD)]
            for name, values in list(sc.sections.items()):
                for label, value in values:
                    cards.append(card(f"{name} · {label}", value, colour=T.HEAD))
            raw = "Decoded discovery fields and adapter details (not original packet bytes)\n" + raw
    elif kind == "dhcp":
        t = s.test
        if t:
            replies = list(t.replies)
            lines = [line for line, _ in list(t.lines)]
            types = {p["type"] for _, p, _ in replies}
            stages = [("DISCOVER", T.GOOD if any("DISCOVER on" in l for l in lines) else T.DIM),
                      ("OFFER", T.GOOD if "OFFER" in types else T.DIM),
                      ("REQUEST", T.GOOD if any(l.startswith("REQUEST ") for l in lines) else T.DIM),
                      ("NAK" if "NAK" in types else "ACK", T.BAD if "NAK" in types else T.GOOD if "ACK" in types else T.DIM)]
            cards.append(card("DHCP CONVERSATION", detail="Full DORA" if t.dora else "Discover only: REQUEST / ACK not run", stages=stages))
            servers = {p["opts"].get(54, src) for _, p, src in replies if p["type"] == "OFFER"}
            if len(servers) > 1:
                cards.append(card("MULTIPLE DHCP SERVERS", f"{len(servers)} servers answered", "Check these are expected; investigate unknown servers", T.WARN))
            from ..tools.dhcptest import describe_options
            for ms, p, src in replies:
                cards.append(card(f"{p['type']} · {src}", p["yiaddr"], f"Response {ms:.0f} ms", T.BAD if p["type"] == "NAK" else T.GOOD))
                for label, value in describe_options(p["opts"]):
                    cards.append(card(label, value, colour=T.HEAD))
            raw = raw + "\n\n" + dump("Decoded DHCP replies (option bytes in hex)", replies)
    elif kind == "portscan":
        sc = s.scan
        if sc:
            cards = [card("TCP SCAN", f"{len(sc.open)} open · {sc.closed} closed · {sc.filtered} filtered",
                          sc.error or f"{sc.host} · {sc.phase}", T.BAD if sc.error else T.HEAD,
                          sc.done_count / max(1, len(sc.ports)))]
            for port, info in sorted(list(sc.open.items())):
                tls = info.get("tls", [])
                expired = any("EXPIRED" in line for line in tls)
                cards.append(card(f"OPEN · TCP {port}", info["service"] or "Unknown service", info.get("banner") or "No banner reported", T.GOOD))
                if tls:
                    cards.append(card(f"TLS · TCP {port}", "Expired certificate" if expired else tls[0], "Certificate details below; identity not verified", T.BAD if expired else T.HEAD))
                    cards.extend(card(f"Certificate · TCP {port}", line, colour=T.BAD if "EXPIRED" in line else T.HEAD) for line in tls[1:])
            raw = dump("Decoded TCP connect scan / banners / certificate fields", dict(host=sc.host, ip=sc.ip, phase=sc.phase,
                       error=sc.error, total=len(sc.ports), done=sc.done_count, closed=sc.closed, filtered=sc.filtered, open=sc.open))
    elif kind == "netscan":
        sc = s.scan
        raw = dump("Decoded discovery data (ARP / ping / name and service probes)",
                   dict(phase=sc.phase, error=sc.error, method=sc.method, note=sc.note, hosts=s.sorted_hosts()) if sc else {})
    elif kind == "dns":
        results = list(getattr(s, "dns_results", []))
        baseline = next((r for name, r in results if name == "doh"), None)
        from .dns import answer_set
        for name, r in results:
            differs = baseline is not None and name != "doh" and answer_set(r) != answer_set(baseline)
            status = r.get("error") or r.get("status") or "No response"
            colour = T.WARN if differs else T.GOOD if status == "NOERROR" else T.BAD
            cards.append(card(f"DNS · {name}", status, f"{r.get('qtime')} ms · {r.get('server') or name}" + (" · differs from DoH" if differs else ""), colour))
            for section, records in r["sections"].items():
                for owner, ttl, typ, value in records:
                    cards.append(card(f"{section} · {typ}", value, f"{owner} · TTL {ttl}", T.HEAD))
        raw = "\n\n".join(f"── {name} ──\n{r.get('raw') or dump('Decoded response', r)}" for name, r in results)
        raw += "\n\nDiagnostics\n" + "\n".join(line for line, _ in source_lines(s))
    elif kind == "ping":
        n, recv = s.max_seq, s.recv
        loss = max(0, 100 * (n - recv) / n) if n else None
        cards = [card("PACKETS", f"{n} sent · {recv} received", "Awaiting replies" if not n else f"Loss {loss:.1f}%", T.GOOD if loss == 0 else T.WARN)]
        if s.rtts:
            cards.extend([card("LATENCY", metric(s.rtts[-1], "ms"), f"Average {sum(s.rtts)/len(s.rtts):.2f} ms", T.HEAD),
                          card("RANGE", f"{min(s.rtts):.2f} – {max(s.rtts):.2f} ms", "Minimum / maximum received RTT", T.ACCENT)])
    elif kind == "speed":
        t = s.task
        if t:
            live=lambda key: t.live if t.phase==key and not t.done and t.live is not None else getattr(t,key)
            cards = [card("LATENCY / JITTER", metric(live("ping"), "ms"), f"Jitter: {metric(t.jitter, 'ms')}", T.HEAD),
                     card("DOWNLOAD", metric(live("down"), "Mbps"), t.server or "Server not reported", T.GOOD),
                     card("UPLOAD", metric(live("up"), "Mbps"), t.error or t.phase, T.BAD if t.error else T.ACCENT),
                     card("TEST STATUS", "Failed" if t.error else "Complete" if t.done else t.phase.title(),
                          t.error or t.server or "Waiting for measurements", T.BAD if t.error else T.HEAD)]
            if getattr(t, "public_ip", "") or getattr(t, "isp", ""):
                cards.insert(3, card("PUBLIC IP / ISP", t.public_ip or "Not reported",
                                     t.isp or "Provider not reported", T.HEAD))
            raw = "Engine measurements / command output\n" + "\n".join(getattr(t, "raw_lines", [])) + "\n" + raw
            raw += "\n" + dump("Current engine state", {k: getattr(t, k, None) for k in ("phase", "server", "public_ip", "isp", "place", "ping", "jitter", "down", "up", "live", "progress", "error")})
    elif kind == "wifi":
        from ..tools import wifi as W
        raw = dump("Decoded Wi-Fi survey / capabilities / link", dict(interface=s.wif, radio=s.radio, error=s.state.error,
                        capabilities=s.caps, link=s.lk, access_points=list(s.state.bss)))
        raw += "\n\nOriginal scan output\n" + W.SCAN_OUTPUT.get(s.wif, "No scan output captured yet")
        raw += "\n\nOriginal link output\n" + W.LINK_OUTPUT.get(s.wif, "No link output captured yet")
    elif kind == "capture":
        c = s.cap
        if c:
            cards = [card("RECORDING" if not c.finished else "CAPTURE STOPPED", f"{c.packets:,} packets",
                          f"{c.bytes:,} bytes · {c.elapsed():.0f}s · {c.iface}", T.BAD if c.error else T.ACCENT),
                     card("FILE", os.path.basename(c.path), c.error or c.stop_reason or "Recording to selected USB drive", T.WARN if c.error else T.HEAD)]
            # Live counters are indicative decoded line counts, not complete protocol accounting.
            from collections import Counter
            counts = Counter("ARP" if "arp" in line.lower() else "ICMP" if "icmp" in line.lower() else "UDP" if "udp" in line.lower() else "TCP" if "tcp" in line.lower() else "Other" for line in list(c.lines))
            cards.extend(card(f"LIVE DECODE SAMPLE · {name}", f"{n} lines", "Sample only; full protocol analysis appears after stop", T.HEAD, n / max(1, sum(counts.values()))) for name, n in counts.most_common())
        raw = "Live decoded packet listing (bounded display buffer; full packets saved to PCAP)\n" + raw
    elif kind == "capture_results":
        r = s.res
        if r and not r["error"]:
            from ..tools.capture import human
            dur = r["last"] - r["first"] if r["first"] is not None else 0
            cards = [card("CAPTURE TOTALS", f"{r['packets']:,} packets · {human(r['bytes'])}", f"{dur:.2f}s" + (" · analysis limit reached" if r["truncated"] else ""), T.HEAD)]
            cards += alerts(s)
            cards.extend(card(f"PROTOCOL · {name}", f"{100*n/max(1,r['packets']):.1f}%", f"{n:,} packets · {human(r['proto_bytes'][name])}", T.ACCENT, n/max(1,r["packets"])) for name, n in r["proto"].most_common())
            cards.extend(card("TOP TALKER · sent + received", ip, human(n), T.GOOD, n/max(1,r["bytes"])) for ip, n in r["talkers"].most_common(10))
            cards.extend(card("CONVERSATION", f"{a} ↔ {b}", human(n), T.HEAD) for (a,b), n in r["convs"].most_common(10))
            cards.extend(card("SERVICE", name, f"{n:,} packets", T.ACCENT) for name, n in r["services"].most_common(10))
            cards.extend(card("DNS QUERY", name, f"{n} queries", T.HEAD) for name, n in r["dns"].most_common(10))
        job = getattr(s, "packet_job", None)
        raw = "\n".join(line for line, _ in list(job.lines)) if job else "Switch to RAW to decode the saved capture."
        if job and job.running:
            raw += "\nDecoding…"
    if kind not in ("capture_results", "netscan", "wifi"):
        cards += alerts(s)
    if not cards:
        # Instructions and explicit failures remain visible before any measurements arrive.
        cards = [card("DETAILS", line, colour=col or T.DIM) for line, col in source_lines(s) if line][-12:]
    return cards, raw
