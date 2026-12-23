import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ip_check  # noqa: E402


class TestIpCheck(unittest.TestCase):
    def test_build_uspto_tm_query_exact_live(self):
        q = ip_check.build_uspto_tm_query(term="MagSafe", live_only=True, exact=True)
        self.assertEqual(q, 'CM:"MagSafe" AND LD:true')

    def test_build_uspto_tm_query_owner_only(self):
        q = ip_check.build_uspto_tm_query(term="", owner="Anker Innovations", live_only=True)
        self.assertEqual(q, 'ON:"Anker Innovations" AND LD:true')

    def test_build_uspto_tm_query_owner_person_flip_and_brand_variants(self):
        q_owner = ip_check.build_uspto_tm_query(term="", owner="Alice Smith", live_only=True)
        self.assertIn('ON:"Alice Smith"', q_owner)
        self.assertIn('ON:"Smith, Alice"', q_owner)

        q_brand = ip_check.build_uspto_tm_query(
            term="MR.BARWARE", live_only=True, exact=True, nice_class="21"
        )
        self.assertIn('CM:"MR.BARWARE"', q_brand)
        self.assertIn('CM:"MR BARWARE"', q_brand)
        self.assertIn('CM:"MRBARWARE"', q_brand)
        self.assertIn("IC:021", q_brand)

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
        self.assertIn("(phone.ti. AND stand.ti.)", q)
        self.assertIn('("Anker").as.', q)
        self.assertIn("S.kd.", q)
        self.assertNotIn("D$.pn.", q)
        self.assertIn("@pd>=20220101", q)

        q_util = ip_check.build_ppubs_query(query="bottle opener", patent_type="PATENT")
        self.assertTrue(q_util.endswith("NOT S.kd."))
        self.assertNotIn("AND NOT", q_util)

        q_broad = ip_check.build_ppubs_query(
            query="tennis racket bottle opener", patent_type="DESIGN", broad=True
        )
        self.assertIn('("tennis" AND "racket" AND "bottle" AND "opener")', q_broad)
        self.assertIn("S.kd.", q_broad)

    def test_normalize_patent_number(self):
        self.assertEqual(ip_check.normalize_patent_number("US D1158950 S"), "USD1158950S1")
        self.assertEqual(ip_check.normalize_patent_number("US-D984061-S"), "USD984061S1")
        self.assertEqual(ip_check.normalize_patent_number("D435713S"), "USD435713S1")
        self.assertEqual(ip_check.normalize_patent_number("US D435712 S"), "USD435712S")
        self.assertEqual(ip_check.normalize_patent_number("D967086S1"), "USD967086S1")
        self.assertEqual(ip_check.normalize_patent_number("US 10945414 B2"), "US10945414B2")

    def test_extract_candidate_trademark_terms_prioritizes_brands(self):
        listing = (
            "MR.BARWARE MagSafe Compatible Magnetic Phone Stand for iPhone 16 Pro Max, "
            "VELCRO Strap Adjustable Desk Holder with ANKER Style Base Tennis Bottle Opener"
        )
        terms = ip_check.extract_candidate_trademark_terms(listing, max_terms=6)
        self.assertIn("MR.BARWARE", terms)
        self.assertIn("MagSafe", terms)
        self.assertIn("VELCRO", terms)
        self.assertIn("ANKER", terms)
        self.assertNotIn("stand", [t.lower() for t in terms])
        self.assertNotIn("magnetic", [t.lower() for t in terms])
        self.assertNotIn("tennis", [t.lower() for t in terms])
        self.assertNotIn("bottle", [t.lower() for t in terms])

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
        self.assertIn("cnipa.gov.cn", links["cnipa_patent_search"])
        self.assertIn("baiten.cn", links["baiten_search"])

    def test_format_patents_markdown_cn_image_hint_and_pdf_link(self):
        cn_res = {
            "source": "Google Patents",
            "ok": True,
            "total": 1,
            "items": [
                {
                    "publication_number": "CN309138290S",
                    "title": "Pet Suit Bandana",
                    "assignee": "Test Pet Co",
                    "filing_date": "2024-07-03",
                    "grant_date": "2025-02-25",
                    "patent_url": "https://patents.google.com/patent/CN309138290S/en",
                    "thumbnail_url": "",
                    "pdf_url": "",
                }
            ],
        }
        md_cn = "\n".join(ip_check.format_patents_markdown(cn_res, heading="外观专利", as_table=True))
        self.assertIn("中国外观专利看图提示", md_cn)
        self.assertIn("pss-system.cponline.cnipa.gov.cn", md_cn)

        us_res = {
            "source": "Google Patents",
            "ok": True,
            "total": 1,
            "items": [
                {
                    "publication_number": "USD984061S1",
                    "title": "Dog bandana",
                    "assignee": "Test",
                    "filing_date": "2022-09-14",
                    "grant_date": "2023-04-18",
                    "patent_url": "https://patents.google.com/patent/USD984061S1/en",
                    "thumbnail_url": "",
                    "pdf_url": "https://patentimages.storage.googleapis.com/example.pdf",
                }
            ],
        }
        md_us = "\n".join(
            ip_check.format_patents_markdown(us_res, heading="外观专利", as_table=True, preview_images=2)
        )
        self.assertIn("[PDF](https://patentimages.storage.googleapis.com/example.pdf)", md_us)
        self.assertNotIn("中国外观专利看图提示", md_us)

    def test_parse_patent_page_media_and_inline_preview(self):
        html = (
            '<li itemprop="images">'
            '<img itemprop="thumbnail" src="https://patentimages.storage.googleapis.com/aa/bb/cc/thumb0.png">'
            '<meta itemprop="full" content="https://patentimages.storage.googleapis.com/11/22/33/full0.png">'
            '</li>'
            '<a href="https://patentimages.storage.googleapis.com/dd/ee/ff/USD1019011.pdf">PDF</a>'
        )
        parsed = ip_check.parse_patent_page_media(html)
        self.assertEqual(parsed["full_images"], ["https://patentimages.storage.googleapis.com/11/22/33/full0.png"])
        self.assertEqual(parsed["thumbnails"], ["https://patentimages.storage.googleapis.com/aa/bb/cc/thumb0.png"])
        self.assertEqual(parsed["pdf_url"], "https://patentimages.storage.googleapis.com/dd/ee/ff/USD1019011.pdf")
        self.assertTrue(ip_check.is_public_gp_image_url("https://patentimages.storage.googleapis.com/11/22/33/full0.png"))
        self.assertFalse(ip_check.is_public_gp_image_url("https://patentimages.storage.googleapis.com/USD1136406S1/USD1136406-D00000.png"))

        # Enrich skips 403/missing images and keeps valid public cover figures; renders clickable thumbnail next to patent ID
        orig_fetch = ip_check.fetch_patent_media
        try:
            def fake_fetch(url, timeout=3.5):
                if "USD1136406S1" in url:
                    return {"image_url": "", "thumbnail_url": "", "pdf_url": ""}
                return {
                    "image_url": "https://patentimages.storage.googleapis.com/11/22/33/full0.png",
                    "thumbnail_url": "https://patentimages.storage.googleapis.com/aa/bb/cc/thumb0.png",
                    "pdf_url": "https://patentimages.storage.googleapis.com/dd/ee/ff/USD1019011.pdf",
                }
            ip_check.fetch_patent_media = fake_fetch
            pat_res = {
                "source": "USPTO PPUBS",
                "ok": True,
                "total": 2,
                "items": [
                    {
                        "publication_number": "USD1136406S1",
                        "title": "New bandana",
                        "assignee": "-",
                        "filing_date": "2024-12-03",
                        "grant_date": "2026-07-21",
                        "patent_url": "https://patents.google.com/patent/USD1136406S1/en",
                    },
                    {
                        "publication_number": "USD1019011S1",
                        "title": "Pet bandana",
                        "assignee": "WAG LLC",
                        "filing_date": "2023-07-27",
                        "grant_date": "2024-03-19",
                        "patent_url": "https://patents.google.com/patent/USD1019011S1/en",
                    },
                ],
            }
            ip_check.enrich_patent_images(pat_res, max_previews=-1)
            self.assertEqual(pat_res["items"][0].get("image_url", ""), "")
            self.assertEqual(
                pat_res["items"][0].get("pdf_url"),
                "https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/D1136406",
            )
            self.assertEqual(
                pat_res["items"][1].get("image_url"),
                "https://patentimages.storage.googleapis.com/11/22/33/full0.png",
            )
            md = "\n".join(
                ip_check.format_patents_markdown(pat_res, heading="外观设计专利", as_table=True, preview_images=-1)
            )
            self.assertIn("| 专利号 | 外观图（点图放大） |", md)
            self.assertIn(
                "[官方PDF看图](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/D1136406)",
                md,
            )
            self.assertIn(
                "[![USD1019011S1](https://patentimages.storage.googleapis.com/aa/bb/cc/thumb0.png)](https://patentimages.storage.googleapis.com/11/22/33/full0.png)",
                md,
            )
            self.assertNotIn("![USD1136406S1", md)
        finally:
            ip_check.fetch_patent_media = orig_fetch

    def test_enrich_patent_images_circuit_breaker_on_429(self):
        orig_fetch = ip_check.fetch_patent_media
        calls = {"n": 0}
        try:
            def fake_429(url, timeout=6.0):
                calls["n"] += 1
                return {"image_url": "", "thumbnail_url": "", "pdf_url": "", "rate_limited": True}

            ip_check.fetch_patent_media = fake_429
            pat_res = {
                "source": "USPTO PPUBS",
                "ok": True,
                "total": 6,
                "items": [
                    {
                        "publication_number": f"USD98406{i}S1",
                        "title": f"Item {i}",
                        "assignee": "-",
                        "filing_date": "2023-01-01",
                        "grant_date": "2024-01-01",
                        "patent_url": f"https://patents.google.com/patent/USD98406{i}S1/en",
                    }
                    for i in range(6)
                ],
            }
            ip_check.enrich_patent_images(pat_res, max_previews=-1, max_workers=1)
            # Circuit breaker trips on the very first 429/503 instead of hammering remaining items
            self.assertEqual(calls["n"], 1)
            # Every US grant still gets the USPTO keyless official PDF fallback
            for i, it in enumerate(pat_res["items"]):
                self.assertEqual(
                    it.get("pdf_url"),
                    f"https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/D98406{i}",
                )
        finally:
            ip_check.fetch_patent_media = orig_fetch

    def test_reverse_lookup_preserves_design_images_and_trademark_status(self):
        owner = "Example Industrial Design Company Limited"
        design = {
            "publication_number": "USD1019011S1",
            "patent_url": "https://patents.google.com/patent/USD1019011S1/en",
            "assignee": owner,
        }
        utility = {"publication_number": "US12345678B2", "patent_url": design["patent_url"]}
        patents = {"ok": True, "items": [utility, design], "total": 2}
        media = {"thumbnail_url": "https://example.org/s.png", "image_url": "https://example.org/l.png"}
        with patch.object(ip_check, "fetch_patent_media", return_value=media) as fetch:
            ip_check.enrich_mixed_patent_images(patents, -1)
            fetch.assert_called_once()
        self.assertNotIn("thumbnail_url", utility)
        report = {
            "assignee_patents": patents,
            "trademarks": [{"ok": True, "term": "Example", "total": 1,
                            "items": [{"status": "NOTICE OF ALLOWANCE - ISSUED"}]}],
        }
        markdown = ip_check.format_markdown_report(report)
        self.assertIn("| `USD1019011S1` | [![USD1019011S1](https://example.org/s.png)](https://example.org/l.png)", markdown)
        pdf = ip_check.uspto_public_pdf_url("USD1019011S1")
        self.assertEqual(markdown.count(pdf), 1)
        design.pop("pdf_url", None)
        self.assertIn(f"[官方PDF看图]({pdf})", ip_check.format_markdown_report(report))
        self.assertIn(owner, markdown)
        self.assertIn("NOTICE OF ALLOWANCE - ISSUED", markdown)
        report["meta"] = {"preview_images": 0}
        self.assertNotIn("[![", ip_check.format_markdown_report(report))

    def test_design_table_without_any_images_keeps_pdf_and_missing_notice(self):
        results = {"ok": True, "items": [
            {"publication_number": "USD1019011S1"},
            {"publication_number": "CN123456789S"},
        ]}
        markdown = ip_check.format_markdown_report({"design_patents": results})
        self.assertIn("| `USD1019011S1` | [官方PDF看图](" + ip_check.uspto_public_pdf_url("USD1019011S1") + ")", markdown)
        self.assertIn("| `CN123456789S` | 待核图 |", markdown)
        self.assertIn("国知局", markdown)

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

        new_mold = ip_check.evaluate_marketplace_signals(
            listing_age_months=6, fba_sellers=5, shared_images=True
        )
        self.assertIn("中低风险", new_mold["level"])
        self.assertTrue(any("主图" in n for n in new_mold["notes"]))

        new_private = ip_check.evaluate_marketplace_signals(listing_age_months=5, fba_sellers=1)
        self.assertIn("高风险", new_private["level"])
        self.assertIn("私模", new_private["level"])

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
            "trademarks": [
                {"term": "Foo", "ok": True, "total": 0, "exact_match_count": 0, "items": []},
                {"term": "GenericWord", "ok": True, "total": 600, "exact_match_count": 0, "is_explicit": False, "items": []},
            ],
            "copyrights": {"ok": True, "total": 0, "items": []},
        }
        tier2, score2, _ = ip_check.compute_overall_risk(low_scan)
        self.assertEqual(tier2, "LOW")
        self.assertEqual(score2, 1)

    def test_patent_subcommand_accepts_product_alias(self):
        # Verify argparse accepts --product as alias for --query on patent subcommand
        import io
        from contextlib import redirect_stdout
        orig = ip_check.search_patents
        orig_enrich = ip_check.enrich_patent_images
        try:
            ip_check.search_patents = lambda **kw: {"ok": True, "captured_query": kw.get("query")}
            ip_check.enrich_patent_images = lambda pat_res, **kw: pat_res
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ip_check.main(["patent", "--product", "bottle opener", "--type", "DESIGN"])
            self.assertEqual(rc, 0)
            self.assertIn("bottle opener", buf.getvalue())
        finally:
            ip_check.search_patents = orig
            ip_check.enrich_patent_images = orig_enrich

    def test_load_batch_items_comma_list(self):
        items = ip_check.load_batch_items(products_arg="phone stand, garlic press", default_country="US")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["product"], "phone stand")
        self.assertEqual(items[1]["product"], "garlic press")

    def test_evaluate_marketplace_signals_ip_resemblance_overrides_public_mold(self):
        res_new = ip_check.evaluate_marketplace_signals(
            listing_age_months=3, fba_sellers=21, shared_images=True, ip_resemblance=True
        )
        self.assertIn("极高风险", res_new["level"])
        self.assertIn("去敏", res_new["level"])
        self.assertTrue(any("主图" in n for n in res_new["notes"]))

        res_old = ip_check.evaluate_marketplace_signals(
            listing_age_months=30, fba_sellers=12, ip_resemblance=True
        )
        self.assertIn("极高风险", res_old["level"])
        self.assertIn("衍生侵权", res_old["level"])

    def test_clean_and_rank_copyright_items_filters_blanks_and_ranks_va(self):
        raw = [
            {"registration_number": "B 281832", "class": "", "title": "", "claimants": [], "date": ""},
            {"registration_number": "B 301853", "class": "", "title": " ", "claimants": [], "date": ""},
            {
                "registration_number": "VA0002004673",
                "class": "VA",
                "title": "North East Coaster Set.",
                "claimants": ["Caffeinate Labs, Inc."],
                "date": "2016-02-12",
            },
            {
                "registration_number": "TX0009000001",
                "class": "TX",
                "title": "Squirrel Coaster Pattern Book",
                "claimants": ["Indie Studio"],
                "date": "2024-01-10",
            },
            {
                "registration_number": "VA0009000002",
                "class": "VA",
                "title": "Squirrel Coaster 3D Sculpture",
                "claimants": ["Indie Studio"],
                "date": "2025-05-01",
            },
        ]
        items, skipped = ip_check.clean_and_rank_copyright_items(raw, query="squirrel coaster", limit=5)
        self.assertEqual(skipped, 2)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["registration_number"], "VA0009000002")
        self.assertFalse(items[0]["partial_match"])
        self.assertEqual(items[1]["registration_number"], "TX0009000001")
        self.assertFalse(items[1]["partial_match"])
        self.assertEqual(items[2]["registration_number"], "VA0002004673")
        self.assertTrue(items[2]["partial_match"])

    def test_compute_overall_risk_ignores_partial_va_and_escalates_suspected_ip(self):
        partial_only_scan = {
            "marketplace_signal": ip_check.evaluate_marketplace_signals(36, 8),
            "design_patents": {"ok": True, "total": 0, "items": []},
            "trademarks": [],
            "copyrights": {
                "ok": True,
                "total": 15,
                "items": [{"registration_number": "VA1", "class": "VA", "partial_match": True}],
            },
        }
        tier, score, _ = ip_check.compute_overall_risk(partial_only_scan)
        self.assertEqual(tier, "LOW")
        self.assertEqual(score, 1)

        ip_hit_scan = {
            "marketplace_signal": ip_check.evaluate_marketplace_signals(36, 8),
            "design_patents": {"ok": True, "total": 0, "items": []},
            "trademarks": [],
            "copyrights": {"ok": True, "total": 0, "items": []},
            "suspected_ip_copyrights": {
                "ok": True,
                "total": 90,
                "items": [{"registration_number": "VA0002477791", "class": "VA"}],
            },
            "suspected_ip_trademarks": [
                {"term": "ICE AGE", "ok": True, "total": 20, "exact_match_count": 10, "items": []}
            ],
        }
        tier_ip, score_ip, reason_ip = ip_check.compute_overall_risk(ip_hit_scan)
        self.assertEqual(tier_ip, "HIGH")
        self.assertEqual(score_ip, 3)
        self.assertIn("疑似IP版权", reason_ip)
        self.assertIn("疑似IP商标", reason_ip)

    def test_subcommands_format_markdown(self):
        import io
        from contextlib import redirect_stdout

        orig_tm_root = ip_check.discover_uspto_tm_root
        orig_tm = ip_check.search_uspto_trademarks
        orig_pat = ip_check.search_patents
        orig_enrich = ip_check.enrich_patent_images
        orig_cr = ip_check.search_us_copyright
        try:
            ip_check.enrich_patent_images = lambda pat_res, **kw: pat_res
            ip_check.discover_uspto_tm_root = lambda: "https://tmsearch.uspto.gov/prod/"
            ip_check.search_uspto_trademarks = lambda **kw: {
                "source": "USPTO Trademark Search",
                "ok": True,
                "total": 1,
                "exact_match_count": 1,
                "items": [
                    {
                        "wordmark": "ICE AGE",
                        "classes": ["IC 021"],
                        "owners": ["Twentieth Century Fox"],
                        "serial_number": "85342741",
                        "tsdr_url": "https://tsdr.uspto.gov/#caseNumber=85342741",
                    }
                ],
                "dead_items": [],
            }
            ip_check.search_patents = lambda **kw: {
                "source": "USPTO PPUBS",
                "ok": True,
                "total": 1,
                "items": [
                    {
                        "publication_number": "USD999999S1",
                        "title": "Coaster",
                        "assignee": "Test LLC",
                        "filing_date": "2024-01-01",
                        "grant_date": "2025-01-01",
                        "patent_url": "https://patents.google.com/patent/USD999999S1/en",
                        "thumbnail_url": "",
                    }
                ],
            }
            ip_check.search_us_copyright = lambda query, limit=10: {
                "source": "US Copyright Office",
                "query": query,
                "ok": True,
                "total": 2,
                "filtered_blank": 1,
                "items": [
                    {
                        "registration_number": "VA0001401084",
                        "class": "VA",
                        "title": "Ice age 2--scrat",
                        "claimants": ["Twentieth Century Fox"],
                        "date": "2007-03-09",
                        "record_url": "https://publicrecords.copyright.gov/detailed-record/VA0001401084",
                        "partial_match": False,
                    }
                ],
            }

            buf_tm = io.StringIO()
            with redirect_stdout(buf_tm):
                self.assertEqual(ip_check.main(["trademark", "--term", "Ice Age", "--format", "markdown"]), 0)
            out_tm = buf_tm.getvalue()
            self.assertIn("### 美国商标实时核查", out_tm)
            self.assertIn("| `Ice Age` |", out_tm)
            self.assertNotIn('"serial_number":', out_tm)

            buf_pat = io.StringIO()
            with redirect_stdout(buf_pat):
                self.assertEqual(ip_check.main(["patent", "--query", "coaster", "--format", "markdown"]), 0)
            out_pat = buf_pat.getvalue()
            self.assertIn("### 专利检索", out_pat)
            self.assertIn("`USD999999S1`", out_pat)

            buf_cr = io.StringIO()
            with redirect_stdout(buf_cr):
                self.assertEqual(ip_check.main(["copyright", "--query", "Scrat", "--format", "markdown"]), 0)
            out_cr = buf_cr.getvalue()
            self.assertIn("### 美国版权局检索", out_cr)
            self.assertIn("VA0001401084", out_cr)
            self.assertIn("已过滤 1 条空壳旧记录", out_cr)
        finally:
            ip_check.discover_uspto_tm_root = orig_tm_root
            ip_check.search_uspto_trademarks = orig_tm
            ip_check.search_patents = orig_pat
            ip_check.enrich_patent_images = orig_enrich
            ip_check.search_us_copyright = orig_cr

    def test_search_patents_prefer_ppubs_and_single_flight_probe(self):
        ip_check.reset_runtime_caches()
        calls = {"gp": 0, "ppubs": 0}
        orig_gp = ip_check.search_google_patents
        orig_pp = ip_check.search_uspto_ppubs
        orig_http = ip_check.http_request
        try:
            def fake_gp(**kw):
                calls["gp"] += 1
                return {"ok": True, "source": "Google Patents", "total": 0, "items": []}

            def fake_pp(**kw):
                calls["ppubs"] += 1
                return {"ok": True, "source": "USPTO PPUBS", "total": 1, "items": []}

            ip_check.search_google_patents = fake_gp
            ip_check.search_uspto_ppubs = fake_pp
            res = ip_check.search_patents(query="coaster", country="US", prefer_ppubs=True)
            self.assertEqual(res["source"], "USPTO PPUBS")
            self.assertEqual(calls["ppubs"], 1)
            self.assertEqual(calls["gp"], 0)

            # Verify single-flight probe skips subsequent GP HTTP calls after a 503
            ip_check.search_google_patents = orig_gp
            http_calls = {"n": 0}

            def fake_503(*a, **kw):
                http_calls["n"] += 1
                return 503, "", "HTTP 503: Service Unavailable"

            ip_check.http_request = fake_503
            ip_check.reset_runtime_caches()
            r1 = ip_check.search_google_patents(query="q1")
            r2 = ip_check.search_google_patents(query="q2")
            self.assertFalse(r1["ok"])
            self.assertFalse(r2["ok"])
            self.assertEqual(http_calls["n"], 1)
            self.assertIn("rate-limited", r2["error"])
        finally:
            ip_check.search_google_patents = orig_gp
            ip_check.search_uspto_ppubs = orig_pp
            ip_check.http_request = orig_http
            ip_check.reset_runtime_caches()

    def test_build_verification_links_and_report_with_suspected_ip(self):
        links = ip_check.build_verification_links(
            "squirrel coaster", brand=None, country="US", suspected_ip=["Scrat", "Ice Age"]
        )
        self.assertIn("dockets.justia.com", links["justia_dockets"])
        self.assertIn("Scrat", links["justia_dockets"])
        self.assertIn("sellerdefense.cn", links["sellerdefense_search"])
        self.assertIn("Scrat", links["us_copyright_ip_portal"])

        sample = {
            "meta": {
                "product": "squirrel coaster",
                "country": "US",
                "suspected_ip": ["Scrat", "Ice Age"],
            },
            "marketplace_signal": ip_check.evaluate_marketplace_signals(
                listing_age_months=3, fba_sellers=11, ip_resemblance=True
            ),
            "design_patents": {"ok": True, "source": "USPTO PPUBS", "total": 0, "items": []},
            "trademarks": [],
            "copyrights": {"ok": True, "total": 0, "filtered_blank": 0, "items": []},
            "suspected_ip_copyrights": {
                "ok": True,
                "total": 66,
                "filtered_blank": 5,
                "items": [
                    {
                        "registration_number": "VA0001401084",
                        "class": "VA",
                        "title": "Ice age 2--scrat",
                        "claimants": ["Twentieth Century Fox"],
                        "date": "2007-03-09",
                        "record_url": "https://publicrecords.copyright.gov/detailed-record/VA0001401084",
                        "partial_match": False,
                        "matched_query": "Scrat",
                    }
                ],
            },
            "suspected_ip_trademarks": [
                {
                    "term": "Ice Age",
                    "ok": True,
                    "total": 20,
                    "exact_match_count": 10,
                    "items": [
                        {
                            "wordmark": "ICE AGE",
                            "classes": ["IC 021"],
                            "owners": ["Twentieth Century Fox"],
                            "serial_number": "85342741",
                            "tsdr_url": "https://tsdr.uspto.gov/#caseNumber=85342741",
                        }
                    ],
                    "dead_items": [],
                }
            ],
            "verification_links": links,
        }
        md = ip_check.format_markdown_report(sample)
        self.assertIn("已追加疑似关联 IP 核查", md)
        self.assertIn("5b. 疑似关联 IP 版权登记核查", md)
        self.assertIn("5c. 疑似关联 IP 全类目商标核查", md)
        self.assertIn("Justia 联邦卷宗", md)
        self.assertIn("SellerDefense TRO库", md)
        self.assertIn("抽象词", md)

    def test_detect_visual_ip_category_high_signal_only(self):
        self.assertEqual(
            ip_check.detect_visual_ip_category("lizard coaster", "Crochet 3D Handmade Animal Cup Mat"),
            ["coaster", "crochet"],
        )
        self.assertIn("plush", ip_check.detect_visual_ip_category("cute plush doll"))
        # Broad/generic words must NOT false-trigger
        self.assertEqual(ip_check.detect_visual_ip_category("3d printer nozzle"), [])
        self.assertEqual(ip_check.detect_visual_ip_category("dog paw cleaner"), [])
        self.assertEqual(ip_check.detect_visual_ip_category("magnetic phone stand"), [])

    def test_evaluate_marketplace_signals_visual_guardrail(self):
        # Without --visual-checked on a coaster, refuse silent downgrade to 中低风险/较低风险
        guarded_new = ip_check.evaluate_marketplace_signals(
            listing_age_months=2,
            fba_sellers=21,
            shared_images=True,
            visual_ip_category_hits=["coaster", "crochet"],
            visual_checked=False,
        )
        self.assertIn("中等风险", guarded_new["level"])
        self.assertIn("须看主图排除隐藏 IP", guarded_new["level"])
        self.assertTrue(any("coaster" in n for n in guarded_new["notes"]))

        guarded_old = ip_check.evaluate_marketplace_signals(
            listing_age_months=36,
            fba_sellers=8,
            visual_ip_category_hits=["plush"],
            visual_checked=False,
        )
        self.assertIn("中等风险", guarded_old["level"])
        self.assertIn("须看主图排除隐藏 IP", guarded_old["level"])

        # With --visual-checked=True, normal public-mold downgrade is restored
        released = ip_check.evaluate_marketplace_signals(
            listing_age_months=2,
            fba_sellers=21,
            shared_images=True,
            visual_ip_category_hits=["coaster", "crochet"],
            visual_checked=True,
        )
        self.assertIn("中低风险", released["level"])

        # High-risk signals are never weakened by the guardrail
        still_high = ip_check.evaluate_marketplace_signals(
            listing_age_months=30,
            fba_sellers=1,
            visual_ip_category_hits=["coaster"],
            visual_checked=False,
        )
        self.assertIn("极高风险", still_high["level"])

    def test_build_uspto_tm_query_goods_filter(self):
        q1 = ip_check.build_uspto_tm_query(term="XOXO", live_only=True, goods="balloon")
        self.assertEqual(q1, 'CM:"XOXO" AND GS:balloon* AND LD:true')
        q2 = ip_check.build_uspto_tm_query(term="XOXO", live_only=False, goods="party decoration")
        self.assertEqual(q2, 'CM:"XOXO" AND GS:"party decoration"')

    def test_search_uspto_trademarks_refetch_exact_multiclass_and_exact_only(self):
        import json

        calls = []

        def fake_http(url, method="GET", headers=None, body=None, timeout=20):
            payload = json.loads(body.decode("utf-8"))
            size = payload["size"]
            calls.append(size)
            # First call returns 2 compound hits with total=60; refetch returns exact multi-class hit
            if size == 50:
                hits = [
                    {
                        "id": "10000001",
                        "source": {
                            "wordmark": "MY XOXO",
                            "alive": True,
                            "statusDescription": "REGISTERED",
                            "ownerName": ["Comp A"],
                            "internationalClass": ["IC 028"],
                            "goodsAndServices": ["IC 028: Plush toys."],
                        },
                    }
                ]
            else:
                hits = [
                    {
                        "id": "10000001",
                        "source": {
                            "wordmark": "MY XOXO",
                            "alive": True,
                            "statusDescription": "REGISTERED",
                            "ownerName": ["Comp A"],
                            "internationalClass": ["IC 028"],
                            "goodsAndServices": ["IC 028: Plush toys."],
                        },
                    },
                    {
                        "id": "78947585",
                        "source": {
                            "wordmark": "XOXO",
                            "alive": True,
                            "statusDescription": "REGISTERED AND RENEWED",
                            "ownerName": ["Global Brand Holdings, LLC"],
                            "internationalClass": ["IC 025", "IC 026"],
                            "filedDate": "2006-08-08T00:00:00Z",
                            "registrationDate": "2008-06-24T00:00:00Z",
                            "goodsAndServices": [
                                "IC 025: dresses, headbands.",
                                "IC 026: hair accessories and hair ornaments.",
                            ],
                        },
                    },
                    {
                        "id": "99274377",
                        "source": {
                            "wordmark": "XOXO",
                            "alive": True,
                            "statusDescription": "NOTICE OF ALLOWANCE - ISSUED",
                            "ownerName": ["Global Brand Holdings, LLC"],
                            "internationalClass": ["IC 018"],
                            "filedDate": "2025-07-09T00:00:00Z",
                            "goodsAndServices": ["IC 018: Pet clothing; Pet leashes."],
                        },
                    },
                ]
            return 200, json.dumps({"hits": {"totalValue": 60, "hits": hits}}), None

        with patch.object(ip_check, "http_request", side_effect=fake_http):
            res = ip_check.search_uspto_trademarks(
                term="XOXO",
                nice_class="26",
                exact_only=True,
                limit=1,
                service_root="https://tmsearch.uspto.gov/prod/",
            )

        self.assertEqual(calls, [50, 60])
        self.assertTrue(res["ok"])
        self.assertEqual(res["total"], 60)
        self.assertEqual(res["exact_match_count"], 2)
        self.assertTrue(res["exact_match_count_is_sample"])
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["serial_number"], "78947585")
        self.assertIn("IC 026", res["items"][0]["goods_services"])
        self.assertEqual(len(res["items"][0]["goods_services_all"]), 2)
        self.assertEqual(len(res["exact_items"]), 2)

        res["term"] = "XOXO"
        md = "\n".join(ip_check.format_trademarks_markdown([res], detail_items=True))
        self.assertIn("全部精确词标明细（展示 2 / 2 条", md)
        self.assertIn("仅抽样前 3 条", md)
        self.assertIn("IC 026: hair accessories and hair ornaments.", md)
        self.assertIn("⚠️ 已核准待下证 (NOA)", md)
        self.assertIn("申 2006-08-08 / 注 2008-06-24", md)


if __name__ == "__main__":
    unittest.main()
