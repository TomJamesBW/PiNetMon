"""Bluetooth radar and Find mode: distance mapping, bearings, smoothing, warmer/colder."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

from netmon.screens import bluetooth as S
from netmon.tools import bluetooth as B


class RadarMaths(unittest.TestCase):
    def test_fraction_is_log_scaled_and_clamped(self):
        self.assertEqual(S.radar_fraction(0.01), 0.0)
        self.assertEqual(S.radar_fraction(500), 1.0)
        self.assertEqual(S.radar_fraction(None), 1.0)
        self.assertAlmostEqual(S.radar_fraction(3), 0.5, places=3)   # geometric midpoint of 0.3..30
        self.assertLess(S.radar_fraction(1), S.radar_fraction(10))

    def test_bearing_is_stable_and_in_range(self):
        a = S.bearing("A4:C3:F0:85:AC:2D")
        self.assertEqual(a, S.bearing("a4:c3:f0:85:ac:2d"))
        self.assertTrue(0 <= a < 360)
        self.assertNotEqual(a, S.bearing("A4:C3:F0:85:AC:2E"))

    def test_distance_uses_advertised_power_else_default(self):
        d = B.Device({"Address": "E0:00:00:00:00:0A", "RSSI": -59})
        dist, guessed = S.radar_distance(d)
        self.assertTrue(guessed)
        self.assertEqual(dist, 1.0)
        d = B.Device({"Address": "E0:00:00:00:00:0B", "RSSI": -65, "TxPower": -24})   # -65 @1m
        dist, guessed = S.radar_distance(d)
        self.assertFalse(guessed)
        self.assertEqual(dist, 1.0)

    def test_smoothing_uses_recent_median(self):
        d = B.Device({"Address": "11:22:33:44:55:66", "RSSI": -60})
        now = time.time()
        d.rssi_hist = [(now - 30, -40), (now - 3, -70), (now - 2, -60), (now - 1, -90)]
        d.props["RSSI"] = -90
        self.assertEqual(S.smoothed_rssi(d, now), -70)
        d.rssi_hist = [(now - 30, -40)]
        self.assertEqual(S.smoothed_rssi(d, now), -90)    # nothing recent: latest reading

    def test_blip_kind(self):
        tile = B.Device({"Address": "E6:01:02:03:04:05", "RSSI": -77,
                         "ServiceData": {"0000feed-0000-1000-8000-00805f9b34fb": bytes(10)}})
        self.assertEqual(S.blip_kind(tile), "tracker")
        self.assertEqual(S.blip_kind(B.Device({"Address": "x", "RSSI": -50})), "other")


class FindMode(unittest.TestCase):
    def test_stats_compare_recent_against_older(self):
        now = 1000.0
        hist = [(now - 7, -80), (now - 5, -78), (now - 3, -76), (now - 1.5, -66), (now - 0.5, -64)]
        cur, trend = S.find_stats(hist, now)
        self.assertEqual(cur, -65)
        self.assertEqual(trend, -65 - (-78))
        self.assertEqual(S.find_stats([], now), (None, None))
        self.assertEqual(S.find_stats([(now - 1, -70)], now), (-70, None))

    def test_warmth_thresholds(self):
        self.assertEqual(S.warmth(None)[0], None)
        self.assertEqual(S.warmth(4)[0], "warmer")
        self.assertEqual(S.warmth(-4)[0], "colder")
        self.assertEqual(S.warmth(2)[0], "steady")

    def test_pulse_quickens_as_signal_rises(self):
        self.assertGreater(S.pulse_period(-90), S.pulse_period(-60))
        self.assertAlmostEqual(S.pulse_period(-35), 0.3)
        self.assertAlmostEqual(S.pulse_period(None), 1.6)

    def test_device_path(self):
        self.assertEqual(B.device_path("/org/bluez/hci1", "a4:c3:f0:85:ac:2d"),
                         "/org/bluez/hci1/dev_A4_C3_F0_85_AC_2D")

    def test_ingest_adds_and_updates(self):
        sc = B.BtScanner()
        sc._ingest({"Address": "AA:BB:CC:DD:EE:FF"})                 # cached, not heard: ignored
        self.assertEqual(sc.devices, {})
        sc._ingest({"Address": "AA:BB:CC:DD:EE:FF", "RSSI": -70})
        sc._ingest({"Address": "AA:BB:CC:DD:EE:FF", "RSSI": -60})
        d = sc.devices["AA:BB:CC:DD:EE:FF"]
        self.assertEqual(d.rssi, -60)
        self.assertEqual(d.updates, 2)


if __name__ == "__main__":
    unittest.main()
