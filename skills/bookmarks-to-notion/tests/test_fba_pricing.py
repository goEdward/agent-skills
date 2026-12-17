"""Regression tests for freight rounding and purchase-cost limits."""

import sys
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import fba_pricing  # noqa: E402


class TestFbaPricing(unittest.TestCase):
    def test_dimensional_weight_and_rounding(self):
        result = fba_pricing.freight_quote(
            [Decimal(11), Decimal(7), Decimal(3)],
            Decimal("0.02"),
            [Decimal(25), Decimal(56)],
        )
        self.assertEqual(result["billable_kg"], "0.0385")
        self.assertEqual(result["ocean_cny"], "0.96")
        self.assertEqual(result["air_cny"], "2.16")

    def test_use_gross_weight_when_heavier(self):
        result = fba_pricing.freight_quote(
            [Decimal(10), Decimal(10), Decimal(3)],
            Decimal("0.125"),
            [Decimal(15), Decimal(50)],
        )
        self.assertEqual(result["billable_kg"], "0.125")
        self.assertEqual(result["ocean_cny"], "1.88")
        self.assertEqual(result["air_cny"], "6.25")

    def test_cost_limit_rounds_down_and_flags_unreachable_margin(self):
        for net, expected in [("28.01", "6.33"), ("21.00", None)]:
            with self.subTest(net=net):
                result = fba_pricing.cost_limit(Decimal(net), Decimal("86.70"), Decimal(25))
                self.assertEqual(result["max_purchase_cost_cny"], expected)


if __name__ == "__main__":
    unittest.main()
