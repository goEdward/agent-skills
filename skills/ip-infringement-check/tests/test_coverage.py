import io
import json
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ip_check as ip


class CoverageTest(unittest.TestCase):
    def test_incomplete_search_never_means_low_risk(self):
        blank = {"hit": {"registration_number": "VA1"}}
        text = {"hit": {"registration_number": "TX1", "titles": ["sample"]}}
        for total, rows, expected in [(0, [], "LOW"), (1, [text], "LOW"),
                                      (1, [blank], "UNVERIFIED"), (7, [text], "UNVERIFIED")]:
            data = {"metadata": {"hit_count": total}, "data": rows}
            with patch.object(ip, "http_request", return_value=(200, json.dumps(data), None)):
                result = ip.search_us_copyright("sample")
            self.assertTrue(result["ok"])
            self.assertEqual(ip.compute_overall_risk({"copyrights": result})[0], expected)
            if expected == "UNVERIFIED":
                self.assertNotIn("未检出直接匹配", str(ip.format_copyrights_markdown(result)))
        for scan in ({"meta": {"product": "sample"}, "trademarks": []}, {"meta": {"country": "DE"}}):
            self.assertEqual(ip.compute_overall_risk(scan)[0], "UNVERIFIED")
            scan["design_patents"] = {"total": 20, "ok": True}
            self.assertEqual(ip.compute_overall_risk(scan)[0], "HIGH")

    def test_invalid_market_inputs_stop_before_search(self):
        with patch.object(ip, "cmd_scan") as scan, redirect_stderr(io.StringIO()):
            for option, value in [("--listing-age-months", "nan"), ("--listing-age-months", "inf"),
                                  ("--listing-age-months", "-1"), ("--fba-sellers", "-1")]:
                with self.assertRaises(SystemExit) as exc:
                    ip.main(["scan", "--product", "sample", option, value])
                self.assertEqual(exc.exception.code, 2)
            scan.assert_not_called()

    def test_invalid_service_data(self):
        for data in ({}, {"numResults": -1}, {"numResults": True}, {"numResults": "0"},
                     {"error": "not available", "numResults": 0}, []):
            with patch.object(ip, "http_request", return_value=(200, json.dumps(data), None)):
                self.assertFalse(ip._execute_ppubs_query("demo", "DESIGN", 1, "", 0)["ok"])
                self.assertFalse(ip.search_us_copyright("demo")["ok"])
                self.assertFalse(ip.search_uspto_trademarks("demo", service_root="https://example.org")["ok"])

    def test_fallback(self):
        with patch.object(ip.urllib.request, "urlopen", side_effect=OSError()), \
                patch.object(ip.shutil, "which", return_value="curl"), \
                patch.object(ip.subprocess, "run", return_value=Mock(returncode=0, stdout="{}\n403")):
            self.assertEqual(ip.http_request("https://example.org"), (403, "{}", "HTTP 403"))
        with patch.object(ip, "search_google_patents", return_value={"ok": False}), \
                patch.object(ip, "search_uspto_ppubs", return_value={"ok": True, "total": 0}):
            data = ip.search_patents("demo", country="ALL")
            self.assertTrue(ip._incomplete(data))
            self.assertEqual(data["covered_country"], "US")
            self.assertNotEqual(ip.compute_overall_risk({"design_patents": data})[0], "LOW")

    def test_deduplication(self):
        row = {"ok": True, "total": 22, "items": [{"publication_number": "D1"}]}
        merged = ip.merge_patent_results([row, row, {"ok": False, "query": "demo"}])
        self.assertEqual((merged["total"], merged["query_total_sum"]), (1, 44))
        self.assertTrue(merged["partial"])
        self.assertEqual(ip.compute_overall_risk({"utility_patents": row})[0], "MEDIUM")
        self.assertNotEqual(ip.compute_overall_risk({"meta": {"visual_pending": True}})[0], "LOW")

    def test_unicode_encoding_and_classes(self):
        terms = ip.extract_candidate_trademark_terms("品牌 3M DDR5")
        self.assertEqual(set(terms), {"品牌", "3M", "DDR5"})
        qs = parse_qs(ip.build_google_patents_query("A+B & 名", assignee="C & D"))
        self.assertEqual(qs["q"], ["(A+B & 名)"])
        self.assertEqual(qs["assignee"], ["C & D"])
        self.assertIn("amazon.de", ip.build_verification_links("demo", country="DE")["amazon_search"])
        self.assertNotIn("amazon_search", ip.build_verification_links("demo", country="ALL"))
        for value in ["foo", "1,2", "46", "-1"]:
            with self.assertRaises(ValueError):
                ip.normalize_nice_class(value)

    def test_csv(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "items.csv"
            p.write_text(" Product \nExample\n", encoding="utf8")
            self.assertEqual(ip.load_batch_items(input_path=str(p))[0]["product"], "Example")
            p.write_text("product,shared_images\nExample,true\n", encoding="utf8")
            self.assertTrue(ip.load_batch_items(input_path=str(p))[0]["shared_images"])
            p.write_text("product,unknown\nExample,true\n", encoding="utf8")
            with self.assertRaises(ValueError):
                ip.load_batch_items(input_path=str(p))

    def test_cli(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                patch.object(ip, "discover_uspto_tm_root", return_value="demo"), \
                patch.object(ip, "search_uspto_trademarks", return_value={"ok": False}) as tm:
            with self.assertRaises(SystemExit):
                ip.main(["trademark", "--owner", "demo", "--exact-only"])
            tm.assert_not_called()
            self.assertEqual(ip.main(["trademark", "--listing", "DEMO", "--exact-only", "--goods", "toy",
                                      "--owner", "demo", "--limit", "4"]), 1)
            self.assertEqual(tm.call_args.kwargs["limit"], 4)
            self.assertTrue(tm.call_args.kwargs["exact_only"])
            self.assertEqual(tm.call_args.kwargs["goods"], "toy")
