"""Check measurement copy without any network calls or image dependencies."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from market_units import localize
from project import init, prompt, read, save


class MarketMeasurements(unittest.TestCase):
    def test_us_lengths(self):
        cases = {
            "25.4 cm": "10 in",
            "2 m each": "6.56 ft each",
            "6 m total": "19.69 ft total",
            "10×20×30 cm": "3.94×7.87×11.81 in",
            "5–15 cm": "1.97–5.91 in",
            "3 x 2 m each": "3 x 6.56 ft each",
            "50 cm (19.69 in)": "19.69 in",
            "5.08厘米": "2 in",
            "30×20 cm (11.81×7.87 in)": "11.81×7.87 in",
            "5.08 cm | 2 in": "2 in",
            "100毫米": "3.94 in",
            "5,5 cm": "2.17 in",
        }
        for source, target in cases.items():
            with self.subTest(source=source):
                self.assertEqual(localize(source, {}), target)
                self.assertEqual(localize(target, {"market": "Amazon.com"}), target)

    def test_de_lengths(self):
        for source, target in [
            ('1 1/2"', "3,81 cm"),
            ("6 ft", "1,83 m"),
            ("12 in", "30,48 cm"),
            ("12.5 cm", "12,5 cm"),
            ("30×20 cm (11.81×7.87 in)", "30×20 cm"),
            ("3 ft / 91.44 cm", "91,44 cm"),
            ("3 ft 6 in", "106,68 cm"),
            ("1/2 inch", "1,27 cm"),
        ]:
            with self.subTest(source=source):
                self.assertEqual(
                    localize(source, {"market": "Amazon DE", "language": "en-US"}),
                    target,
                )
                self.assertEqual(localize(target, {"market": "amazon.de"}), target)

    def test_mass_and_volume(self):
        for source, target in [
            ("250 g", "8.82 oz"),
            ("1 kg", "2.2 lb"),
            ("2 x 250 ml", "2 x 8.45 fl oz"),
        ]:
            self.assertEqual(localize(source, {"market": "US"}), target)
        for source, target in [
            ("4 fl oz", "118,29 mL"),
            ("4 oz", "113,4 g"),
            ("5 lb", "2,27 kg"),
            ("1 US gal", "3,79 L"),
        ]:
            self.assertEqual(localize(source, {"market": "DE"}), target)

    def test_prefer_supplied_units_without_conversion(self):
        cases = [
            ("20 FT (6 m)", "20 FT", "6 m"),
            ("6 m / 20 FT", "20 FT", "6 m"),
            ("1.50 lb | 700 g", "1.50 lb", "700 g"),
            ("500 mL（16 fl oz）", "16 fl oz", "500 mL"),
            ("1/2 inch (1,30 cm)", "1/2 inch", "1,30 cm"),
            ("168 cm (5 ft 6 in)", "5 ft 6 in", "168 cm"),
            ("5 × 10 in (13 × 25 cm)", "5 × 10 in", "13 × 25 cm"),
            ("2.50 m (8.00 ft)", "8.00 ft", "2,50 m"),
        ]
        with patch(
            "market_units.quantity",
            side_effect=AssertionError("unexpected recalculation"),
        ):
            for raw, us, de in cases:
                with self.subTest(raw=raw):
                    self.assertEqual(localize(raw, {"market": "US"}), us)
                    self.assertEqual(localize(raw, {"market": "DE"}), de)

    def test_fallback_per_measurement(self):
        self.assertEqual(
            localize("20 FT (6 m) total, 2 m each", {}), "20 FT total, 6.56 ft each"
        )
        self.assertEqual(
            localize("20 FT (6 m) total, 6 ft each", {"market": "DE"}),
            "6 m total, 1,83 m each",
        )

    def test_explicit_units(self):
        self.assertEqual(
            localize("1 in", {"market": "US", "display_units": "metric"}), "2,54 cm"
        )
        self.assertEqual(
            localize("1 in / 2.54 cm", {"market": "DE", "display_units": "original"}),
            "1 in / 2.54 cm",
        )
        self.assertRaises(ValueError, localize, "12 cm", {"display_units": "typo"})

    def test_no_guessing(self):
        for text in (
            "3 in 1",
            "3 in a pack",
            "20 px",
            "2000x2000",
            "100%",
            "AB12in",
            "2 mm²",
            "20 m/s",
        ):
            for site in ("US", "DE"):
                self.assertEqual(localize(text, {"market": site}), text)
        self.assertEqual(localize("3 m", {"market": "Amazon UK"}), "3 m")
        for text in ("1,000 in", "1/0 in", "1,000.00 in"):
            with self.assertRaises(ValueError):
                localize(text, {"market": "DE"})

    def test_prompt_and_edit_keep_originals(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "sample"
            init(root)
            state = {
                "facts": {"text": "20 cm"},
                "constraints": {"protect": []},
                "brief": {
                    "audience": "sample",
                    "camera": "sample",
                    "lighting": "sample",
                },
            }
            row = {
                "kind": "dimensions",
                "route": "C",
                "roles": {},
                "objective": "",
                "layout": "",
                "scene": "",
                "edit": "",
                "size": [1000, 1000],
                "approved_labels": ["Width 25.4 cm"],
            }
            save(root / "analysis/image_plan.json", {"shots": {"PT01": row}})
            text = prompt(root, "PT01", state, row)
            self.assertIn("Width 10 in", text)
            self.assertIn("20 cm", text)
            self.assertEqual(row["approved_labels"], ["Width 25.4 cm"])
            row["revision"] = {"keep": [], "changes": {"color": "increase saturation"}}
            self.assertIn("Width 10 in", prompt(root, "PT01", state, row))
            cfg = read(root / "settings.json")
            cfg["market"] = "Amazon DE"
            save(root / "settings.json", cfg)
            self.assertIn("Width 25,4 cm", prompt(root, "PT01", state, row))
