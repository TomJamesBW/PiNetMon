"""Public IP / ISP lookup parsing and fallbacks (offline)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

from netmon.tools import publicip as P

META = {"hostname": "speed.cloudflare.com", "clientIp": "203.0.113.9", "asn": 2856,
        "asOrganization": "British Telecommunications PLC", "colo": "LHR", "country": "GB",
        "city": "Maidstone", "region": "England"}


class Resp:
    def __init__(self, status, body):
        self.status, self.body = status, body

    def read(self):
        return self.body.encode()


class Conn:
    def __init__(self, routes):
        self.routes, self.path = routes, None

    def request(self, method, path, headers=None):
        self.path = path

    def getresponse(self):
        r = self.routes[self.path]
        if isinstance(r, Exception):
            raise r
        return Resp(*r)

    def close(self):
        pass


class PublicIp(unittest.TestCase):
    def test_parse_meta(self):
        info = P.parse_meta(json.dumps(META))
        self.assertEqual(info["ip"], "203.0.113.9")
        self.assertEqual(P.isp_text(info), "British Telecommunications PLC (AS2856)")
        self.assertEqual(P.place_text(info), "Maidstone, GB")
        self.assertEqual(P.parse_meta(dict(META, colo={"iata": "MAN"}))["colo"], "MAN")
        self.assertIsNone(P.parse_meta("not json"))
        self.assertIsNone(P.parse_meta({"asn": 1}))
        self.assertEqual(P.isp_text({"isp": "", "asn": 64500}), "AS64500")
        self.assertEqual(P.isp_text(None), "")

    def test_lookup_prefers_meta(self):
        routes = {P.META_PATH: (200, json.dumps(META))}
        info, raw = P.lookup(lambda h: Conn(routes), {})
        self.assertEqual(info["isp"], "British Telecommunications PLC")
        self.assertIn("clientIp", raw)

    def test_lookup_falls_back_to_trace_for_address(self):
        routes = {P.META_PATH: (403, "forbidden"),
                  P.TRACE_PATH: (200, "fl=1\nip=198.51.100.7\nloc=GB\ncolo=LHR\n")}
        info, _ = P.lookup(lambda h: Conn(routes), {})
        self.assertEqual(info["ip"], "198.51.100.7")
        self.assertEqual(P.isp_text(info), "")

    def test_lookup_gives_up_quietly(self):
        routes = {P.META_PATH: OSError("no route"), P.TRACE_PATH: OSError("no route")}
        info, raw = P.lookup(lambda h: Conn(routes), {})
        self.assertIsNone(info)
        self.assertIn("no route", raw)


if __name__ == "__main__":
    unittest.main()
