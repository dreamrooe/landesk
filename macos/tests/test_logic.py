import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from landesk_mac.logic import (
    format_host_port,
    mask_address,
    normalize_host,
    parse_connection_text,
)


class MacLogicTests(unittest.TestCase):
    def test_parse_ipv4_and_port(self):
        result = parse_connection_text("192.168.1.20:8765")
        self.assertEqual(result["host"], "192.168.1.20")
        self.assertEqual(result["port"], 8765)
        self.assertIsNone(result["tls"])

    def test_parse_plain_ip_default_port(self):
        result = parse_connection_text("192.168.1.20")
        self.assertEqual(result["host"], "192.168.1.20")
        self.assertEqual(result["port"], 8765)

    def test_parse_bracketed_ipv6_with_port(self):
        result = parse_connection_text("[2001:db8::1]:9000")
        self.assertEqual(result["host"], "2001:db8::1")
        self.assertEqual(result["port"], 9000)

    def test_parse_bare_ipv6(self):
        result = parse_connection_text("2001:db8::1")
        self.assertEqual(result["host"], "2001:db8::1")
        self.assertEqual(result["port"], 8765)

    def test_parse_landesk_uri_and_password(self):
        result = parse_connection_text("landesk://192.168.1.20:8765?password=123456")
        self.assertEqual(result["host"], "192.168.1.20")
        self.assertEqual(result["port"], 8765)
        self.assertEqual(result["password"], "123456")
        self.assertFalse(result["tls"])

    def test_parse_landesk_tls_uri(self):
        result = parse_connection_text("landesk+tls://[2001:db8::1]:9000?password=pw")
        self.assertEqual(result["host"], "2001:db8::1")
        self.assertEqual(result["port"], 9000)
        self.assertTrue(result["tls"])
        self.assertEqual(result["password"], "pw")

    def test_parse_invalid(self):
        self.assertIsNone(parse_connection_text(""))
        self.assertIsNone(parse_connection_text("landesk://"))
        self.assertIsNone(parse_connection_text("[2001:db8::1"))

    def test_mask_ipv4_last_octet(self):
        self.assertEqual(mask_address("192.168.1.20"), "•••.•••.•••.20")
        self.assertEqual(mask_address("192.168.1.20:8765"), "•••.•••.•••.20:8765")

    def test_mask_ipv6_all_hidden(self):
        self.assertEqual(mask_address("2001:db8::1"), "••••:••••:••••:••••")
        self.assertEqual(mask_address("[2001:db8::1]:8765"), "[••••:••••:••••:••••]:8765")

    def test_mask_hostname_and_port(self):
        self.assertEqual(mask_address("my-pc.local:8765"), "my-pc.local:8765")
        self.assertEqual(normalize_host("[2001:db8::1]"), "2001:db8::1")
        self.assertEqual(format_host_port("2001:db8::1", 8765), "[2001:db8::1]:8765")

    def test_parse_then_mask_roundtrip(self):
        for text in ("192.168.1.20:8765", "[2001:db8::1]:9000", "landesk://192.168.1.20:8765"):
            parsed = parse_connection_text(text)
            self.assertIsNotNone(parsed)
            masked = mask_address(format_host_port(parsed["host"], parsed["port"]))
            self.assertIn("•", masked)


if __name__ == "__main__":
    unittest.main()
