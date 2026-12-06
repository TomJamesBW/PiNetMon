"""capturereader.html: summaries beside captures, embedding, staleness and safety."""
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from netmon.tools import capture as C  # noqa: E402
from netmon.tools import capreader as CR  # noqa: E402


def write_pcap(path, frames):
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1))
        for i, fr in enumerate(frames):
            f.write(struct.pack("<IIII", 1796200000 + i, 0, len(fr), len(fr)) + fr)


def arp_frame():
    return (b"\xff" * 6 + bytes.fromhex("b827eb112233") + b"\x08\x06" + bytes.fromhex("0001080006040001") +
            bytes.fromhex("b827eb112233") + bytes([10, 0, 0, 20]) + b"\x00" * 6 + bytes([10, 0, 0, 1]))


def embedded(html):
    text = Path(html).read_text()
    start = text.index('type="application/json">') + len('type="application/json">')
    return json.loads(text[start:text.index("</script>", start)])


class CaptureReaderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / CR.CAPTURE_SUBDIR).mkdir()
        self.pcap = self.root / CR.CAPTURE_SUBDIR / "capture-20261202-101500-eth0-aaaa.pcap"
        write_pcap(self.pcap, [arp_frame()] * 5)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_save_summary_writes_sidecar_and_reader(self):
        reader = CR.save_summary(self.pcap, C.analyze(str(self.pcap)), "eth0", "arp", "Desk")
        self.assertEqual(reader.resolve(), (self.root / "capturereader.html").resolve())
        side = json.loads(CR.summary_path(self.pcap).read_text())
        self.assertEqual(side["schema"], CR.SCHEMA)
        self.assertEqual(side["summary"]["packets"], 5)
        self.assertEqual(side["summary"]["proto"][0][:2], ["ARP", 5])
        data = embedded(reader)
        self.assertEqual(data["captures"][0]["file"], self.pcap.name)
        self.assertEqual(data["captures"][0]["filter"], "arp")
        self.assertNotIn("__PINETMON_CAPTURES__", reader.read_text())
        # sidecars are not listed as captures on the unit
        self.assertEqual([c["name"] for c in C.list_captures(str(self.pcap.parent))], [self.pcap.name])

    def test_reanalysis_keeps_interface_and_filter(self):
        CR.save_summary(self.pcap, C.analyze(str(self.pcap)), "eth0", "arp")
        CR.save_summary(self.pcap, C.analyze(str(self.pcap)))            # from Capture → Files
        side = json.loads(CR.summary_path(self.pcap).read_text())
        self.assertEqual((side["iface"], side["filter"]), ("eth0", "arp"))

    def test_unsummarised_and_stale_captures_listed_without_summary(self):
        CR.save_summary(self.pcap, C.analyze(str(self.pcap)))
        other = self.pcap.with_name("capture-20261202-120000-eth0-bbbb.pcap")
        write_pcap(other, [arp_frame()])
        with open(self.pcap, "ab") as f:                                 # capture changed since
            f.write(struct.pack("<IIII", 1796300000, 0, 42, 42) + arp_frame())
        data = embedded(CR.refresh_reader(self.root))
        names = {c["file"]: c for c in data["captures"]}
        self.assertNotIn("summary", names[other.name])
        self.assertNotIn("summary", names[self.pcap.name])
        self.assertTrue(any("out of date" in w for w in data["warnings"]))

    def test_payload_cannot_close_the_script_tag(self):
        r = C.analyze(str(self.pcap))
        CR.save_summary(self.pcap, r, "eth0", "</script><script>alert(1)</script>")
        text = (self.root / "capturereader.html").read_text()
        self.assertNotIn("</script><script>alert", text)
        self.assertEqual(embedded(self.root / "capturereader.html")["captures"][0]["filter"],
                         "</script><script>alert(1)</script>")

    def test_refresh_is_idempotent(self):
        CR.save_summary(self.pcap, C.analyze(str(self.pcap)))
        target = self.root / "capturereader.html"
        before = target.stat().st_mtime_ns
        time.sleep(0.02)
        CR.refresh_reader(self.root)
        self.assertEqual(before, target.stat().st_mtime_ns)

    def test_has_captures_and_outside_folder(self):
        self.assertTrue(CR.has_captures(self.root))
        loose = self.root / "loose.pcap"
        write_pcap(loose, [arp_frame()])
        self.assertIsNone(CR.save_summary(loose, C.analyze(str(loose))))   # no reader outside netmon-captures
        empty = Path(tempfile.mkdtemp())
        self.assertFalse(CR.has_captures(empty))

    def test_bad_sidecar_is_reported_not_fatal(self):
        CR.summary_path(self.pcap).write_text("{not json")
        data = embedded(CR.refresh_reader(self.root))
        self.assertEqual(len(data["captures"]), 1)
        self.assertTrue(data["warnings"])


if __name__ == "__main__":
    unittest.main()
