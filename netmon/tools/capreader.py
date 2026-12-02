"""Offline packet-capture reader for USB drives (capturereader.html).

Each capture analysed on the unit gets a small summary beside it,
netmon-captures/<capture>.pcap.summary.json. capturereader.html at the drive root
embeds every summary on the drive, so the results open in any browser with no
software installed. The reader can also open the .pcap files themselves to list and
decode individual packets; that happens in the browser, nothing is uploaded.

Refreshing the reader never analyses a capture (that can take minutes on a Pi), so it
is cheap enough to run whenever a drive is inserted.
"""
import json
import os
import re
import time
from pathlib import Path

from .. import __version__
from .. import reports as R

SCHEMA = "pinetmon.capture_summary"
CAPTURE_SUBDIR = "netmon-captures"
SUFFIX = ".summary.json"
READER = Path(__file__).resolve().parents[1] / "assets" / "capturereader.html"
READER_NAME = "capturereader.html"
MAX_SUMMARY_BYTES = 512 * 1024
MAX_CAPTURES = 500
MAX_EMBEDDED_BYTES = 20 * 1024 * 1024
TOP = 25


def _pairs(counter, n=TOP):
    return [[k, v] for k, v in counter.most_common(n)]


def summary_from_analysis(r):
    """JSON-safe form of tools.capture.analyze()'s result (same shape the reader builds)."""
    return {
        "packets": r["packets"], "bytes": r["bytes"], "first": r["first"], "last": r["last"],
        "truncated": bool(r["truncated"]), "linktype": r["linktype"], "error": r["error"],
        "proto": [[k, v, r["proto_bytes"][k]] for k, v in r["proto"].most_common(TOP)],
        "ipver": _pairs(r["ipver"]),
        "talkers": _pairs(r["talkers"]),
        "convs": [[a, b, byts, r["conv_pkts"][(a, b)]] for (a, b), byts in r["convs"].most_common(TOP)],
        "services": _pairs(r["services"]),
        "dns": _pairs(r["dns"], 50), "dns_names": len(r["dns"]),
        "icmp": _pairs(r["icmp"]),
        "vlans": sorted([[v, n] for v, n in r["vlans"].items()]),
        "macs": len(r["macs"]), "bcast": r["bcast"], "mcast": r["mcast"], "arp_req": r["arp_req"],
        "tcp": r["tcp"], "tcp_syn": r["tcp_syn"], "tcp_rst": r["tcp_rst"],
    }


def summary_path(pcap):
    return Path(str(pcap) + SUFFIX)


def drive_root(pcap):
    """The drive root for a capture saved as <root>/netmon-captures/<file>.pcap."""
    folder = Path(pcap).resolve().parent
    return folder.parent if folder.name == CAPTURE_SUBDIR else None


def validate_summary(doc):
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA or doc.get("schema_version") != 1:
        raise ValueError("not a PiNetMon capture summary")
    if not isinstance(doc.get("file"), str) or not isinstance(doc.get("size"), int):
        raise ValueError("summary has no file details")
    s = doc.get("summary")
    if not isinstance(s, dict) or not isinstance(s.get("packets"), int):
        raise ValueError("summary has no results")
    json.dumps(doc, allow_nan=False)
    return doc


def save_summary(pcap, analysis, iface="", expr="", device_name=""):
    """Write <pcap>.summary.json and refresh capturereader.html on the same drive.

    Returns the reader's path, or None when the capture isn't in a netmon-captures folder.
    Keeps the interface and filter of an earlier summary when re-analysed from Files.
    """
    pcap = Path(pcap)
    st = pcap.stat()
    previous = {}
    try:
        previous = json.loads(summary_path(pcap).read_text())
    except (OSError, ValueError):
        pass
    doc = {
        "schema": SCHEMA, "schema_version": 1, "file": pcap.name, "size": st.st_size,
        "mtime": int(st.st_mtime), "iface": iface or previous.get("iface", ""),
        "filter": expr or previous.get("filter", ""),
        "device": {"name": device_name or (previous.get("device") or {}).get("name", "PiNetMon"),
                   "version": __version__},
        "analysed_at": R.utc_now(),
        "summary": summary_from_analysis(analysis),
    }
    validate_summary(doc)
    data = json.dumps(doc, ensure_ascii=True, indent=1, allow_nan=False).encode("utf-8")
    R._atomic(summary_path(pcap), data)
    root = drive_root(pcap)
    return refresh_reader(root) if root else None


def has_captures(root):
    try:
        d = R._inside(root, Path(CAPTURE_SUBDIR))
        return d.is_dir() and any(d.glob("*.pcap"))
    except OSError:
        return False


def load_captures(root):
    """Every .pcap in netmon-captures/, newest first, with its summary when it is current."""
    directory = R._inside(root, Path(CAPTURE_SUBDIR))
    captures, warnings, used = [], [], 0
    if not directory.is_dir():
        return captures, warnings
    pcaps = sorted((p for p in directory.glob("*.pcap") if not p.is_symlink()),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for pcap in pcaps:
        if len(captures) >= MAX_CAPTURES:
            warnings.append("Only the newest %d captures are listed." % MAX_CAPTURES)
            break
        st = pcap.stat()
        entry = {"file": pcap.name, "size": st.st_size, "mtime": int(st.st_mtime)}
        side = summary_path(pcap)
        if side.exists() and not side.is_symlink():
            try:
                if side.stat().st_size > MAX_SUMMARY_BYTES:
                    raise ValueError("summary exceeds 512 KB")
                data = side.read_bytes()
                doc = validate_summary(json.loads(data))
                if doc["file"] != pcap.name or doc["size"] != st.st_size:
                    raise ValueError("summary is out of date (the capture changed)")
                if used + len(data) > MAX_EMBEDDED_BYTES:
                    raise ValueError("reader size limit reached")
                used += len(data)
                entry.update({k: doc[k] for k in ("iface", "filter", "device", "analysed_at", "summary")
                              if k in doc})
            except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
                warnings.append(pcap.name + ": " + str(error))
        captures.append(entry)
    return captures, warnings


def refresh_reader(root):
    """Write capturereader.html at the drive root; only rewrite it when it changes."""
    root = Path(root)
    if not root.is_dir():
        raise OSError("Storage is not available")
    captures, warnings = load_captures(root)
    payload = json.dumps(dict(reader_version=1, captures=captures, warnings=warnings),
                         ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    payload = payload.replace("<", "\\u003c")
    document = READER.read_text().replace("__PINETMON_CAPTURES__", payload).encode("utf-8")
    target = R._inside(root, Path(READER_NAME))
    if target.is_symlink() or not target.exists() or target.read_bytes() != document:
        R._atomic(target, document)
    return target


def main(argv=None):
    """python3 -m netmon.tools.capreader <drive root> [--analyse]"""
    import argparse
    from . import capture as C
    parser = argparse.ArgumentParser(description="Write capturereader.html for a drive")
    parser.add_argument("root", help="drive root containing netmon-captures/")
    parser.add_argument("--analyse", action="store_true",
                        help="summarise captures that have no current summary first")
    args = parser.parse_args(argv)
    if args.analyse:
        captures, _ = load_captures(args.root)
        for c in captures:
            if "summary" not in c:
                path = Path(args.root) / CAPTURE_SUBDIR / c["file"]
                print("analysing", path.name, flush=True)
                r = C.analyze(str(path))
                if not r["error"]:
                    save_summary(path, r)
    print(refresh_reader(args.root))


if __name__ == "__main__":
    main()
