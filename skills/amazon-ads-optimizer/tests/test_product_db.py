from __future__ import annotations

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


SKILL_DIR = Path(__file__).resolve().parents[1]
MODULE_PATH = SKILL_DIR / "scripts" / "product_db.py"
SPEC = importlib.util.spec_from_file_location("amazon_ads_product_db", MODULE_PATH)
assert SPEC and SPEC.loader
PRODUCT_DB = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PRODUCT_DB)


def upsert_args(db: Path, **overrides):
    values = {
        "db": db,
        "key": None,
        "asin": None,
        "sku": None,
        "alias": None,
        "marketplace": None,
        "target_acos": None,
        "average_order_value": None,
        "gross_margin_range": None,
        "baseline_cvr": None,
        "lifecycle_stage": None,
        "title": None,
        "item_highlights": None,
        "core_category": None,
        "compatibility": None,
        "attributes": None,
        "target_audience": None,
        "description": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class ProductDatabaseTests(unittest.TestCase):
    def test_serialized_private_database_and_identity_conflicts(self):
        with tempfile.TemporaryDirectory() as root, redirect_stdout(io.StringIO()):
            path = Path(root) / "products.json"
            old_tmp = Path(root) / "products.json.tmp"
            old_tmp.write_text("unrelated", encoding="utf-8")
            args = [upsert_args(path, key=f"record  {n}", marketplace="US", asin=f"B{n:09d}") for n in range(6)]
            with ThreadPoolExecutor(max_workers=3) as pool:
                self.assertEqual(list(pool.map(PRODUCT_DB.cmd_upsert, args)), [0] * len(args))
            self.assertEqual(len(PRODUCT_DB.load_db(path)["products"]), len(args))
            self.assertEqual(old_tmp.read_text(encoding="utf-8"), "unrelated")
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            before = path.read_bytes()
            for override in (dict(marketplace="DE"), dict(asin="B999999999")):
                with self.assertRaises(SystemExit):
                    PRODUCT_DB.cmd_upsert(upsert_args(path, key="record 0", **override))
            self.assertEqual(path.read_bytes(), before)

    def test_malformed_database_and_money(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "products.json"
            for raw in (b'{"products": [], "products": []}', b'\xff\xfe'):
                path.write_bytes(raw)
                with self.assertRaises(SystemExit):
                    PRODUCT_DB.load_db(path)
        for amount in ("20 30", "2'0"):
            with self.assertRaises(SystemExit):
                PRODUCT_DB.validate_range_argument(amount, "average_order_value")
        PRODUCT_DB.validate_range_argument("1 234.56", "average_order_value")

    def test_match_cli_reads_file_contents(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_path = root / "products.json"
            db_path.write_text(json.dumps({"products": [{
                "key": "item-one", "asin": "B012345678", "title": "Item One",
            }]}), encoding="utf-8")
            input_path = root / "report.txt"
            input_path.write_text("advertised product: B012345678", encoding="utf-8")
            stdout = io.StringIO()
            argv = [
                "product_db", "--db", str(db_path), "match", str(input_path),
            ]
            with patch.object(sys, "argv", argv), redirect_stdout(stdout):
                exit_code = PRODUCT_DB.main()
            self.assertEqual(exit_code, 0)
            matches = json.loads(stdout.getvalue())
            self.assertEqual([item["key"] for item in matches], ["item-one"])

    def test_match_cli_rejects_unreadable_input_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_path = root / "products.json"
            db_path.write_text(
                json.dumps({"products": [{"key": "item-one", "asin": "B012345678"}]}),
                encoding="utf-8",
            )
            argv = [
                "product_db", "--db", str(db_path), "match", str(root / "missing.txt"),
            ]
            with patch.object(sys, "argv", argv), self.assertRaises(SystemExit):
                PRODUCT_DB.main()

    def test_decimal_comma_rate_is_accepted(self) -> None:
        self.assertEqual(PRODUCT_DB.numeric_values("35,5%", "gross_margin_range"), [35.5])
        PRODUCT_DB.validate_range_argument("35,5%", "gross_margin_range", as_rate=True)

    def test_malformed_numeric_arguments_are_rejected(self) -> None:
        for value in ["30%junk", "12oops", "1,2,3", "1..2"]:
            with self.subTest(value=value), self.assertRaises(SystemExit):
                PRODUCT_DB.numeric_values(value, "target_acos")
        with self.assertRaises(SystemExit):
            PRODUCT_DB.numeric_values("20-30%", "target_acos")
        self.assertEqual(
            PRODUCT_DB.numeric_values("20-30%", "gross_margin_range", maximum_items=2),
            [20.0, 30.0],
        )

    def test_lowercase_asin_updates_existing_uppercase_record(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            db_path.write_text(
                json.dumps({"products": [{"key": "item-one", "asin": "B012345678", "title": "Old"}]}),
                encoding="utf-8",
            )
            with redirect_stdout(io.StringIO()):
                PRODUCT_DB.cmd_upsert(
                    upsert_args(db_path, asin="b012345678", title="Updated")
                )
            data = json.loads(db_path.read_text(encoding="utf-8"))
            self.assertEqual(len(data["products"]), 1)
            self.assertEqual(data["products"][0]["key"], "item-one")
            self.assertEqual(data["products"][0]["asin"], "B012345678")
            self.assertEqual(data["products"][0]["title"], "Updated")
            self.assertFalse(db_path.with_suffix(".yaml").exists())

    def test_json_database_preserves_multiline_strings(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            data = {"products": [{
                "key": "item-one",
                "asin": "B012345678",
                "description": "first line\nsecond line",
            }]}
            PRODUCT_DB.save_db(db_path, data)
            self.assertEqual(
                json.loads(db_path.read_text(encoding="utf-8"))["products"][0]["description"],
                "first line\nsecond line",
            )
            self.assertFalse(db_path.with_suffix(".yaml").exists())

    def test_json_update_does_not_touch_an_unrelated_yaml_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_path = root / "products.json"
            unrelated_yaml_path = root / "products.yaml"
            unrelated_yaml_path.mkdir()
            with redirect_stdout(io.StringIO()):
                PRODUCT_DB.cmd_upsert(
                    upsert_args(db_path, key="item-one", asin="B012345678")
                )
            data = json.loads(db_path.read_text(encoding="utf-8"))
            self.assertEqual(data["products"][0]["key"], "item-one")
            self.assertTrue(unrelated_yaml_path.is_dir())

    def test_failed_atomic_replace_preserves_json_and_cleans_temp_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            original = {"products": [{"key": "original", "asin": "B012345678"}]}
            replacement = {"products": [{"key": "replacement", "asin": "B087654321"}]}
            db_path.write_text(json.dumps(original), encoding="utf-8")
            with patch.object(Path, "replace", side_effect=OSError("replace failed")):
                with self.assertRaises(OSError):
                    PRODUCT_DB.save_db(db_path, replacement)
            self.assertEqual(
                json.loads(db_path.read_text(encoding="utf-8")),
                original,
            )
            self.assertFalse(db_path.with_suffix(".json.tmp").exists())

    def test_load_db_accepts_utf8_bom_and_rejects_alpha_only_asin(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            db_path.write_text(
                json.dumps({"products": [{"key": "bom-item", "asin": "B012345678"}]}),
                encoding="utf-8-sig",
            )
            data = PRODUCT_DB.load_db(db_path)
            self.assertEqual([item["key"] for item in data["products"]], ["bom-item"])
            with self.assertRaises(SystemExit):
                PRODUCT_DB.cmd_upsert(upsert_args(db_path, key="bad", asin="TOOTHBRUSH"))

    def test_ambiguous_identifier_collision_stops(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            db_path.write_text(
                json.dumps({"products": [
                    {"key": "one", "asin": "B012345678"},
                    {"key": "two", "sku": "sku-2"},
                ]}),
                encoding="utf-8",
            )
            with self.assertRaises(SystemExit):
                PRODUCT_DB.cmd_upsert(
                    upsert_args(db_path, asin="b012345678", sku="SKU-2")
                )

    def test_alias_collision_is_rejected_without_changing_database(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            original = {"products": [
                {"key": "one", "asin": "B012345678", "aliases": ["shared-alias"]},
                {"key": "two", "asin": "B087654321", "aliases": []},
            ]}
            db_path.write_text(json.dumps(original), encoding="utf-8")
            with self.assertRaises(SystemExit):
                PRODUCT_DB.cmd_upsert(
                    upsert_args(db_path, key="two", alias=["shared-alias"])
                )
            self.assertEqual(json.loads(db_path.read_text(encoding="utf-8")), original)

    def test_zero_target_acos_and_cvr_are_rejected(self) -> None:
        for field in ["target_acos", "baseline_cvr"]:
            with self.subTest(field=field), self.assertRaises(SystemExit):
                PRODUCT_DB.validate_rate_argument("0", field)

    def test_missing_identifiers_are_not_treated_as_literal_none(self) -> None:
        self.assertEqual(PRODUCT_DB.product_identifiers({"key": "one", "sku": None}), ["one"])

    def test_duplicate_identifiers_are_rejected_when_database_is_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            db_path.write_text(json.dumps({"products": [
                {"key": "same", "asin": "B012345678"},
                {"key": "same", "asin": "B012345678"},
            ]}), encoding="utf-8")
            with self.assertRaises(SystemExit):
                PRODUCT_DB.load_db(db_path)

    def test_non_json_database_is_rejected_before_write(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.yaml"
            with self.assertRaises(SystemExit):
                PRODUCT_DB.save_db(db_path, {"products": [{"key": "one"}]})
            self.assertFalse(db_path.exists())

    def test_item_highlights_upsert_list_and_legacy_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            db_path.write_text(
                json.dumps({"products": [{"key": "legacy-one", "asin": "B012345678", "title": "Legacy Single Title"}]}),
                encoding="utf-8",
            )
            stdout = io.StringIO()
            argv = [
                "product_db",
                "--db",
                str(db_path),
                "upsert",
                "--key",
                "new-one",
                "--asin",
                "B087654321",
                "--title",
                "Example Compact Widget",
                "--item-highlights",
                "Waterproof outer shell, quiet low-power mode, tool-free mounting clip",
            ]
            with patch.object(sys, "argv", argv), redirect_stdout(stdout):
                self.assertEqual(PRODUCT_DB.main(), 0)
            record = json.loads(stdout.getvalue())
            self.assertEqual(
                record["item_highlights"],
                "Waterproof outer shell, quiet low-power mode, tool-free mounting clip",
            )

            list_stdout = io.StringIO()
            with patch.object(sys, "argv", ["product_db", "--db", str(db_path), "list"]), redirect_stdout(list_stdout):
                self.assertEqual(PRODUCT_DB.main(), 0)
            rows = {row["key"]: row for row in json.loads(list_stdout.getvalue())}
            self.assertIsNone(rows["legacy-one"]["item_highlights"])
            self.assertEqual(
                rows["new-one"]["item_highlights"],
                "Waterproof outer shell, quiet low-power mode, tool-free mounting clip",
            )

    def test_invalid_item_highlights_type_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "products.json"
            db_path.write_text(
                json.dumps({"products": [{"key": "bad", "asin": "B012345678", "item_highlights": 123}]}),
                encoding="utf-8",
            )
            with self.assertRaises(SystemExit):
                PRODUCT_DB.load_db(db_path)

    def test_prepare_and_finalize_consume_item_highlights_and_keep_legacy_working(self) -> None:
        prepare_spec = importlib.util.spec_from_file_location(
            "amazon_ads_prepare_highlights",
            SKILL_DIR / "scripts" / "prepare_amazon_analysis.py",
        )
        assert prepare_spec and prepare_spec.loader
        prepare_mod = importlib.util.module_from_spec(prepare_spec)
        prepare_spec.loader.exec_module(prepare_mod)

        finalize_spec = importlib.util.spec_from_file_location(
            "amazon_ads_finalize_highlights",
            SKILL_DIR / "scripts" / "finalize_amazon_report.py",
        )
        assert finalize_spec and finalize_spec.loader
        finalize_mod = importlib.util.module_from_spec(finalize_spec)
        finalize_spec.loader.exec_module(finalize_mod)

        new_product = {
            "key": "example-new-widget",
            "asin": "B087654321",
            "title": "Example Compact Desk Lamp, LED Reading Light",
            "item_highlights": "Touch dimmer control, quiet fanless driver, clamp desk mount",
            "target_acos": "30%",
            "average_order_value": "19.99-29.99",
            "gross_margin_range": "25-35%",
        }
        legacy_product = {
            "key": "example-legacy-widget",
            "asin": "B012345678",
            "title": "Example Legacy Desk Lamp with Flexible Neck and Metal Base",
            "target_acos": "32%",
            "average_order_value": "24.99-29.99",
            "gross_margin_range": "28-36%",
        }

        rel = prepare_mod.product_term_relevance("quiet fanless clamp desk mount", new_product)
        self.assertIn("quiet", rel["matched_tokens"])
        self.assertIn("clamp", rel["matched_tokens"])

        roots = {
            item["term"]
            for item in prepare_mod.build_root_protected_terms(
                new_product,
                {"status": "ok", "all_terms": []},
                {},
            )
        }
        self.assertIn("quiet fanless driver", roots)
        self.assertNotIn("quiet", prepare_mod.negative_root_phrases("quiet desk lamp", new_product))

        msg_new = prepare_mod.product_match_message("matched", prepare_mod.product_identity(new_product), [])
        self.assertIn("商品亮点=Touch dimmer control", msg_new)

        msg_legacy = prepare_mod.product_match_message("matched", prepare_mod.product_identity(legacy_product), [])
        self.assertNotIn("商品亮点=", msg_legacy)

        resolved = finalize_mod._resolve_product_fact(new_product, "product_facts.item_highlights")
        self.assertIn("quiet fanless driver", resolved)


if __name__ == "__main__":
    unittest.main()
