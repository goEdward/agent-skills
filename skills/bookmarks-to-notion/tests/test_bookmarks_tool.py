#!/usr/bin/env python3
"""Unit tests for bookmarks_tool.py (uses synthetic placeholder URLs only)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "bookmarks_tool.py"
sys.path.insert(0, str(SCRIPT_PATH.parent))

import bookmarks_tool  # noqa: E402


class TestCacheLock(unittest.TestCase):
    def test_stale_prune_conflicts_and_incomplete_rows(self):
        cache = {"databases": {}}
        card = {"page_url": "https://example.com/card", "last_edited": "a", "links": []}
        bookmarks_tool.cache_update(cache, "db", [card])
        revision = bookmarks_tool.cache_diff(cache, "db", [])["base_revision"]
        updated = dict(card, last_edited="b")
        out = bookmarks_tool.cache_diff(cache, "db", [updated, card])
        self.assertEqual((out["stale_count"], out["unchanged_count"]), (1, 0))
        bookmarks_tool.cache_update(cache, "db", [updated], base_revision=revision)
        with self.assertRaises(ValueError):
            bookmarks_tool.cache_update(cache, "db", [], [card["page_url"]], revision)
        with self.assertRaises(ValueError):
            bookmarks_tool.cache_diff(cache, "db", [{}])
        self.assertEqual(bookmarks_tool.cache_diff(cache, "db", [updated])["unchanged_count"], 1)

    def test_only_damaged_cards_require_refresh_and_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cache"
            cards = {"ok": {"last_edited": "a", "links": []}, "broken": None}
            path.write_text(json.dumps({"databases": {"db": {"cards": cards}}}), encoding="utf-8")
            warnings = []
            cache = bookmarks_tool.load_sync_cache(path, warnings=warnings)
            self.assertTrue(warnings)
            rows = [{"page_url": key, "last_edited": "a"} for key in cards]
            result = bookmarks_tool.cache_diff(cache, "db", rows)
            self.assertEqual((result["unchanged_count"], result["stale_count"]), (1, 1))
            with self.assertRaises(ValueError):
                bookmarks_tool.load_sync_cache(path)

    def test_url_boundaries_and_conflicting_incoming(self):
        us = "https://www.amazon.com/dp/B000000001?th=1%26tracking%3D2"
        de = "https://www.amazon.de/Küchen/dp/B000000002"
        rows = bookmarks_tool.parse_url_inputs(us.split() + [de], only_products=True)
        self.assertEqual(rows, bookmarks_tool.parse_url_inputs([us + ";" + de], only_products=True))
        self.assertEqual(len(rows), 2)
        self.assertNotIn("tracking", rows[0]["clean_url"])
        with self.assertRaises(ValueError):
            bookmarks_tool.incoming_identity(dict(raw_url=us, clean_url=de))

    def test_bad_cache_never_looks_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cache"
            for raw in ('{', '{"version":3,"databases":{}}', '{"databases":{"db":{"cards":[]}}}'):
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(ValueError):
                    bookmarks_tool.load_sync_cache(path)
                self.assertEqual(path.read_text(encoding="utf-8"), raw)

    def test_concurrent_process_updates(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.json"

            def write(i):
                payload = {"database_id": "demo", "cards": [{"page_url": str(i), "links": []}]}
                subprocess.run([sys.executable, str(SCRIPT_PATH), "cache-update", "--cache-file", str(path)],
                               input=json.dumps(payload), text=True, capture_output=True, check=True, timeout=20)

            with ThreadPoolExecutor(max_workers=6) as pool:
                list(pool.map(write, range(12)))
            cards = bookmarks_tool.load_sync_cache(path)["databases"]["demo"]["cards"]
            self.assertEqual(set(cards), set(map(str, range(12))))


class TestCardCandidates(unittest.TestCase):
    def test_priority_order_and_style_review_are_per_distinct_product(self):
        incoming = [
            {"name": "座套", "url": "https://amazon.com/dp/B0EXAMPLE1"},
            {"name": "坐垫", "url": "https://amazon.com/dp/B0EXAMPLE2"},
            {"name": "【重点】座套", "url": "https://amazon.com/dp/B0EXAMPLE3"},
            {"name": "座套", "url": "https://amazon.com/dp/B0EXAMPLE3?th=1", "note": "优先"},
            {"name": "座套", "url": "https://detail.1688.com/offer/123456789012.html", "note": "优先"},
        ]
        groups = bookmarks_tool.check_links(incoming, [])
        cards = bookmarks_tool.card_candidates(groups)
        self.assertEqual([card["members"] for card in cards], [[2, 3, 0], [1]])
        self.assertEqual(cards[0]["priority_members"], [2, 3])
        self.assertNotIn("compare_styles", cards[0])
        incoming.append({"name": "座套，优先款", "url": "https://amazon.com/dp/B0EXAMPLE4"})
        cards = bookmarks_tool.card_candidates(bookmarks_tool.check_links(incoming, []))
        self.assertEqual(cards[0]["compare_styles"], [2, 4])
        self.assertEqual(cards[0]["members"], [2, 3, 4, 0])

    def test_priority_context_and_conflicting_notes(self):
        inputs = [
            "优先观望", "都是优先找的新款", "这款数据最好", "不优先", "非重点",
            "优先，仅参考", "优先", "重点", "主推", "这款优先",
        ]
        incoming = [
            {"name": "座套", "url": f"https://amazon.com/dp/B0000000{i:02d}", "note": note}
            for i, note in enumerate(inputs)
        ]
        incoming.append(dict(incoming[6], note="不上这款"))
        cards = bookmarks_tool.card_candidates(bookmarks_tool.check_links(incoming, []))
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["priority_members"], [7, 8, 9])
        self.assertEqual(cards[0]["members"], [7, 8, 9, 0, 1, 2, 3, 4, 5, 6])

    def test_plan_preserves_notes_and_links_suppliers_after_exact_matching(self):
        incoming = [
            {"name": "推车 防雨罩", "url": "https://detail.1688.com/offer/123456789012.html"},
            {"name": "推车　防雨罩，都是优先找的新款", "url": "https://amazon.com/dp/B0EXAMPLE1"},
            {"name": "推车 防雨罩，这款数据最好", "url": "https://amazon.com/dp/B0EXAMPLE2"},
            {"name": "推车 防雨罩，评分差，参考款式", "url": "https://amazon.com/dp/B0EXAMPLE3"},
            {"name": "推车 防雨罩", "url": "https://amazon.com/dp/B0EXAMPLE4", "note": "单独建卡"},
            {"name": "推车 非防雨罩", "url": "https://amazon.com/dp/B0EXAMPLE5"},
            {"name": "推车 防雨罩", "url": "https://amazon.com/dp/B0EXAMPLE6"},
            {"name": "推车 防雨罩，优先观望", "url": "https://amazon.com/dp/B0EXAMPLE2?th=1"},
        ]
        existing = [{"url": incoming[6]["url"], "page_url": "https://example.com/old"}]
        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "check-links", "--plan"],
            input=json.dumps({"incoming": incoming, "existing": existing}, ensure_ascii=False).encode(),
            capture_output=True, check=True,
        )
        plan = json.loads(result.stdout)
        self.assertEqual(plan["groups"], bookmarks_tool.check_links(incoming, existing))
        self.assertEqual([card["members"] for card in plan["candidates"]], [[0, 1, 2, 3], [4], [5]])
        self.assertEqual(plan["candidates"][1]["reason"], "separate")
        self.assertEqual(plan["groups"][2]["inputs"], [incoming[2], incoming[7]])
        self.assertEqual(plan["amazon"]["amazon.com"], [
            {"index": i, "asin": f"B0EXAMPLE{i}"} for i in range(1, 6)
        ])

    def test_plan_read_order_is_scoped_and_does_not_change_input_order(self):
        incoming = [
            {"name": "座套", "url": "https://amazon.com/dp/B0EXAMPLE1"},
            {"name": "座套", "url": "https://amazon.de/dp/B0EXAMPLE1"},
            {"name": "座套", "url": "https://amazon.com/dp/B0EXAMPLE2", "note": "重点"},
            {"name": "未知", "url": "https://example.com/item"},
        ]
        result = subprocess.check_output(
            [sys.executable, str(SCRIPT_PATH), "check-links", "--plan"],
            input=json.dumps({"incoming": incoming, "existing": []}).encode(),
        )
        plan = json.loads(result)
        self.assertEqual([row["index"] for row in plan["amazon"]["amazon.com"]], [2, 0])
        self.assertEqual(plan["amazon"]["amazon.de"], [{"index": 1, "asin": "B0EXAMPLE1"}])
        self.assertEqual([group["inputs"][0] for group in plan["groups"]], incoming)

    def test_ambiguous_suppliers_and_conflicting_labels_stay_unassigned(self):
        incoming = [
            {"url": "https://amazon.com/dp/B0EXAMPLE1", "name": "折叠椅"},
            {"url": "https://amazon.de/dp/B0EXAMPLE1", "name": "折叠椅"},
            {"url": "https://detail.1688.com/offer/123456789012.html", "name": "折叠椅"},
            {"url": "https://amazon.com/dp/B0EXAMPLE2", "name": "折叠椅"},
            {"url": "https://amazon.com/dp/B0EXAMPLE2", "name": "收纳袋"},
            {"url": "https://amazon.com/dp/B0EXAMPLE3"},
            {"url": "https://amazon.com/dp/B0EXAMPLE4"},
        ]
        cards = bookmarks_tool.card_candidates(bookmarks_tool.check_links(incoming, []))
        self.assertEqual([card["members"] for card in cards], [[i] for i in range(6)])
        self.assertEqual(cards[2]["reason"], "review_supply")
        self.assertTrue(all(card["reason"] == "review" for card in cards[3:]))


class TestTabScope(unittest.TestCase):
    def test_no_window_scan_without_scope(self):
        from unittest.mock import patch
        args = bookmarks_tool.build_parser().parse_args(["list-tabs", "--only-products"])
        with patch.object(sys, "platform", "darwin"), patch.object(bookmarks_tool, "read_macos_browser_tabs") as scan:
            with self.assertRaisesRegex(ValueError, "Profile"):
                args.func(args)
            scan.assert_not_called()


def sample_bookmarks() -> dict:
    return {
        "checksum": "",
        "roots": {
            "bookmark_bar": {
                "id": "1",
                "name": "Bookmarks Bar",
                "type": "folder",
                "children": [
                    {
                        "id": "10",
                        "name": "选品合集",
                        "type": "folder",
                        "children": [
                            {
                                "id": "11",
                                "name": "准备上",
                                "type": "folder",
                                "children": [
                                    {
                                        "id": "101",
                                        "name": "桌旗竞品",
                                        "type": "url",
                                        "url": "https://www.amazon.com/Sample-Item/dp/B0EXAMPLE1/ref=sr_1_1?dib=abc&keywords=test&th=1",
                                    },
                                    {
                                        "id": "102",
                                        "name": "1688桌旗",
                                        "type": "url",
                                        "url": "https://detail.1688.com/offer/123456789012.html?spm=a2615.test",
                                    },
                                    {
                                        "id": "103",
                                        "name": "普通参考页",
                                        "type": "url",
                                        "url": "https://example.com/item?id=42",
                                    },
                                ],
                            },
                            {
                                "id": "12",
                                "name": "已同步到 notion",
                                "type": "folder",
                                "children": [],
                            },
                        ],
                    }
                ],
            },
            "other": {"id": "2", "name": "Other Bookmarks", "type": "folder", "children": []},
            "synced": {"id": "3", "name": "Mobile Bookmarks", "type": "folder", "children": []},
        },
        "version": 1,
    }


class TestBookmarksTool(unittest.TestCase):
    def test_marketplace_routing(self):
        items = bookmarks_tool.parse_url_inputs([
            f"https://{host}/dp/B0EXAMPLE1"
            for host in ("www.amazon.de", "amazon.com", "amazon.de.example.org")
        ], dedupe=True)
        self.assertEqual([item["marketplace"] for item in items], ["amazon.de", "amazon.com", None])

    def test_clean_product_url(self) -> None:
        amz = bookmarks_tool.clean_product_url(
            "https://www.amazon.com/Some-Title/dp/B0EXAMPLE1/ref=sr_1_2?qid=123&th=1&psc=1"
        )
        self.assertEqual(amz["platform"], "amazon")
        self.assertEqual(amz["asin"], "B0EXAMPLE1")
        self.assertEqual(amz["clean_url"], "https://www.amazon.com/dp/B0EXAMPLE1?th=1&psc=1")

        c1688 = bookmarks_tool.clean_product_url(
            "https://detail.1688.com/offer/987654321098.html?spm=abc"
        )
        self.assertEqual(c1688["platform"], "1688")
        self.assertEqual(c1688["offer_id"], "987654321098")
        self.assertEqual(c1688["clean_url"], "https://detail.1688.com/offer/987654321098.html")

        other = bookmarks_tool.clean_product_url("https://example.com/page")
        self.assertEqual(other["platform"], "other")
        self.assertEqual(other["clean_url"], "https://example.com/page")

    def test_export_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bm_path = Path(tmpdir) / "Bookmarks"
            bm_path.write_text(json.dumps(sample_bookmarks(), ensure_ascii=False), encoding="utf-8")

            export_proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_PATH),
                    "export",
                    "--bookmarks-file",
                    str(bm_path),
                    "--folder",
                    "选品合集/准备上",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            exported = json.loads(export_proc.stdout)
            self.assertEqual(exported["count"], 3)
            self.assertEqual(exported["items"][0]["clean_url"], "https://www.amazon.com/dp/B0EXAMPLE1?th=1")
            self.assertEqual(exported["items"][1]["clean_url"], "https://detail.1688.com/offer/123456789012.html")

    def test_parse_urls_and_tab_filter(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                "parse-urls",
                "--only-products",
                "--dedupe",
                "竞品1: https://www.amazon.com/Foo/dp/B0EXAMPLE1/ref=sr_1_1?th=1，同款重复 https://www.amazon.com/dp/B0EXAMPLE1?th=1",
                "1688货源 https://detail.1688.com/offer/123456789012.html?spm=test",
                "无关页面 https://example.com/news",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        parsed = json.loads(proc.stdout)
        self.assertEqual(parsed["count"], 2)
        self.assertEqual(parsed["items"][0]["clean_url"], "https://www.amazon.com/dp/B0EXAMPLE1?th=1")
        self.assertEqual(parsed["items"][1]["clean_url"], "https://detail.1688.com/offer/123456789012.html")

        tabs = bookmarks_tool.filter_tab_records(
            [
                {
                    "window_index": 1,
                    "tab_index": 1,
                    "title": "Sample Product",
                    "url": "https://www.amazon.com/dp/B0EXAMPLE2?qid=999&th=1",
                },
                {
                    "window_index": 1,
                    "tab_index": 2,
                    "title": "Search Engine",
                    "url": "https://example.com/",
                },
            ],
            only_products=True,
            dedupe=True,
        )
        self.assertEqual(len(tabs), 1)
        self.assertEqual(tabs[0]["asin"], "B0EXAMPLE2")
        self.assertEqual(tabs[0]["clean_url"], "https://www.amazon.com/dp/B0EXAMPLE2?th=1")

    def test_check_links_cli_keeps_all_notes_and_matches_existing_card_links(self) -> None:
        incoming = [
            {"raw_url": "https://www.amazon.com/dp/B0EXAMPLE1?th=1", "name": "重点"},
            {"clean_url": "https://m.amazon.com/gp/product/B0EXAMPLE1?psc=1", "title": "候选"},
            {"url": "https://amazon.com/dp/B0EXAMPLE1", "note": "核对规格"},
            {"url": "https://www.amazon.ca/dp/B0EXAMPLE1"},
            {"url": "https://www.amazon.com/dp/B0EXAMPLE2"},
            {"url": "https://detail.1688.com/offer/123456789012.html?spm=test"},
            {"url": "https://detail.1688.com/offer/123456789012"},
        ]
        older_card = "https://example.com/cards/older"
        moved_card = "https://example.com/cards/other-status"
        existing = [
            {"url": "https://amazon.com/dp/B0EXAMPLE1", "page_url": older_card},
            {"url": "https://www.amazon.com/dp/B0EXAMPLE1?ref_=example", "page_url": older_card},
            {"url": "https://www.amazon.com/dp/B0EXAMPLE1?psc=1", "page_url": moved_card},
            {"url": "https://detail.1688.com/offer/123456789012.html", "page_url": moved_card},
        ]
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "check-links"],
            input=json.dumps({"incoming": incoming, "existing": existing}, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            check=True,
        )
        self.assertEqual(
            json.loads(proc.stdout)["groups"],
            [
                {"inputs": incoming[:3], "matched_pages": [older_card, moved_card]},
                {"inputs": [incoming[3]], "matched_pages": []},
                {"inputs": [incoming[4]], "matched_pages": []},
                {"inputs": incoming[5:], "matched_pages": [moved_card]},
            ],
        )

    def test_reference_urls_are_exact_and_do_not_match_products_in_their_text(self) -> None:
        product = "https://detail.1688.com/offer/123456789012.html"
        reference = f"https://example.com/?source={product}"
        incoming = [{"url": reference}, {"url": f"{reference}&tab=2"}, {"url": reference}]
        groups = bookmarks_tool.check_links(
            incoming, [{"url": product, "page_url": "https://example.com/cards/1"}]
        )
        self.assertEqual(groups[0], {"inputs": [incoming[0], incoming[2]], "matched_pages": []})
        self.assertEqual(groups[1], {"inputs": [incoming[1]], "matched_pages": []})

    def test_filtered_cache_preserves_groups_and_coverage(self):
        us = "https://www.amazon.com/dp/X000000001"
        de = us.replace(".com", ".de")
        offer = "https://detail.1688.com/offer/123456789.html"
        other = "https://example.org/item"
        cards = {f"https://example.org/cards/{i}": {"last_edited": "v1", "links": [url]}
                 for i, url in enumerate([us, de, offer, other, us, de, offer])}
        cache = {"databases": {"demo": {"cards": cards}}}
        rows = [{"page_url": f"https://example.org/cards/{i}", "last_edited": "v2" if i == 5 else "v1"} for i in range(6)]
        full = bookmarks_tool.cache_diff(cache, "demo", rows)
        for incoming in ([], [{"url": us+"?th=1"}, {"raw_url": us+"?psc=1"}],
                         [{"clean_url": de, "raw_url": other}], [{"url": offer+"?ref=1"}],
                         [{"url": other+"?ref=1"}], [{"url": other}]):
            short = bookmarks_tool.cache_diff(cache, "demo", rows, incoming)
            for key in full.keys() - {"cached_existing"}:
                self.assertEqual(short[key], full[key])
            reread = [{"page_url": "https://example.org/cards/5", "url": other}]
            self.assertEqual(bookmarks_tool.check_links(incoming, full["cached_existing"] + reread),
                             bookmarks_tool.check_links(incoming, short["cached_existing"] + reread))
        self.assertEqual(bookmarks_tool.cache_diff(cache, "other", rows, [{"url": us}])["stale_count"], 6)
        cards["https://example.org/cards/0"]["links"].append(None)
        self.assertEqual(bookmarks_tool.cache_diff(cache, "demo", rows, [{"url": us}])["stale_count"], 2)

        self.assertEqual(bookmarks_tool.cache_diff(cache, "demo", rows)["stale_count"], 2)
        for bad in (us, [None], ["not-a-url"]):
            result = bookmarks_tool.cache_update(cache, "demo", [{**rows[0], "links": bad}],
                                                 base_revision=bookmarks_tool.cache_revision(cache["databases"]["demo"]))
            self.assertEqual(result["stale_pages"], ["https://example.org/cards/0"])
            self.assertEqual(bookmarks_tool.cache_diff(cache, "demo", rows)["stale_count"], 2)

    def test_filtered_cache_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example.json"
            page = {"last_edited": "1", "links": ["https://example.org/a", "https://example.org/b"]}
            path.write_text(json.dumps({"databases": {"demo": {"cards": {"p": page}}}}), encoding="utf-8")
            original = path.read_bytes()
            data = {"database_id": "demo", "rows": [{"page_url": "p", "last_edited": "1"}],
                    "incoming": [{"url": page["links"][0]}]}
            def run(*flags):
                return subprocess.run([sys.executable, str(SCRIPT_PATH), "cache-diff", "--cache-file", str(path), *flags],
                                      input=json.dumps(data).encode(), capture_output=True)
            self.assertEqual(len(json.loads(run().stdout)["cached_existing"]), 1)
            self.assertEqual(len(json.loads(run("--full").stdout)["cached_existing"]), 2)
            data["incoming"] = []
            self.assertEqual(json.loads(run().stdout)["cached_existing"], [])
            data["incoming"] = None
            self.assertNotEqual(run().returncode, 0)
            self.assertEqual(path.read_bytes(), original)

    def test_sync_cache_diff_update_and_prune_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "sync-cache.json"
            db_id = "collection://example-db-1"
            card_a = "https://example.com/cards/a"
            card_b = "https://example.com/cards/b"
            card_c = "https://example.com/cards/c"

            # 1. Cold cache: all rows are stale.
            cold_req = {
                "database_id": db_id,
                "rows": [
                    {"page_url": card_a, "title": "Card A", "last_edited": "2026-12-01T00:00:00Z"},
                    {"page_url": card_b, "title": "Card B", "last_edited": "2026-12-02T00:00:00Z"},
                ],
            }
            cold_proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "cache-diff", "--cache-file", str(cache_file)],
                input=json.dumps(cold_req, ensure_ascii=False).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            cold = json.loads(cold_proc.stdout)
            self.assertFalse(cold["cache_exists"])
            self.assertEqual(cold["unchanged_count"], 0)
            self.assertEqual(cold["stale_count"], 2)
            self.assertEqual(cold["cached_existing"], [])

            # 2. Populate cache with normalized/deduped links.
            upd_req = {
                "database_id": db_id,
                "cards": [
                    {
                        "page_url": card_a,
                        "title": "Card A",
                        "last_edited": "2026-12-01T00:00:00Z",
                        "links": [
                            "https://www.amazon.com/Item/dp/B0EXAMPLE1/ref=sr_1_1?th=1",
                            "https://amazon.com/dp/B0EXAMPLE1?psc=1",
                        ],
                    },
                    {
                        "page_url": card_b,
                        "title": "Card B",
                        "last_edited": "2026-12-02T00:00:00Z",
                        "links": ["https://detail.1688.com/offer/123456789012.html?spm=test"],
                    },
                ],
            }
            upd_proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "cache-update", "--cache-file", str(cache_file)],
                input=json.dumps(upd_req, ensure_ascii=False).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            upd = json.loads(upd_proc.stdout)
            self.assertEqual(upd["updated_cards"], 2)
            self.assertEqual(upd["total_cached_cards"], 2)

            # 3. Warm cache: A unchanged, B removed, C added.
            warm_req = {
                "database_id": db_id,
                "rows": [
                    {"page_url": card_a, "title": "Card A", "last_edited": "2026-12-01T00:00:00Z"},
                    {"page_url": card_c, "title": "Card C", "last_edited": "2026-12-03T00:00:00Z"},
                ],
            }
            warm_proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "cache-diff", "--cache-file", str(cache_file)],
                input=json.dumps(warm_req, ensure_ascii=False).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            warm = json.loads(warm_proc.stdout)
            self.assertTrue(warm["cache_exists"])
            self.assertEqual(warm["unchanged_count"], 1)
            self.assertEqual(warm["stale_count"], 1)
            self.assertEqual(warm["stale_pages"][0]["page_url"], card_c)
            self.assertEqual(warm["removed_pages"], [card_b])
            self.assertEqual(
                warm["cached_existing"],
                [{"url": "https://www.amazon.com/dp/B0EXAMPLE1?th=1", "page_url": card_a}],
            )

            # 4. Prune removed card B and verify cached_existing feeds directly into check_links.
            prune_proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "cache-update", "--cache-file", str(cache_file)],
                input=json.dumps(
                    {"database_id": db_id, "cards": [], "prune_pages": [card_b], "base_revision": warm["base_revision"]},
                    ensure_ascii=False,
                ).encode("utf-8"),
                capture_output=True,
                check=True,
            )
            prune = json.loads(prune_proc.stdout)
            self.assertEqual(prune["pruned_cards"], 1)
            self.assertEqual(prune["total_cached_cards"], 1)

            groups = bookmarks_tool.check_links(
                [{"url": "https://www.amazon.com/dp/B0EXAMPLE1"}],
                warm["cached_existing"],
            )
            self.assertEqual(groups[0]["matched_pages"], [card_a])


if __name__ == "__main__":
    unittest.main()
