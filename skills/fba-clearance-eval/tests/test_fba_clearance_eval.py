"""Unit tests for deterministic FBA clearance evaluation."""

from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import fba_clearance_eval as fce  # noqa: E402


class TestFbaClearanceEval(unittest.TestCase):
    """Verify conversions, tier boundaries, per-unit minimums, and batch summaries."""

    def test_payout_alias_and_zero_sales(self):
        row = dict(site="US", cost_rmb=100, vol="30x20x10", age_days=300,
                   weight_g=200, qty=120, start_month=12, start_year=2026, utilization_rate=0, fx=7)
        def evaluate(**kw):
            return fce.evaluate_batch([{**row, **kw}])["items"][0]
        for amount in (0, 0.2, -3):
            a = evaluate(net_payout=amount)
            self.assertEqual(a, evaluate(expected_net_payout=amount))
            self.assertEqual(a["status"], "STOP_OR_FLASH_CLEAR")
        with self.assertRaisesRegex(ValueError, "冲突"):
            evaluate(net_payout=0, expected_net_payout=1)
        self.assertEqual(evaluate(daily_sales=0)["status"], "NEEDS_HORIZON")
        self.assertEqual(evaluate(daily_sales=0, months=3)["months_source"], "explicit")
        with self.assertRaises(ValueError):
            evaluate(daily_sales=-1)

    def test_table_zero_and_conflicting_net(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "demo.csv"
            for name in ("daily_sales", "units_shipped_t30"):
                data = f"sku,cost_rmb,vol,{name},net_payout,expected_net_payout\nX,50,0.02,0,0,"
                p.write_text(data + "0", encoding="utf8")
                items = fce.table_to_batch_items(p)
                self.assertEqual(items[0]["expected_net_payout"], 0)
                self.assertEqual(fce.evaluate_batch(items)["summary"]["needs_horizon"], 1)
                p.write_text(data + "1", encoding="utf8")
                with self.assertRaisesRegex(ValueError, "冲突"):
                    fce.table_to_batch_items(p)

    def test_volume_parsing_cm_and_inch(self) -> None:
        val_m3, unit_m3, dims_m3 = fce.parse_volume_input("10x10x10", "ft3")
        self.assertEqual(unit_m3, "m3")
        self.assertAlmostEqual(val_m3, 0.001, places=6)
        self.assertEqual(dims_m3, (10.0, 10.0, 10.0, "cm"))

        val_ft3, unit_ft3, dims_ft3 = fce.parse_volume_input("12x12x12in", "m3")
        self.assertEqual(unit_ft3, "ft3")
        self.assertAlmostEqual(val_ft3, 1.0, places=6)
        self.assertEqual(dims_ft3, (12.0, 12.0, 12.0, "in"))

    def test_auto_size_tier_detection_us_and_de(self) -> None:
        # US: 16x10x3in -> Large Standard (shortest > 0.75in, within 18x14x8in)
        _, _, dims_ls = fce.parse_volume_input("16x10x3in", "ft3")
        res_ls = fce.evaluate_clearance(
            site_code="US",
            cost_rmb=60.0,
            volume_val=480 / 1728,
            volume_unit="ft3",
            age_days=100,
            months=1,
            start_month=5,
            dims=dims_ls,
        )
        self.assertEqual(res_ls["size_tier"], "standard")
        self.assertIn("Large Standard", res_ls["size_tier_label"])

        # US: 20x10x5in -> longest > 18in -> Oversize
        _, _, dims_os = fce.parse_volume_input("20x10x5in", "ft3")
        res_os = fce.evaluate_clearance(
            site_code="US",
            cost_rmb=120.0,
            volume_val=1000 / 1728,
            volume_unit="ft3",
            age_days=100,
            months=1,
            start_month=5,
            dims=dims_os,
        )
        self.assertEqual(res_os["size_tier"], "oversize")
        self.assertEqual(res_os["size_tier_source"], "auto_from_dims")

        # DE: 50x30x20cm -> longest > 45cm -> Oversize
        _, _, dims_de_os = fce.parse_volume_input("50x30x20", "m3")
        res_de_os = fce.evaluate_clearance(
            site_code="DE",
            cost_rmb=120.0,
            volume_val=0.03,
            volume_unit="m3",
            age_days=100,
            months=1,
            start_month=5,
            dims=dims_de_os,
        )
        self.assertEqual(res_de_os["size_tier"], "oversize")

    def test_us_366_per_unit_minimum_triggered(self) -> None:
        res = fce.evaluate_clearance(
            site_code="US",
            cost_rmb=35.0,
            volume_val=0.001,
            volume_unit="ft3",
            age_days=280,
            start_year=2026,
            months=4,
            start_month=12,
            fx_override=6.67,
            weight_g=200.0,
        )
        m1, m2, m3, m4 = res["monthly_breakdown"]
        self.assertEqual(m1["season"], "peak")
        self.assertEqual(m2["season"], "offpeak")
        self.assertFalse(m1["min_unit_triggered"])
        self.assertTrue(m4["min_unit_triggered"])
        self.assertAlmostEqual(m4["aged_fee"], 0.30, places=4)
        self.assertEqual(res["status"], "NEEDS_CONFIRMATION")
        self.assertIn("VERIFY_FEE_SCHEDULE", res["issues"])

    def test_de_0001_m3_and_batch(self) -> None:
        batch = fce.evaluate_batch(
            [
                {
                    "sku": "DE-TEST",
                    "site": "DE",
                    "cost_rmb": 35.0,
                    "vol": 0.001,
                    "unit": "m3",
                    "age_days": 370,
                    "months": 2,
                    "start_month": 12,
                    "qty": 100,
                    "weight_g": 300,
                    "fx": 7.25,
                }
            ]
        )
        item = batch["items"][0]
        self.assertAlmostEqual(item["total_storage"], 0.535, places=3)
        self.assertEqual(item["batch_totals"]["qty"], 100)
        self.assertEqual(batch["summary"]["total_qty"], 100)

    def test_auto_months_from_sales(self) -> None:
        res = fce.evaluate_clearance(
            site_code="US",
            cost_rmb=50.0,
            volume_val=0.05,
            volume_unit="ft3",
            age_days=300,
            qty=180,
            daily_sales=2.0,
            start_month=10,
        )
        self.assertEqual(res["months"], 3)
        self.assertEqual(res["months_source"], "estimated_from_sales")

    def test_us_apparel_aged_exemption_2026(self) -> None:
        res = fce.evaluate_clearance(
            site_code="US",
            cost_rmb=57.0,
            volume_val=0.142,
            volume_unit="ft3",
            age_days=220,
            months=1,
            start_month=12,
            category="apparel",
            weight_g=300.0,
        )
        m1 = res["monthly_breakdown"][0]
        self.assertEqual(m1["aged_fee"], 0.0)
        # US apparel uses Special Handling removal/disposal rate card ($3.12 <= 1 lb)
        self.assertAlmostEqual(res["removal_fee"], 3.12, places=2)

    def test_de_apparel_and_oversize_base_rates(self) -> None:
        de_app = fce.evaluate_clearance(
            site_code="DE",
            cost_rmb=60.0,
            volume_val=0.005,
            volume_unit="m3",
            age_days=100,
            months=1,
            start_month=12,
            category="apparel",
        )
        self.assertAlmostEqual(de_app["total_base"], 0.005 * 29.23, places=4)

        us_over = fce.evaluate_clearance(
            site_code="US",
            cost_rmb=100.0,
            volume_val=1.0,
            volume_unit="ft3",
            age_days=100,
            months=1,
            start_month=5,
            size_tier="oversize",
        )
        self.assertAlmostEqual(us_over["total_base"], 0.56, places=4)

    def test_bilingual_aliases(self) -> None:
        res = fce.evaluate_clearance(
            site_code="美国",
            cost_rmb=57.0,
            volume_val=0.142,
            volume_unit="立方英尺",
            age_days=200,
            months=1,
            start_month=12,
            category="服装",
            size_tier="标准大尺寸",
            weight_g=300.0,
        )
        self.assertEqual(res["site_code"], "US")
        self.assertEqual(res["category"], "apparel")
        self.assertEqual(res["size_tier"], "standard")
        self.assertAlmostEqual(res["removal_fee"], 3.12, places=2)

    def test_hazmat_and_uk_oversize(self) -> None:
        us_haz = fce.evaluate_clearance(
            site_code="US",
            cost_rmb=80.0,
            volume_val=1.0,
            volume_unit="ft3",
            age_days=100,
            months=1,
            start_month=12,
            category="危险品",
            size_tier="standard",
            weight_g=300.0,
        )
        self.assertAlmostEqual(us_haz["total_base"], 3.63, places=4)
        self.assertAlmostEqual(us_haz["removal_fee"], 3.12, places=2)

        de_haz_over = fce.evaluate_clearance(
            site_code="DE",
            cost_rmb=100.0,
            volume_val=1.0,
            volume_unit="m3",
            age_days=100,
            months=1,
            start_month=5,
            category="hazmat",
            size_tier="oversize",
        )
        self.assertAlmostEqual(de_haz_over["total_base"], 27.50, places=4)

        uk_over = fce.evaluate_clearance(
            site_code="UK",
            cost_rmb=90.0,
            volume_val=1.0,
            volume_unit="ft3",
            age_days=100,
            months=1,
            start_month=5,
            size_tier="oversize",
            weight_g=1500.0,
        )
        self.assertAlmostEqual(uk_over["total_base"], 0.55, places=4)
        self.assertAlmostEqual(uk_over["removal_fee"], 5.27, places=2)

    def test_table_file_csv_and_xlsx(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            csv_path = tmp_dir / "storage.csv"
            csv_path.write_text(
                "asin,country,longest_side,median_side,shortest_side,measurement_units,weight,weight_unit,inv-age-271-to-365-days,成本\n"
                "B0TEST0001,US,16,10,3,inches,1.2,lb,50,37\n"
                "B0TEST0002,DE,30,20,10,cm,400,g,0,55\n",
                encoding="utf-8",
            )
            items = fce.table_to_batch_items(csv_path)
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0]["site"], "US")
            self.assertEqual(items[0]["representative_age_days"], 275)
            batch = fce.evaluate_batch(items)
            self.assertEqual(batch["summary"]["count"], 2)

            out_csv = tmp_dir / "out.csv"
            fce.export_batch_csv(batch, out_csv)
            self.assertTrue(out_csv.exists())

            # Minimal valid .xlsx without openpyxl
            xlsx_path = tmp_dir / "storage.xlsx"
            with zipfile.ZipFile(xlsx_path, "w") as zf:
                zf.writestr(
                    "xl/sharedStrings.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    "<si><t>sku</t></si><si><t>longest_side</t></si>"
                    "<si><t>median_side</t></si><si><t>shortest_side</t></si>"
                    "<si><t>measurement_units</t></si><si><t>成本</t></si>"
                    "<si><t>SKU-XLSX</t></si><si><t>cm</t></si>"
                    "</sst>",
                )
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    "<sheetData>"
                    '<row r="1">'
                    '<c r="A1" t="s"><v>0</v></c>'
                    '<c r="B1" t="s"><v>1</v></c>'
                    '<c r="C1" t="s"><v>2</v></c>'
                    '<c r="D1" t="s"><v>3</v></c>'
                    '<c r="E1" t="s"><v>4</v></c>'
                    '<c r="F1" t="s"><v>5</v></c>'
                    "</row>"
                    '<row r="2">'
                    '<c r="A2" t="s"><v>6</v></c>'
                    '<c r="B2"><v>20</v></c>'
                    '<c r="C2"><v>15</v></c>'
                    '<c r="D2"><v>5</v></c>'
                    '<c r="E2" t="s"><v>7</v></c>'
                    '<c r="F2"><v>45</v></c>'
                    "</row>"
                    "</sheetData></worksheet>",
                )
            xlsx_items = fce.table_to_batch_items(xlsx_path, default_site="DE")
            self.assertEqual(len(xlsx_items), 1)
            self.assertEqual(xlsx_items[0]["sku"], "SKU-XLSX")
            self.assertEqual(xlsx_items[0]["site"], "DE")
            self.assertEqual(xlsx_items[0]["cost_rmb"], 45.0)


class FeeBoundaries(unittest.TestCase):
    def test_de_aged(self):
        for days, rate in [((240,), 0), ((241, 270), 47.99), ((271, 300), 125.16),
                           ((301, 330), 129.92), ((331, 365), 135.98),
                           ((366, 455), 227.63), ((456,), 261.97)]:
            for day in days:
                for size in (.0001, .01):
                    minimum = .25 if day > 455 else .20 if day > 365 else 0
                    self.assertAlmostEqual(fce.compute_month_fees(fce.SITES["DE"], size, day, 1)[1],
                                           max(size * rate, minimum))

    def test_oversize(self):
        for site, weight, amounts in [
            ("DE", 500, (2.46, 3.74, .83)), ("UK", 501, (4.10, 6.56, 1.73)),
            ("DE", 1001, (6.15, 10.66, 2.51)), ("UK", 5000, (7.33, 12.26, 4.32)),
            ("DE", 5001, (11.35, 16.78, 5.54)), ("UK", 6001, (12.09, 17.82, 6.22))
        ]:
            r = fce.evaluate_clearance(site, 100, .01, "m3", weight_g=weight, size_tier="oversize",
                                       start_month=1, expected_net_payout=-3)
            self.assertEqual((r["removal_fee"], r["disposal_fee"], r["liq_proc_fee"]), amounts)
            if site == "DE" and weight == 500:
                self.assertAlmostEqual(r["advantage_vs_disposal"], .5222)

    def test_invalid_batch(self):
        for fields in [dict(qty=2.9), dict(months=1.8), dict(age_days=-.5), dict(start_month=2.5),
                       dict(weight_g=-5), dict(qty=-1), dict(qty=True),
                       dict(qty=2, age_buckets=[dict(low=0, high=30, age=5, qty=1)] * 2)]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                fce.evaluate_batch([dict(cost_rmb=12, vol=.1, **fields)])

    def test_unambiguous_oversize_without_dimensions(self):
        for market, limit in (("US", 20 * fce.LB_TO_G), ("DE", 11900), ("UK", 11900)):
            self.assertEqual(fce.detect_size_tier(market, None, limit)[0], "standard")
            self.assertEqual(fce.detect_size_tier(market, None, limit + 1)[0], "oversize")
        rows = [dict(vol=vol, site="DE", cost_rmb=100, start_month=1, weight_g=13000,
                     expected_net_payout=-23) for vol in (.02, "40x25x20cm")]
        result = fce.evaluate_batch(rows)["items"]
        for field in ("status", "disposal_fee", "advantage_vs_disposal"):
            self.assertEqual(result[0][field], result[1][field])

    def test_incomplete_dimensions(self):
        for value in ("10cm", "10in", "10 inch", "10 inches"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                fce.parse_volume_input(value, "m3")

    def test_excel_boolean_is_not_a_number(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.xlsx"
            for field in ("cost", "vol", "qty", "weight_g"):
                names = ("cost", "vol", "qty", "weight_g", "unrelated")
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr("xl/worksheets/sheet1.xml", "<sheet><row>" +
                               "".join(f'<c t="inlineStr"><is><t>{n}</t></is></c>' for n in names) +
                               "</row><row>" + "".join(
                                   '<c t="b"><v>1</v></c>' if n in (field, "unrelated") else "<c><v>1</v></c>"
                                   for n in names) + "</row></sheet>")
                with self.subTest(field=field), self.assertRaises(ValueError):
                    fce.table_to_batch_items(path)

    def test_sparse_xlsx_keeps_original_zero_inventory_row_number(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.xlsx"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("xl/worksheets/sheet1.xml", '<sheet><row r="1">' +
                           "".join(f'<c t="inlineStr"><is><t>{name}</t></is></c>'
                                   for name in ("qty", "cost", "vol")) +
                           '</row><row r="4"><c><v>0</v></c></row>'
                           '<row r="8"><c><v>1</v></c><c><v>10</v></c><c><v>0.01</v></c></row></sheet>')
            skipped = []
            rows = fce.table_to_batch_items(path, skipped_zero=skipped)
            self.assertEqual(skipped, [4])
            self.assertEqual(rows[0]["sku"], "ROW-8")

    def test_typed_cells(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / 'data.xlsx'
            with zipfile.ZipFile(p, 'w') as z:
                z.writestr('xl/worksheets/sheet1.xml', '<sheet><row>' +
                           ''.join(f'<c t="inlineStr"><is><t>{name}</t></is></c>'
                                   for name in ('sku', 'weight_kg', 'cost', 'vol')) +
                           '</row><row><c><v>1.125</v></c><c><v>1.125</v></c>'
                           '<c><v>10</v></c><c><v>0.001</v></c></row></sheet>')
            item = fce.table_to_batch_items(p, 'DE')[0]
            self.assertEqual((item['sku'], item['weight_g']), ('1.125', 1125))


if __name__ == "__main__":
    unittest.main()
