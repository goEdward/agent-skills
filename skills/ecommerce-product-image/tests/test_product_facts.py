"""Evidence and copy rules run on both platforms even without imaging packages."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from product_facts import bind_copy, resolve
from source_review import check_photo


class ProductFacts(unittest.TestCase):
    def test_aliases_are_consistent_but_pack_count_is_separate(self):
        facts, conflicts = resolve(
            {"count": 14, "pack_count": 2, "note": "private"}, {"quantity": 12}
        )
        self.assertEqual(facts, {"component_count": 14, "pack_count": 2})
        self.assertIn("component_count", conflicts)
        with self.assertRaises(ValueError):
            resolve({"count": 12, "quantity": 14}, {})

    def test_same_units_and_converted_labels_only(self):
        state = {
            "facts": {"width": "20 cm", "height": "30 cm"},
            "updates": {"width": {"status": "confirmed"}},
        }
        for label in ("20cm", "7.87 in", "{height}", "Width {width}", "30 cm"):
            bind_copy({"approved_labels": [label]}, state)
        for label in ("10 cm", "Width 30 cm", "宽度 10 cm"):
            with (
                self.subTest(label=label),
                self.assertRaisesRegex(ValueError, "approved_labels"),
            ):
                bind_copy({"approved_labels": [label]}, state)

    def test_retracted_count_and_revisions(self):
        state = {"facts": {}, "updates": {"component_count": {"status": "unknown"}}}
        for value in ("12", "12 pcs", "{quantity}"):
            with self.assertRaises(ValueError):
                bind_copy({"revision": {"changes": {"count": value}}}, state)
        self.assertEqual(
            bind_copy({"scene": "show 12 cm clearance"}, state)["scene"],
            "show 12 cm clearance",
        )

    def test_profile_cannot_assert_material_or_dimensions_from_image(self):
        for field in ("width", "material", "weight"):
            with self.assertRaisesRegex(ValueError, "independent"):
                check_photo({}, {}, "self_photos/demo.jpg", field, "example")
