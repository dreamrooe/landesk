"""B3 address display masking regression tests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from landesk_core.address_mask import mask_address, mask_ip


class AddressMaskTests(unittest.TestCase):
    def test_ipv4_last_octet_only(self):
        self.assertEqual(mask_ip("192.168.1.20"), "•••.•••.•••.20")
        self.assertEqual(mask_address("192.168.1.20:8765"), "•••.•••.•••.20:8765")

    def test_ipv6_masked_by_default(self):
        raw = "240e:3b:2f00:1234:5678:9abc:def0:1"
        self.assertEqual(mask_ip(raw), "••••:••••:••••:••••")
        self.assertEqual(mask_address(f"[{raw}]:8765"), "[••••:••••:••••:••••]:8765")

    def test_hostnames_stay_readable(self):
        self.assertEqual(mask_address("demo-host:8765"), "demo-host:8765")


if __name__ == "__main__":
    unittest.main(verbosity=2)
