import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ip_check  # noqa: E402


class TestIpCheck(unittest.TestCase):
    def test_build_uspto_tm_query_exact_live(self):
        q = ip_check.build_uspto_tm_query(term="MagSafe", live_only=True, exact=True)
        self.assertEqual(q, 'CM:"MagSafe" AND LD:true')

    def test_build_uspto_tm_query_owner_only(self):
        q = ip_check.build_uspto_tm_query(term="", owner="Anker Innovations", live_only=True)
        self.assertEqual(q, 'ON:"Anker Innovations" AND LD:true')

    def test_build_google_patents_query(self):
        qs = ip_check.build_google_patents_query(
            query="magnetic phone stand",
            country="US",
            patent_type="DESIGN",
            after_year=2021,
            limit=5,
        )
        self.assertIn("q=(magnetic+phone+stand)", qs)
        self.assertIn("country=US", qs)
        self.assertIn("type=DESIGN", qs)
        self.assertIn("after=priority:20210101", qs)
        self.assertIn("num=5", qs)

    def test_build_ppubs_query(self):
        q = ip_check.build_ppubs_query(
            query="phone stand",
            patent_type="DESIGN",
            assignee="Anker",
            after_year=2022,
        )
        self.assertIn('("phone stand").ti.', q)
        self.assertIn('("Anker").as.', q)
        self.assertIn("D$.pn.", q)
        self.assertIn("@pd>=20220101", q)

    def test_extract_candidate_trademark_terms_prioritizes_brands(self):
        listing = (
            "MagSafe Compatible Magnetic Phone Stand for iPhone 16 Pro Max, "
            "VELCRO Strap Adjustable Desk Holder with ANKER Style Base"
        )
        terms = ip_check.extract_candidate_trademark_terms(listing, max_terms=6)
        self.assertIn("MagSafe", terms)
        self.assertIn("VELCRO", terms)
        self.assertIn("ANKER", terms)
        self.assertNotIn("stand", [t.lower() for t in terms])
        self.assertNotIn("magnetic", [t.lower() for t in terms])

    def test_strip_html(self):
        self.assertEqual(
            ip_check.strip_html("Mobile <b>phone stand</b> &amp; holder"),
            "Mobile phone stand & holder",
        )

    def test_build_verification_links(self):
        links = ip_check.build_verification_links("magnetic phone stand", brand="MagSafe", country="US")
        self.assertTrue(links["google_patents_design"].startswith("https://patents.google.com/?"))
        self.assertIn("MagSafe", links["wipo_brand_db"])
        self.assertIn("euipo.europa.eu", links["euipo_esearch_image"])

    def test_format_markdown_report_handles_empty_gracefully(self):
        sample = {
            "meta": {"product": "test gadget", "country": "US"},
            "marketplace_signal": ip_check.evaluate_marketplace_signals(
                listing_age_months=30, fba_sellers=1
            ),
            "design_patents": {"ok": True, "total": 0, "items": []},
            "utility_patents": {"ok": True, "total": 0, "items": []},
            "trademarks": [{"term": "TestBrand", "ok": True, "total": 0, "items": []}],
            "copyrights": {"ok": True, "total": 0, "items": []},
            "verification_links": ip_check.build_verification_links("test gadget", country="US"),
        }
        md = ip_check.format_markdown_report(sample)
        self.assertIn("零成本 IP 侵权初筛结果", md)
        self.assertIn("极高风险", md)
        self.assertIn("TestBrand", md)
        self.assertIn("审查盲区期", md)

    def test_evaluate_marketplace_signals_matrix(self):
        low = ip_check.evaluate_marketplace_signals(listing_age_months=36, fba_sellers=8)
        self.assertIn("较低风险", low["level"])

        monopoly = ip_check.evaluate_marketplace_signals(listing_age_months=30, fba_sellers=1)
        self.assertIn("极高风险", monopoly["level"])

        blind_spot = ip_check.evaluate_marketplace_signals(listing_age_months=6, fba_sellers=3)
        self.assertIn("审查盲区期", blind_spot["level"])

        zombie = ip_check.evaluate_marketplace_signals(
            listing_age_months=48, fba_sellers=6, zombie_suspected=True
        )
        self.assertIn("时间信号失效", zombie["level"])

    def test_merge_patent_results_deduplicates(self):
        r1 = {
            "source": "USPTO PPUBS",
            "query": "q1",
            "ok": True,
            "error": None,
            "total": 2,
            "items": [
                {"publication_number": "USD967086S1", "title": "Phone stand"},
                {"publication_number": "USD999001S1", "title": "Mobile holder"},
            ],
        }
        r2 = {
            "source": "USPTO PPUBS",
            "query": "q2",
            "ok": True,
            "error": None,
            "total": 1,
            "items": [
                {"publication_number": "USD967086S1", "title": "Phone stand"},
                {"publication_number": "USD999002S1", "title": "Device cradle"},
            ],
        }
        merged = ip_check.merge_patent_results([r1, r2], limit=5)
        self.assertTrue(merged["ok"])
        self.assertEqual(len(merged["items"]), 3)
        self.assertEqual(
            [i["publication_number"] for i in merged["items"]],
            ["USD967086S1", "USD999001S1", "USD999002S1"],
        )

    def test_compute_overall_risk_tiers(self):
        high_scan = {
            "marketplace_signal": ip_check.evaluate_marketplace_signals(30, 1),
            "design_patents": {"ok": True, "total": 0, "items": []},
            "trademarks": [],
            "copyrights": {"ok": True, "total": 0, "items": []},
        }
        tier, score, _ = ip_check.compute_overall_risk(high_scan)
        self.assertEqual(tier, "HIGH")
        self.assertEqual(score, 3)

        low_scan = {
            "marketplace_signal": ip_check.evaluate_marketplace_signals(36, 8),
            "design_patents": {"ok": True, "total": 0, "items": []},
            "trademarks": [{"term": "Foo", "ok": True, "total": 0, "items": []}],
            "copyrights": {"ok": True, "total": 0, "items": []},
        }
        tier2, score2, _ = ip_check.compute_overall_risk(low_scan)
        self.assertEqual(tier2, "LOW")
        self.assertEqual(score2, 1)

    def test_load_batch_items_comma_list(self):
        items = ip_check.load_batch_items(products_arg="phone stand, garlic press", default_country="US")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["product"], "phone stand")
        self.assertEqual(items[1]["product"], "garlic press")


if __name__ == "__main__":
    unittest.main()
