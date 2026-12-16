"""Exercise the shipping CLI with synthetic fixtures, outside the checkout."""
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/listing-generation/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    fixtures = runpy.run_path(str(SCRIPTS / "selftest.py"))["PipelineTests"]()
finally:
    sys.path.pop(0)


class ListingRegression(unittest.TestCase):
    def render(self, data, success=True):
        with tempfile.TemporaryDirectory(prefix="商品 test ") as work:
            payload = Path(work) / "输入 file.json"
            payload.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "run_listing_pipeline.py"),
                 "--file", str(payload), "--format", "listing-markdown"],
                cwd=work, text=True, encoding="utf-8", capture_output=True,
            )
        self.assertEqual(proc.returncode, 0 if success else 1, proc.stderr + proc.stdout[:300])
        self.assertEqual("## Final Listing" in proc.stdout, success)
        return proc.stdout

    def test_us_brand_isolation_and_packaging(self):
        data = fixtures.compact_input()
        data["package_components"][0]["source_singular"] = "Pitcher"
        output = self.render(data)
        self.assertIn("搅拌杯", output)
        self.assertNotIn("RivalBrand", output)
        data["draft"]["title"] = "RivalBrand " + data["draft"]["title"]
        self.render(data, False)

    def test_bad_package_term(self):
        data = fixtures.compact_input()
        data["package_components"][0]["source_singular"] = {"bad": "Pitcher"}
        self.render(data, False)

    def test_localized_headings(self):
        data = fixtures.pipeline_input("DE")
        self.assertIn("Hinweise", self.render(data))
        draft = data["final"]
        draft["description"] = draft["description"].replace("Hinweise", "Warm Tips")
        self.assertIn("LOCALIZED_HEADING", self.render(data, False))
