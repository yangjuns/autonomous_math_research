import http.client
import socket
import unittest
from unittest.mock import Mock, patch

import step4


def settled(n=12):
    return {
        "cost_nusd": n,
        "usage": {"cost_nusd": n},
        "breach": 0,
        "reservation_nusd": 100,
    }


def timeout():
    return {
        "cost_nusd": None,
        "breach": 0,
        "decision": "stop",
        "error": "timeout",
        "failure": "timeout",
        "reservation_nusd": 100,
    }


class Recovery(unittest.TestCase):
    def test_hold_is_separate_and_recounted_once(self):
        rows = [settled(), timeout()]
        self.assertEqual(step4.accounting(rows), (12, 100))
        self.assertEqual(step4.accounting(rows), (12, 100))
        self.assertIsNone(rows[-1]["cost_nusd"])
        self.assertFalse(step4.admission(112, 1, 100, 311))
        self.assertTrue(step4.admission(112, 1, 100, 312))

    def test_unknown_or_corrupt_cost_cannot_advance(self):
        for bad in [
            settled(-1),
            settled(101),
            dict(settled(), breach=1),
            dict(settled(), cost_nusd=0),
            dict(timeout(), error="failed"),
            dict(timeout(), decision="retry"),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                step4.accounting([bad])
        with self.assertRaises(ValueError):
            step4.accounting([timeout(), settled()])

    def test_connection_constructor_and_keepalive(self):
        # Exercise the actual Python HTTPS constructor, with network IO mocked.
        with (
            patch.object(
                http.client.HTTPSConnection, "connect", step4.keepalive_connect
            ),
            patch.object(step4, "_connect") as connect,
        ):
            conn = http.client.HTTPSConnection("example.invalid", timeout=480)
            conn.sock = Mock()
            conn.connect()
            connect.assert_called_once_with(conn)
            conn.sock.setsockopt.assert_any_call(
                socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1
            )
            conn.sock.setsockopt.assert_any_call(
                socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30
            )
            self.assertEqual(conn.timeout, 480)
