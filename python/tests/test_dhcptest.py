import os
import socket
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from netmon.tools import dhcptest as D  # noqa: E402


class SocketCleanupTests(unittest.TestCase):
    def run_test(self, recv_error):
        made = []

        def fake_socket(*_args):
            s = MagicMock()
            s.recv.side_effect = recv_error
            made.append(s)
            return s

        test = D.DhcpTest("eth0", server="192.0.2.1", wait=0.3)
        with patch.object(D.socket, "socket", side_effect=fake_socket), \
                patch.object(D.socket, "AF_PACKET", 17, create=True), \
                patch.object(D.N, "link_info", return_value={"exists": True, "mac": "02:00:00:00:00:01"}), \
                patch.object(D.N, "ipv4_cidr", return_value="192.0.2.10/24"):
            test.run()
        self.assertTrue(test.finished)
        self.assertEqual(len(made), 2)                  # relay and receive sockets
        for s in made:
            s.close.assert_called_once_with()
        return test

    def test_sockets_closed_when_no_offer_arrives(self):
        test = self.run_test(socket.timeout())
        self.assertTrue(any("No DHCP OFFER" in t for t, _ in test.lines))

    def test_sockets_closed_when_receive_fails(self):
        test = self.run_test(OSError("network is down"))
        self.assertTrue(any("network is down" in t for t, _ in test.lines))


if __name__ == "__main__":
    unittest.main()
