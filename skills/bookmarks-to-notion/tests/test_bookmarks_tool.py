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


if __name__ == "__main__":
    unittest.main()
