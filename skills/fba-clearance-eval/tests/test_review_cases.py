"""Offline business-boundary checks."""
import csv
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fba_clearance_eval as calc


class ReviewCases(unittest.TestCase):
    def evaluate(self, **kw):
        row = dict(site="US", vol=0.5, cost_rmb=35, age_days=260, as_of="2026-12-01")
        return calc.evaluate_batch([{**row, **kw}])["items"][0]

    def table(self, text, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.csv"
            path.write_text(text, encoding="utf-8")
            items = calc.table_to_batch_items(path, **kwargs)
            return calc.evaluate_batch(items)["items"][0]

    def test_inventory_snapshots_are_not_independent_lots(self):
        row = dict(site="US", sku="sample", vol=.5, qty=100, cost_rmb=20, age_days=180,
                   as_of="2026-12-01", period="2026-12-01")
        with self.assertRaisesRegex(ValueError, "SKU 重复"):
            calc.evaluate_batch([row, dict(row, period="2026-11-01", as_of="2026-11-01")])
        self.assertEqual(calc.evaluate_batch([dict(row, lot="a"), dict(row, lot="b")])
                         ["summary"]["known_subtotal"]["qty"], 200)
        with self.assertRaisesRegex(ValueError, "报表日期"):
            self.evaluate(report_date="2026-09-01")
        self.assertEqual(self.evaluate(report_date="2026/12/1")["as_of"], "2026-12-01")

    def test_report_date_from_csv_requires_matching_age_basis(self):
        header = "sku,cost,vol,report_date,as_of\n"
        with self.assertRaisesRegex(ValueError, "报表日期"):
            self.table(header + "A,5,.1,2026-09-01,2026-12-01")
        self.assertEqual(self.table(header + "A,5,.1,2026-09-01,2026-09-01")["as_of"], "2026-09-01")

    def test_snapshot_and_unknown_schedules(self):
        first = self.evaluate(months=3)
        self.assertEqual(first["monthly_breakdown"][0]["age_days"], 274)
        self.assertEqual(first["reference_only_months"], ["2027-02"])
        self.assertIn("VERIFY_UTILIZATION", first["issues"])
        self.assertEqual(first["status"], "NEEDS_CONFIRMATION")
        self.assertEqual(self.evaluate(utilization_rate=1.88)["total_utilization"], .94)
        self.assertEqual(self.evaluate(as_of="2026-12-20")["total_aged"], 0)

    def test_estimate_from_days_left(self):
        item = self.evaluate(qty=13, daily_sales=1, as_of="2026-12-20")
        self.assertEqual(item["months"], 2)
        self.assertEqual(item["sales_horizon_days"], 12 + 31)
        self.assertEqual(item["remaining_units"], 0)
        self.assertEqual(self.evaluate(qty=29, daily_sales=1, as_of="2026-02-01")["months"], 2)

    def test_exit_dates(self):
        before = self.evaluate(exit_date="2026-12-14")
        self.assertEqual(before["total_aged"], 0)
        self.assertEqual(before["sales_horizon_days"], 14)
        self.assertGreater(self.evaluate(exit_date="2026-12-15")["total_aged"], 0)
        with self.assertRaises(ValueError):
            self.evaluate(exit_date="2026-11-30")

    def test_conflicts(self):
        for kw in [dict(site_code="DE"),dict(volume=.4),dict(season="bad"),
                   dict(qty=1,age_buckets=[dict(low=0,high=90,age=60,qty=1)]),
                   dict(qty=1,daily_sales=1e-12)]:
            with self.assertRaises(ValueError):
                self.evaluate(**kw)
        with self.assertRaises(ValueError):
            json.loads('{"qty":1,"qty":2}', object_pairs_hook=calc.strict_json_object)

    def test_missing_fields_and_remaining_stock(self):
        self.assertIn("NEEDS_EXIT_FEES",self.evaluate(expected_net_payout=-1)["issues"])
        item = self.evaluate(qty=100,daily_sales=1,months=1)
        self.assertEqual(item["remaining_units"],69)
        self.assertIn("UNSOLD_STOCK",item["issues"])
        both = self.evaluate(qty=1,age_days=None,daily_sales=0)
        self.assertEqual(both["status"], "NEEDS_HORIZON")
        self.assertIn("NEEDS_AGE_CONFIRMATION", both["issues"])

    def test_exit_fees(self):
        board = self.evaluate(vol="40x1x25in",weight_lb=4.5)
        self.assertEqual(board["removal_fee"], 19.62)
        self.assertIsNone(board["liq_proc_fee"])
        self.assertEqual(self.evaluate(weight_g=200,category="apparel")["liq_proc_fee"], .60)
        self.assertIsNone(self.evaluate(weight_g=200,category="hazmat")["liq_proc_fee"])
        self.assertEqual(self.evaluate(vol=3)["size_tier"],"oversize")
        self.assertIn("SIZE_CONFLICT",self.evaluate(vol="24x12x12in",size_tier="standard")["issues"])
        for cat in ("jewelry","watches","luggage","眼镜"):
            eu = self.evaluate(site="DE", vol=.01, category=cat, age_days=250, as_of="2026-12-01")
            self.assertEqual(eu["total_aged"],0)
            self.assertAlmostEqual(eu["total_base"],.2923 if cat=="眼镜" else .522)

    def test_live_rate_invalid_structures(self):
        for rates in ({},None,{"CNY":True},{"CNY":float("inf")},{"CNY":.000001},{"CNY":7}):
            payload = json.dumps(dict(result="success",base_code="USD",rates=rates)).encode()
            with patch.object(calc,"urlopen",return_value=io.BytesIO(payload)):
                self.assertEqual(calc.fetch_live_fx_to_cny("USD"),7 if rates=={"CNY":7} else None)

    def test_input_guards(self):
        for text in ("qty,quantity,cost,vol\n2,1,1,.1", "cost,cost,vol\n5,10,.1",
                     "总成本,qty,vol\n35000,1000,.1", "site,country,cost,vol\nDE,US,10,.1",
                     "site;cost;vol\nDE;¥1,000;0,1", "sku,cost,vol\nA,5,.1\nA,5,.1",
                     "vol,length,width,height,尺寸单位,cost\n1,2,2,2,cm,5"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.table(text)
        self.assertEqual(self.table("总成本,qty,vol\n35000,1000,.1",cost_basis="batch")["cost_rmb"],35)
        self.assertEqual(self.table('site;cost;vol\nDE;¥1,000;0,1',cost_number_format="decimal-dot")["cost_rmb"],1000)
        self.assertIn("MISSING_CURRENT_QTY",self.table('average_quantity_on_hand,cost,vol\n10,5,.1')["issues"])
        self.assertEqual(self.table('category,dangerous_goods_storage_type,cost,vol\nstandard,hazmat,5,.1')["category"],"hazmat")
        self.assertEqual(self.table('"note;example",cost,vol\nx,10,.1')["cost_rmb"],10)

    def test_xlsx_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"bad.xlsx"
            for cell in ('<c t="s"><v>6</v></c>', '<c><f>A2</f><v>3</v></c>'):
                with zipfile.ZipFile(path, 'w') as z:
                    z.writestr("xl/worksheets/sheet1.xml", "<sheet><row>"+cell+"</row></sheet>")
                with self.assertRaises(ValueError):
                    calc._read_xlsx_rows(path)

    def test_export_and_coverage(self):
        rows = [dict(sku="=x",qty=20,vol=.1,cost_rmb=3),dict(sku="001",cost_rmb=5,vol=.1)]
        result = calc.evaluate_batch(rows)
        self.assertEqual(result["summary"]["known_subtotal"]["qty"],20)
        result["excluded"] = [dict(source_line=4,status="MISSING_COST")]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"test.csv"
            calc.export_batch_csv(result,path)
            with self.assertRaises(ValueError):
                calc.export_batch_csv(result,path)
            with path.open(encoding="utf-8-sig") as stream:
                loaded = list(csv.DictReader(stream))
            self.assertEqual([row["sku"] for row in loaded],["'=x","'001",""])
            self.assertEqual(loaded[0]["batch_qty"],"20")
            self.assertEqual(loaded[-1]["status"],"MISSING_COST")
