"""Synthetic candidates only. No provider configuration, files or requests needed."""

import io
import random
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

if not find_spec("PIL"):
    raise unittest.SkipTest("Pillow required")
from PIL import Image, JpegImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from handoff import LIMIT, TARGET, compact, handoff, storyboard
from project import init, read, save, sha


class LocalCopies(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name) / "示例 空格"
        init(self.root)
        self.path = self.root / "source.png"

    def test_limit_and_png_optimization(self):
        image = Image.new("RGB", (1300, 1300), "blue")
        image.save(self.path, compress_level=0)
        original = self.path.read_bytes()
        self.assertGreater(len(original), LIMIT)
        with patch("handoff.LIMIT", len(original)):
            self.assertEqual(
                compact(self.path, list(image.size)), (original, "PNG", None)
            )
        result, fmt, quality = compact(self.path, list(image.size))
        self.assertEqual((fmt, quality), ("PNG", None))
        self.assertLessEqual(len(result), TARGET)
        with Image.open(io.BytesIO(result)) as out:
            self.assertEqual(out.tobytes(), image.tobytes())
        self.assertEqual(original, self.path.read_bytes())
        self.assertRaises(ValueError, compact, self.path, [12, 12])

    def test_jpeg_from_original_no_subsampling(self):
        image = Image.frombytes(
            "RGB", (256, 256), random.Random(7).randbytes(256 * 256 * 3)
        )
        image.convert("RGBA").save(self.path)
        original = self.path.read_bytes()
        with patch("handoff.LIMIT", 170000), patch("handoff.TARGET", 158000):
            data, fmt, quality = compact(self.path, [256, 256])
            self.assertLessEqual(len(data), 158000)
            self.assertEqual(fmt, "JPEG")
            self.assertLess(quality, 100)
            with Image.open(io.BytesIO(data)) as out:
                self.assertEqual(out.size, image.size)
                self.assertEqual(JpegImagePlugin.get_sampling(out), 0)
            previous = io.BytesIO()
            image.save(previous, "JPEG", quality=quality + 1, subsampling=0)
            self.assertGreater(previous.tell(), 158000)
            self.assertRaises(ValueError, compact, self.path, [256, 256], lossless=True)
            self.assertEqual(original, self.path.read_bytes())
            image.putalpha(128)
            image.save(self.path)
            self.assertRaises(ValueError, compact, self.path, [256, 256])

    def test_modes_and_invalid_candidate(self):
        root = self.root
        token = "a" * 64
        file = "candidates/live/MAIN-" + token + ".png"
        (root / file).parent.mkdir()
        Image.new("RGB", (400, 400), "red").save(root / file)
        entry = {
            "slot": "MAIN",
            "size": [400, 400],
            "file": file,
            "references": ["self_photos/front.png"],
            "sha256": sha(root / file),
            "status": "candidate",
        }
        save(root / "logs/live.json", {token: entry})
        save(
            root / "analysis/image_plan.json",
            {"shots": {"MAIN": {"kind": "main", "size": [400, 400]}}},
        )
        cfg = read(root / "settings.json")
        cfg.pop("review_mode")
        save(root / "settings.json", cfg)
        with patch("socket.socket", side_effect=AssertionError("offline only")):
            show = handoff(root, [token])
        self.assertEqual(show["review_mode"], "quick")
        first = show["files"][0]
        self.assertEqual(first["checks_requested"], [])
        with patch("handoff.compact", side_effect=AssertionError("cached")):
            self.assertEqual(handoff(root, [token]), show)
        Path(first["file"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "ready copy changed"):
            handoff(root, [token])
        Path(first["file"]).unlink()
        self.assertEqual(handoff(root, [token]), show)
        self.assertEqual(sha(Path(first["file"])), entry["sha256"])
        self.assertFalse((root / "analysis/decisions.json").exists())
        self.assertRaises(ValueError, handoff, root, [token], confirmation=" ")
        self.assertTrue(
            handoff(root, [token], checks=True)["files"][0]["checks_requested"]
        )
        self.assertEqual(handoff(root, [token]), show)
        for mode in ("standard", "strict"):
            save(root / "settings.json", dict(cfg, review_mode=mode))
            self.assertTrue(handoff(root, [token])["files"][0]["checks_requested"])
        self.assertIn(
            "full review",
            handoff(root, [token], checks=True)["files"][0]["checks_requested"],
        )
        with self.assertRaisesRegex(ValueError, "strict"):
            handoff(root, [token], confirmation="selected")
        save(
            root / "logs/live.json", {token: dict(entry, protected_pixels_match=False)}
        )
        self.assertRaises(ValueError, handoff, root, [token])
        save(root / "logs/live.json", {token: entry})
        save(root / "analysis/decisions.json", {token: {"verdict": "revise"}})
        self.assertRaises(ValueError, handoff, root, [token])
        (root / file).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "modified"):
            handoff(root, [token])

    def test_card_order_and_text(self):
        row = {
            "source": "front",
            "roles": {"back": "finish"},
            "source_role": "form",
            "edit_mask": {"file": "region.png"},
            "scene": "room",
            "layout": "center",
            "objective": "use",
        }
        request = {
            "slot": "PT01",
            "references": ["front", "back"],
            "edit_source": {"file": "target"},
            "edit_mask": "present",
            "prompt": "exact prompt",
        }
        card = read(Path(storyboard(self.root, {"shots": {"PT01": row}}, [request])))[0]
        self.assertEqual(
            card["inputs"],
            [
                ["target", "edit source"],
                ["input/front", "form"],
                ["input/back", "finish"],
                ["assets/masks/region.png", "edit mask"],
            ],
        )
        self.assertEqual(card["prompt"], "exact prompt")
