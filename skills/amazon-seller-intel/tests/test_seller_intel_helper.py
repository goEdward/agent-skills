import json
import subprocess
import sys
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPT_PATH = SKILL_DIR / "scripts" / "seller_intel_helper.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import seller_intel_helper as helper  # noqa: E402


class TestSellerIntelHelper(unittest.TestCase):
    def test_missing_scale_evidence(self):
        for count in (None, 0):
            self.assertIn("未知", helper.estimate_seller_scale("US", count)["baseline_tier"])

    def test_parse_us_sp_url(self) -> None:
        res = helper.parse_seller_target("https://amazon.com/sp?seller=A1EXAMPLE00001")
        self.assertEqual(res["site"], "US")
        self.assertEqual(res["seller_id"], "A1EXAMPLE00001")
        self.assertEqual(res["marketplace_id"], "ATVPDKIKX0DER")
        self.assertEqual(res["default_zip"], "10001")
        self.assertEqual(res["profile_url"], "https://www.amazon.com/sp?seller=A1EXAMPLE00001")

    def test_parse_de_and_jp_urls(self) -> None:
        de = helper.parse_seller_target("https://www.amazon.de/sp?ie=UTF8&seller=A2EXAMPLE00002")
        self.assertEqual(de["site"], "DE")
        self.assertEqual(de["default_zip"], "10115")
        self.assertEqual(de["currency"], "EUR")

        jp = helper.parse_seller_target("https://www.amazon.co.jp/s?me=A2EXAMPLE00002")
        self.assertEqual(jp["site"], "JP")
        self.assertEqual(jp["default_zip"], "100-0001")
        self.assertEqual(jp["currency"], "JPY")

    def test_parse_bare_seller_id_with_uk_alias(self) -> None:
        uk = helper.parse_seller_target("A2EXAMPLE00002", default_site="GB")
        self.assertEqual(uk["site"], "UK")
        self.assertEqual(uk["domain"], "www.amazon.co.uk")
        self.assertEqual(uk["default_zip"], "SW1A 1AA")

    def test_exact_host_and_identifier_boundaries(self):
        for target in ("notamazon.com/?seller=A1EXAMPLE00001",
                       "amazon.com/?name=A1EXAMPLE00001",
                       "amazon.com/?seller=A1EXAMPLE00001&smid=A2EXAMPLE00002",
                       "amazon.com/#seller=A1EXAMPLE00001"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                helper.parse_seller_target(target)
        self.assertEqual(helper.parse_seller_target(
            "m.amazon.co.uk/s?SMID=A1EXAMPLE00001")["site"], "UK")

    def test_parse_invalid_raises(self) -> None:
        with self.assertRaises(ValueError):
            helper.parse_seller_target("https://example.com/sp?seller=A1EXAMPLE00001")
        with self.assertRaises(ValueError):
            helper.parse_seller_target("https://www.amazon.com/dp/B0EXAMPLE1")

    def test_estimate_micro_vs_mid_seller(self) -> None:
        micro = helper.estimate_seller_scale(
            site="US", feedback_lifetime=2, sku_count=7, min_price=8.99, max_price=26.99
        )
        self.assertEqual(micro["feedback_basis"], "lifetime_fallback")
        self.assertEqual(micro["est_lifetime_orders"], [200, 400])
        for k in ("est_annual_orders", "est_monthly_orders", "est_annual_gmv"):
            self.assertIsNone(micro[k])
        self.assertEqual(micro["baseline_tier"], "新店测款 / 小微卖家")

        mid = helper.estimate_seller_scale(
            site="US", feedback_12m=132, sku_count=268, min_price=16.99, max_price=47.99
        )
        self.assertEqual(mid["feedback_basis"], "12m")
        self.assertEqual(mid["est_annual_orders"], [13200, 26400])
        self.assertEqual(mid["baseline_tier"], "成熟中型精铺 / 精品卖家")

    def test_cli_multi_seller_compare_mode(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                "parse",
                "https://amazon.com/sp?seller=A1EXAMPLE00001",
                "https://amazon.com/sp?seller=A2EXAMPLE00002",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "compare")
        self.assertEqual(data["count"], 2)


    def test_estimate_conflicts(self):
        for kw in [dict(min_price=float("inf")), dict(max_price=-2),
                   dict(min_price=20, max_price=10), dict(feedback_12m=1, feedback_lifetime=0)]:
            with self.assertRaises(ValueError):
                helper.estimate_seller_scale("US", **kw)
        self.assertIsNone(helper.estimate_seller_scale("US", 0)["est_annual_orders"])
        self.assertIn("未知", helper.estimate_seller_scale("DE", None, 1000)["baseline_tier"])

    def test_marketplace_consistency(self):
        url = "https://amazon.de/sp?seller=A1EXAMPLE00001"
        for suffix in ("unknown", "ATVPDKIKX0DER", "A1PA6795UKMFR9&marketplaceId=ATVPDKIKX0DER"):
            with self.assertRaises(ValueError):
                helper.parse_seller_target(url + "&marketplaceID=" + suffix)
        result = subprocess.check_output([sys.executable, str(SCRIPT_PATH), "parse", "--json",
                                          url, url.replace("seller=", "me=")])
        self.assertEqual(json.loads(result)["mode"], "single")

if __name__ == "__main__":
    unittest.main()
