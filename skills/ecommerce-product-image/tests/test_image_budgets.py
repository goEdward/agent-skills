"""Synthetic offline tests for two independent byte budgets."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import numpy as np
    from PIL import Image
except ImportError as exc:
    raise unittest.SkipTest("requires image dependencies") from exc

import preview_budget
from project import init, read, save, sha
from providers import image_budget
from recovery import preview


class ImageBudgets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(
            patch.dict(
                os.environ,
                {"CODEX_THREAD_ID": "session-a", "IMAGE_PREVIEW_SESSION": ""},
            )
        )
        self.root = home / "sample"
        init(self.root)
        self.key = "self_photos/sample.png"
        self.file = self.root / "input" / self.key
        self.noise(self.file, 1000)
        save(
            self.root / "analysis/asset_manifest.json",
            {"files": {self.key: {"sha256": sha(self.file)}}},
        )

    @staticmethod
    def noise(file, width):
        pixels = np.random.default_rng(width).integers(
            0, 256, (800, width, 3), dtype=np.uint8
        )
        Image.fromarray(pixels).save(file)

    def test_accounting_and_no_path_on_overflow(self):
        item = {
            "sha256": "a" * 64,
            "input": "a",
            "source": "a",
            "file": "a.jpg",
            "bytes": 4,
        }
        scope = preview_budget.location(self.root)[0]
        save(scope / "budget.json", {"used": 19_999_992, "seen": {}})
        out = preview_budget.issue(self.root, [item], False)
        self.assertTrue(out["budget"]["warning"])
        self.assertEqual(out["budget"]["encoded_bytes"], 20_000_000)
        self.assertEqual(preview_budget.issue(self.root, [item], False)["bytes"], 0)
        self.assertEqual(
            preview_budget.issue(self.root, [item], True)["budget"]["encoded_bytes"],
            20_000_008,
        )
        save(scope / "budget.json", {"used": 29_999_992, "seen": {}})
        other = dict(item, sha256="b" * 64)
        out = preview_budget.issue(self.root, [item, other], False)
        self.assertEqual(out["budget"]["remaining"], 0)
        self.assertTrue(out["previews"][1]["blocked"])
        self.assertNotIn("file", out["previews"][1])
        self.assertEqual(preview_budget.issue(self.root, [item], True)["bytes"], 0)

    def test_sessions_share_projects_but_not_other_conversations(self):
        before = sha(self.file)
        result = preview(self.root, [self.key])
        self.assertLessEqual(result["bytes"], 500_000)
        self.assertEqual(
            result["budget"], preview_budget.usage(self.root.parent / "another")
        )
        self.assertEqual(preview(self.root, [self.key])["bytes"], 0)
        self.assertGreater(preview(self.root, [self.key], repeat=True)["bytes"], 0)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "session-b"}):
            self.assertEqual(preview_budget.usage(self.root)["encoded_bytes"], 0)
            self.assertGreater(preview(self.root, [self.key])["bytes"], 0)
        self.assertEqual(sha(self.file), before)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": ""}):
            child = self.root / "versions" / "new" / self.root.name
            self.assertEqual(
                preview_budget.location(self.root), preview_budget.location(child)
            )
            self.assertEqual(preview_budget.usage(child)["scope"], "task")

    def test_native_crop_and_detail(self):
        result = preview(self.root, [self.key], crop=[30, 50, 180, 130], native=True)
        row = result["previews"][0]
        self.assertEqual(row["size"], [150, 80])
        with (
            Image.open(self.file) as source,
            Image.open(self.root / row["file"]) as crop,
        ):
            self.assertEqual(crop.format, "PNG")
            self.assertEqual(crop.tobytes(), source.crop((30, 50, 180, 130)).tobytes())
        detail = preview(self.root, [self.key], detail=True)
        self.assertLessEqual(detail["bytes"], 800_000)
        self.assertGreater(detail["bytes"], 0)
        with self.assertRaises(ValueError):
            preview(self.root, [self.key] * 2, native=True)
        with patch("recovery.render_preview", side_effect=AssertionError):
            self.assertEqual(preview(self.root, [self.key], detail=True)["bytes"], 0)

    def test_priority_and_cache_isolation(self):
        primary = image_budget.Source(self.file, "primary", 3200)
        aux = self.file.with_name("aux.png")
        self.noise(aux, 970)
        sources = [primary, image_budget.Source(aux, "style", 2000)]
        cache = {}
        images, details = image_budget.initial(sources, cache)
        first = images[0]
        image_budget.fit(sources, images, details, 100_000, "gpt_image")
        self.assertIs(first, images[0])
        self.assertEqual(details[1]["format"], "image/jpeg")
        self.assertEqual(details[1]["size"], [970, 800])
        self.assertEqual(
            image_budget.initial(sources, cache)[1][1]["format"], "image/png"
        )

    def test_total_request_limit_compresses_the_auxiliary_first(self):
        from providers.live import payload

        primary_path = self.root / "input" / "primary.jpg"
        style_path = self.root / "input" / "style.jpg"
        rng = np.random.default_rng(314)
        Image.fromarray(rng.integers(0, 256, (2400, 2800, 3), dtype=np.uint8)).save(
            primary_path, quality=95, subsampling=0
        )
        Image.fromarray(rng.integers(0, 256, (2400, 2800, 3), dtype=np.uint8)).save(
            style_path, quality=95, subsampling=0
        )
        sources = [
            image_budget.Source(primary_path, "primary", 3200),
            image_budget.Source(style_path, "style", 2000),
        ]
        images, details = image_budget.initial(sources, {})

        def serialized():
            return payload("gpt_image", "fixture", "x" * 200, images)[1]

        before = serialized()
        self.assertGreater(len(before), 12_000_000)
        image_budget.fit(
            sources, images, details, len(before) - 12_000_000, "gpt_image"
        )
        after = serialized()
        self.assertLessEqual(len(after), 12_000_000)
        self.assertGreaterEqual(details[0]["size"][0], details[1]["size"][0])
        self.assertEqual(details[0]["role"], "primary")
        self.assertEqual(details[1]["role"], "style")
        self.assertGreater(len(after), 10_000_000)

    def test_never_resize_masked_target_or_flatten_alpha(self):
        src = image_budget.Source(self.file, "edit", None, True)
        images, details = image_budget.initial([src], {})
        with self.assertRaisesRegex(ValueError, "minimum detail"):
            image_budget.fit([src], images, details, 1, "gpt_image")
        self.assertEqual(details[0]["size"], [1000, 800])
        with Image.open(self.file) as im:
            im.putalpha(128)
            im.save(self.file)
        src = image_budget.Source(self.file, "primary", 3200)
        images, details = image_budget.initial([src], {})
        image_budget.fit([src], images, details, 250_000, "gemini")
        self.assertEqual(details[0]["format"], "image/png")
        self.assertLess(max(details[0]["size"]), 1000)
        self.assertEqual(
            read(self.root / "settings.json")["max_request_bytes"], 12_000_000
        )
