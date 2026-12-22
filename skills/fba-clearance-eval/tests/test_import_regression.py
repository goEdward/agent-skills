import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fba_clearance_eval.py"


class ImportRegression(unittest.TestCase):
    def cli(self, *args, stdin=None, success=True):
        p = subprocess.run(
            [sys.executable, str(SCRIPT), "--json", *args], input=stdin, encoding="utf8", capture_output=True
        )
        self.assertEqual(p.returncode == 0, success, p.stderr)
        return json.loads(p.stdout) if success else p.stderr

    def table(self, data, *args, success=True):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "test.tsv"
            f.write_text(data, encoding="utf8")
            return self.cli("--table-file", str(f), *args, success=success)

    def test_currency_thousands_and_finite_inputs(self):
        data = "site\tcost\tvol\tnet_payout\nDE\t1.234 元\t0.001\t€2,50"
        self.assertEqual(self.table(data, "--number-format", "de")["items"][0]["cost_rmb"], 1234)
        self.assertIn("币种", self.table(data.replace("元", "€"), success=False))
        for cost, volume in (("nan", "1"), ("inf", "1"), ("12", "nanx2x3")):
            self.cli("--site", "US", "--cost", cost, "--vol", volume, success=False)

    def test_units_and_skipped_cost(self):
        data = (
            "site\tcost\tvol\tweight\tweight_unit\tvolume_unit\n"
            "DE\t12,50 元\t1000\t0,75\tkg\tcm3\n"
            "DE\t12.50\t100×100×100 mm\t750 g\t\t\n"
            "US\t10\t0.001\t16 oz\t\tft3\nUS\t\t1\t\t\t"
        )
        result = self.table(data)
        self.assertEqual(result["summary"]["skipped_cost_rows"], [5])
        a, b, c = result["items"]
        for row in (a, b):
            self.assertEqual((row["cost_rmb"], row["vol_m3"], row["weight_g"]), (12.5, 0.001, 750))
        self.assertEqual(c["weight_g"], 453.59)
        for bad in (data.replace("kg", "stone"), data.replace("cm3", "ccx")):
            self.assertIn("第 2 行", self.table(bad, success=False))

    def test_mixed_inventory(self):
        data = "qty\tcost\tvol\tinv-age-456-plus-days\tinv-age-91-to-180-days\n100\t30\t0.001\t1\t99"
        row = self.table(data, "--month", "12")["items"][0]
        self.assertEqual(row["batch_totals"]["total_storage_local"], 0.59)
        self.assertEqual(self.table(data, "--months", "2")["items"][0]["status"], "NEEDS_AGE_CONFIRMATION")
        self.assertIn("不符", self.table(data.replace("100", "110"), success=False))

    def test_threshold_and_defaults(self):
        row = self.cli("--site", "US", "--fx", "7", "--cost", "13.5", "--vol", "0.001", "--month", "10")
        self.assertEqual((row["status"], row["threshold_local"]), ("BORDERLINE", 1))
        flags = ("--month", "3", "--months", "2", "--fx", "7.30")
        batch = self.cli(
            "--batch-stdin",
            *flags,
            stdin=json.dumps(
                [dict(cost_rmb=12, vol=0.01), dict(cost_rmb=12, vol=0.01, months=1, start_month=9, fx=7)]
            ),
        )
        table = self.table("cost\tvol\tmonths\tstart_month\tfx\n12\t0.01\t\t\t\n12\t0.01\t1\t9\t7", *flags)
        for result in (table, batch):
            self.assertEqual(
                [
                    (r["months"], r["monthly_breakdown"][0]["calendar_month"], r["fx_to_cny"])
                    for r in result["items"]
                ],
                [(2, 3, 7.3), (1, 9, 7)],
            )

    def test_ambiguous_measurement(self):
        data = "site\tcost\tvol\tweight\nDE\t10\t0.001\t1.250 kg"
        self.assertIn("number-format", self.table(data, success=False))
        for fmt, value in [('decimal-dot', 1250), ('de', 1250000)]:
            self.assertEqual(self.table(data, '--number-format', fmt)['items'][0]['weight_g'], value)
        self.assertNotIn('Traceback', self.cli('--site', 'US', '--cost', '12', '--vol', '1',
                                               '--weight-g', '-1', success=False))

    def test_numeric_types_and_weight_aliases(self):
        for field in (dict(weight_g=True), dict(weight_g=[]), dict(cost_rmb=True), dict(vol=True),
                      dict(weight_g=100, weight_lb=50), dict(qty=0)):
            row = dict({"cost_rmb": 20, "vol": .1}, **field)
            error = self.cli("--batch-stdin", stdin=json.dumps([row]), success=False)
            self.assertNotIn("Traceback", error)
        self.assertIn("库存", self.table("cost\tvol\tqty\n20\t0.1\t0", success=False))
        self.assertIn("冲突", self.cli("--site", "US", "--cost", "10", "--vol", "1",
                                     "--weight-g", "100", "--weight-lb", "50", success=False))
        self.cli("--site", "US", "--cost", "10", "--vol", "1", "--weight-g", "454", "--weight-lb", "1")
