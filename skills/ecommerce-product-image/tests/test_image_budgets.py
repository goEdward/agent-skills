"""Synthetic offline tests for two independent byte budgets."""

import io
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
from recovery import preview, render_preview, review_jpeg


class ImageBudgets(unittest.TestCase):
    def test_wire_width_only_reduces_parallelism(self):
        route = {"origin": "https://example.invalid", "provider": "gemini"}
        requests = [
            ("key", route, None, None, range(n)) for n in (11_000_000, 10_000_000, 500)
        ]
        width = image_budget.batch_width
        self.assertEqual(width(requests, {}, 8), (1, ["combined_payload"]))
        self.assertEqual(width(requests[1:], {}, 2), (2, []))
        self.assertEqual(width(requests, {}, 1), (1, []))
        ledger = {
            "a": dict(route, status="unknown", started=1, acknowledged_charge=True)
        }
        self.assertEqual(width(requests[1:], ledger, 2)[0], 1)
        ledger["b"] = dict(route, status="candidate", started=2)
        self.assertEqual(width(requests[1:], ledger, 2)[0], 1)
        ledger["c"] = dict(route, status="candidate", started=3)
        self.assertEqual(width(requests[1:], ledger, 2)[0], 2)
        self.assertEqual(ledger["a"]["status"], "unknown")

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
                preview_budget.location(self.root),
                preview_budget.location(child / ".intake"),
            )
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

    def test_small_jpeg_reused_without_leaking_metadata(self):
        source = self.file.with_suffix(".jpg")
        photo = Image.new("RGB", (90, 50), "teal")
        photo.save(source, progressive=True)
        data = source.read_bytes()
        for detail in (False, True):
            self.assertEqual(
                render_preview(source, 1200, len(data), None, detail, False),
                (data, "jpg", [90, 50]),
            )
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "private"
        photo.save(source, exif=exif)
        result, _, size = render_preview(source, 1200, 300_000, None, False, False)
        self.assertEqual(size, [50, 90])
        self.assertNotIn(b"private", result)
        source.write_bytes(data + b"private")
        self.assertNotIn(
            b"private", render_preview(source, 1200, 300_000, None, False, False)[0]
        )

    def test_plain_png_reuse_and_native_alpha(self):
        from PIL.PngImagePlugin import PngInfo

        photo = Image.new("RGB", (100, 60), "teal")
        photo.save(self.file)
        data = self.file.read_bytes()
        plain = render_preview(self.file, 1600, 500_000, None, False, False)
        self.assertEqual(plain, (data, "png", [100, 60]))
        info = PngInfo()
        info.add_text("author", "private")
        photo.save(self.file, pnginfo=info)
        clean = render_preview(self.file, 1600, 500_000, None, False, False)
        self.assertNotIn(b"private", clean[0])
        photo.putalpha(64)
        photo.save(self.file)
        crop = (0, 0, 50, 30)
        native = render_preview(self.file, None, 3_000_000, crop, False, True)
        with Image.open(io.BytesIO(native[0])) as decoded:
            self.assertEqual(decoded.tobytes(), photo.crop(crop).tobytes())

    def test_preview_quality_steps_precede_resizing(self):
        from PIL.JpegImagePlugin import get_sampling

        pixels = np.random.default_rng(12).integers(50, 140, (300, 380), dtype=np.uint8)
        source = Image.fromarray(pixels).convert("RGB")
        for qualities in ((92, 90, 88, 85), (95, 92, 90, 88)):
            low = review_jpeg(source, qualities=qualities[-1:])
            self.assertGreater(
                len(review_jpeg(source, qualities=qualities[:1])), len(low)
            )
            data = review_jpeg(source, len(low), qualities)
            with Image.open(io.BytesIO(data)) as decoded:
                self.assertEqual(get_sampling(decoded), 0)
                self.assertEqual(decoded.size, source.size)
            reduced = review_jpeg(source, len(low) // 2, qualities)
            self.assertLessEqual(len(reduced), len(low) // 2)
            with Image.open(io.BytesIO(reduced)) as decoded:
                self.assertLess(decoded.width, source.width)

    def test_texture_preview_and_native_limit(self):
        source = Image.new("RGB", (3100, 500), "orange")
        source.save(self.file)
        save(
            self.root / "analysis/asset_manifest.json",
            {"files": {self.key: {"sha256": sha(self.file)}}},
        )
        row = preview(self.root, [self.key], texture=True)["previews"][0]
        self.assertEqual(max(row["size"]), 2560)
        self.assertLessEqual(row["bytes"], 1_500_000)
        with self.assertRaises(ValueError):
            preview(self.root, [self.key], texture=True, detail=True)
        with self.assertRaisesRegex(ValueError, "crop a smaller region"):
            render_preview(self.file, None, 32, None, False, True)

    def test_optimizer_failure_retries_same_quality(self):
        original = Image.Image.save
        calls = []

        def save_or_fail(image, buffer, fmt, **options):
            calls.append((options["quality"], options.get("optimize", False)))
            if options.get("optimize"):
                buffer.write(b"partial")
                raise OSError("optimizer failed")
            original(image, buffer, fmt, **options)

        with patch.object(Image.Image, "save", save_or_fail):
            data = review_jpeg(Image.new("RGB", (120, 120)))
        self.assertEqual(calls, [(92, True), (92, False)])
        self.assertTrue(data.startswith(b"\xff\xd8"))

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

    def test_priority_reference_survives_pressure_in_both_protocols(self):
        paths = [
            self.file.with_name(name + ".jpg")
            for name in ("primary", "secondary", "product")
        ]
        for i, path in enumerate(paths):
            pixels = np.random.default_rng(i).integers(
                0, 256, (1350, 1350), dtype=np.uint8
            )
            Image.fromarray(pixels).save(path, quality=95)
        sources = [
            image_budget.Source(p, p.stem, 1600, priority=i == 1)
            for i, p in enumerate(paths)
        ]
        for protocol in ("gemini", "gpt_image"):
            images, details = image_budget.initial(sources, {})
            original = images[1]
            excess = details[2]["bytes"] * 3 // 4
            image_budget.fit(
                sources,
                images,
                details,
                excess * 4 // 3 if protocol == "gemini" else excess,
                protocol,
            )
            self.assertEqual(details[1]["size"], [1350, 1350])
            self.assertIs(original, images[1])
            self.assertLess(details[0]["size"][0], 1350)
            self.assertGreaterEqual(details[2]["size"][0], 1024)
