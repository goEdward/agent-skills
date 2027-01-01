"""Behavioral tests. Deliberately synthetic; no network, licensed photos or credentials."""

import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

missing = [m for m in ("PIL", "cv2", "numpy") if find_spec(m) is None]
if missing:
    raise unittest.SkipTest(
        "Image integration suite requires requirements.txt: " + ", ".join(missing)
    )
from PIL import Image, ImageDraw

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from product import locked
from project import asset, init, job, plan, prompt, read, save, scan, sha, snapshot
from providers import Adapter, Request, select
from studio import check, matte, render
from workflow import best, export, repair, review_version, simulate

OWN = "self_photos/item.png"


class Studio(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        from unittest.mock import patch

        self.root = Path(t.name) / "SKU-RED"
        self.enterContext(
            patch(
                "preview_budget.location",
                return_value=(self.root / "reports/preview", "task"),
            )
        )
        self.a = self.root / "analysis"
        self.file = self.a / "image_plan.json"
        init(self.root)
        self.make(OWN)

    def approve_scope(self, name, spec):
        from providers.preflight import scope

        save(
            self.a / "approval.json",
            {
                "scope": scope(self.root, name, spec),
                "identity": "sample",
                "storyboard": "sample",
                "consent": "offline",
            },
        )

    def test_image_notes_are_hash_bound_and_prevent_reanalysis(self):
        import numpy as np
        from image_notes import list_notes, note_image

        path = self.root / "input" / OWN
        manifest = {"files": {OWN: {"sha256": sha(path)}}}
        save(self.a / "asset_manifest.json", manifest)
        first = note_image(
            self.root,
            OWN,
            ["shape=round shell", "print=front logo"],
            ["underside"],
            "front and side photos, both visible",
        )
        self.assertFalse(first["already_recorded"])
        second = note_image(
            self.root, OWN, ["shape=changed after repeat"], [], "duplicate read"
        )
        self.assertTrue(second["already_recorded"])
        self.assertEqual(second["image"]["facts"]["shape"], "round shell")
        self.assertEqual(list_notes(self.root)["current"], 1)
        updated = note_image(
            self.root,
            OWN,
            ["material=matte plastic"],
            ["underside"],
            "reviewed existing notes",
            update=True,
        )
        self.assertEqual(updated["image"]["facts"]["material"], "matte plastic")
        notes = read(self.a / "visual_observations.json")
        self.assertNotIn("base64", str(notes).lower())
        Image.fromarray(np.full((420, 500, 3), 11, dtype=np.uint8)).save(path)
        manifest["files"][OWN]["sha256"] = sha(path)
        save(self.a / "asset_manifest.json", manifest)
        self.assertEqual(list_notes(self.root)["stale"], 1)
        newer = note_image(self.root, OWN, ["shape=round shell"], [], "new bytes")
        self.assertFalse(newer["already_recorded"])
        summary = list_notes(self.root)
        self.assertEqual(summary["current"], 1)
        self.assertEqual(summary["stale"], 1)

    def test_explicit_unlimited_is_distinct_from_missing_budget(self):
        from providers.preflight import within_budget

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "mock"
            init(root)
            self.assertFalse(within_budget(root, 1))
            save(
                root / "analysis/approval.json",
                {"unlimited_requests": "explicit test permission"},
            )
            self.assertTrue(within_budget(root, 100))
            cfg = read(root / "settings.json")
            cfg["budget"]["max_images_per_task"] = 2
            save(root / "settings.json", cfg)
            self.assertFalse(within_budget(root, 3))

    def test_browser_handoff(self):
        from references_inbox import canonical, ingest, links

        url = "https://amazon.com/title/dp/EXAMPLE001/ref/?source=sample"
        clean = "https://www.amazon.com/dp/EXAMPLE001"
        self.assertEqual(links(self.root, [url, clean]), [clean])
        self.assertRaises(
            ValueError, canonical, "https://amazon.com.example.org/dp/EXAMPLE001"
        )
        folder = self.root / "incoming"
        Image.new("RGB", (360, 360), "coral").save(folder / "one.png")
        rows = [
            {"section": s, "file": "one.png", "selected": True}
            for s in ("main", "gallery", "ads", "variation")
        ]
        page = {
            "url": clean,
            "current": clean,
            "status": "ok",
            "assets": rows,
            "variant_checked": False,
        }
        save(folder / "pages.json", [page])
        self.assertFalse(ingest(self.root)["added"])
        page.update(variant_checked=True, current=clean[:-1] + "2")
        save(folder / "pages.json", [page])
        self.assertFalse(ingest(self.root)["added"])
        page.update(current=clean)
        save(folder / "pages.json", [page])
        r = ingest(self.root)
        self.assertEqual(len(r["added"]), 1)
        self.assertEqual(len(r["skipped"]), 2)
        self.assertEqual(len(r["pages"][clean]["assets"]), 2)
        self.assertFalse(ingest(self.root)["added"])
        rows[0]["file"] = "../one.png"
        save(folder / "pages.json", [page])
        self.assertRaises(ValueError, ingest, self.root)

    def test_grouped_capture_cache(self):
        from references_inbox import cache_status, ingest, links

        urls = links(self.root, ["EXAMPLE001"])
        folder = self.root / "incoming"
        name = "EXAMPLE001/listing/front.png"
        row = {"section": "main", "file": name, "selected": True}
        page = {
            "url": urls[0],
            "current": urls[0],
            "status": "ok",
            "variant_checked": True,
            "assets": [row],
        }
        Image.new("RGB", (300, 300), "green").save(folder / name)
        save(folder / "pages.json", [page])
        file = ingest(self.root)["added"][0]
        self.assertEqual(cache_status(self.root, urls)[urls[0]]["verified_files"], 1)
        (self.root / "input/competitor_refs" / file).unlink()
        self.assertEqual(cache_status(self.root, urls)[urls[0]]["verified_files"], 0)
        for invalid in (
            "EXAMPLE002/listing/front.png",
            "EXAMPLE001/brand/front.png",
            "../front.png",
        ):
            row["file"] = invalid
            save(folder / "pages.json", [page])
            self.assertRaises(ValueError, ingest, self.root)

    def test_api_labels_and_main(self):
        from product import api_plan

        slot = self.bind()
        api_plan(self.root, [slot])
        self.assertIn("Pure white", prompt(self.root, slot, *job(self.root, slot)))
        self.edit(slot, approved_labels=["Example"])
        self.assertRaises(ValueError, prompt, self.root, slot, *job(self.root, slot))
        slot = self.bind(
            "dimensions", route="C", approved_labels=["12 in"], art_direction="side"
        )
        text = prompt(self.root, slot, *job(self.root, slot))
        self.assertIn("12 in", text)
        self.assertNotIn("No text", text)
        from providers.preflight import scope

        spec = {"model": "test", "base_url": "https://example.invalid"}
        before = scope(self.root, "gemini", spec)
        cfg = read(self.root / "settings.json")
        cfg["market"] = "Amazon DE"
        save(self.root / "settings.json", cfg)
        self.assertNotEqual(scope(self.root, "gemini", spec), before)
        self.assertIn("30,48 cm", prompt(self.root, slot, *job(self.root, slot)))

    def test_priority_is_not_consent_for_extra_images(self):
        from providers.live import directions

        for priority in ["hero", "important", "standard"]:
            self.assertEqual(directions({"priority": priority}), [""])
        self.assertEqual(len(directions({"priority": "hero"}, legacy=True)), 3)

    def test_local_measurement_axes_and_scene_instructions(self):
        slot = self.bind(
            "dimensions",
            route="C",
            art_direction="White chart",
            approved_labels=["5cm/1.97in"],
            display_units="original",
            camera="Overhead at 20 degrees",
            layout="Left aligned",
            measurement_lines=["vertical, rim to base"],
        )
        text = prompt(self.root, slot, *job(self.root, slot))
        for value in (
            "5cm/1.97in",
            "vertical, rim to base",
            "Overhead at 20 degrees",
            "Left aligned",
        ):
            self.assertIn(value, text)
        self.assertNotIn("US customary", text)
        self.edit(slot, measurement_lines=["width", "height"])
        self.assertRaises(ValueError, prompt, self.root, slot, *job(self.root, slot))

    def test_connection_retry_no_charge_and_stop(self):
        from unittest.mock import patch

        from providers import live
        from providers.task import usage

        spec = {
            "api_key_env": "TEST",
            "base_url": "https://example.invalid",
            "timeout_seconds": 120,
        }
        (self.root / "config.env").write_text("TEST=fixture", encoding="utf8")
        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 5
        save(self.root / "settings.json", cfg)
        reqs = [
            (
                str(i),
                {"slot": f"PT0{i}", "provider": "gpt_image"},
                spec,
                "/v1/images/edits",
                b"x",
                [10, 10],
                "",
                "multipart/form-data; boundary=example",
            )
            for i in range(2)
        ]
        with (
            patch.object(live, "PRIVATE", self.root),
            patch.object(live.http.client, "HTTPSConnection") as client,
            patch("providers.preflight.validate_batch"),
        ):
            conn = client.return_value
            conn.connect.side_effect = TimeoutError
            results = {}
            live.dispatch(self.root, reqs, results, 1)
            self.assertEqual(conn.connect.call_count, 2)
            self.assertEqual(client.call_args.kwargs["timeout"], 10)
            conn.request.assert_not_called()
            self.assertEqual(results["0"]["status"], "not_sent")
            self.assertNotIn("1", results)
            self.assertEqual(usage(self.root)["used"], 0)
            self.assertEqual(
                len(list((self.root / "logs/connections").glob("*.json"))), 1
            )
            conn.connect.side_effect = [TimeoutError, None]
            conn.getresponse.side_effect = TimeoutError
            live.dispatch(self.root, reqs, {}, 1)
            conn.sock.settimeout.assert_called_once_with(120)
            conn.request.assert_called_once()
            self.assertEqual(usage(self.root)["used"], 1)
            self.assertEqual(usage(self.root)["unknown"], 1)
            live.acknowledge(self.root, ["0"], "accepted unknown fee")
            self.assertEqual(usage(self.root)["used"], 1)
            self.assertRaises(ValueError, live.dispatch, self.root, reqs, {}, 1)

    def test_fallback_only_before_post_and_only_if_authorized(self):
        import base64
        import io
        from argparse import Namespace
        from unittest.mock import patch

        from product import api_series
        from providers import live

        origin = "https://example.invalid"
        save(
            self.root / "rights.json",
            {OWN: {"sha256": sha(self.root / "input" / OWN), "upload_to": origin}},
        )
        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 1
        cfg["allow_upload"] = True
        save(self.root / "settings.json", cfg)
        slot = self.bind(route="C")
        args = Namespace(
            command="generate",
            slot=slot,
            provider="gemini",
            fallback="gpt_image",
            submit=None,
            brief=True,
        )
        buf = io.BytesIO()
        Image.new("RGB", (1024, 1024), "white").save(buf, "PNG")
        response = {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]}

        def profile(name):
            return name, {
                "base_url": origin,
                "model": "fixture",
                "timeout_seconds": 120,
            }

        with (
            patch.object(live, "profile", side_effect=profile),
            patch.object(
                live,
                "send",
                side_effect=[live.NotSent("connect", TimeoutError(), 2), response],
            ) as send,
        ):
            with patch("product.series", wraps=live.series) as previews:
                view = api_series(self.root, args)
                self.assertEqual(previews.call_count, 2)
            args.submit = view["preview"]
            self.approve_scope("gemini", profile("gemini")[1])
            self.assertRaises(ValueError, api_series, self.root, args)
            send.assert_not_called()
            path = self.a / "approval.json"
            a = read(path)
            a.update(
                fallback_consent="explicit",
                fallback_scope=view["fallback"]["scope"],
                fallback_preview=view["fallback"]["preview"],
            )
            save(path, a)
            # Exhausting both connections must release reservations without sending.
            with patch.object(
                live, "send", side_effect=live.NotSent("connect", TimeoutError(), 2)
            ) as offline:
                stopped = api_series(self.root, args)
                self.assertEqual(offline.call_count, 2)
                self.assertEqual(stopped["results"][slot]["status"], "not_sent")
                self.assertEqual(stopped["task"]["used"], 0)
            with patch("handoff.compact", side_effect=OSError("local file failure")):
                result = api_series(self.root, args)
            self.assertIn("handoff_error", result["results"][slot])
            self.assertEqual(result["provider"], "gpt_image")
            self.assertEqual(result["results"][slot]["status"], "candidate")
            self.assertEqual(result["task"]["used"], 1)
            self.assertEqual(send.call_count, 2)

    def test_provider_413_is_not_a_connection_retry(self):
        from unittest.mock import patch

        from providers import live

        request = (
            "test",
            {"slot": "PT01"},
            {},
            "/v1/images/edits",
            b"test",
            [1000, 1000],
            "",
            "multipart/form-data; boundary=example",
        )
        with patch.object(
            live, "send", side_effect=live.ProviderError(413, "too large")
        ) as send:
            result = live.execute(self.root, request, permit=live._CHECKED)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(result["http_status"], 413)
            self.assertEqual(result["status"], "unknown")
            self.assertIn("STOP", result["action"])

    def test_attempts_follow_documented_purpose_and_edit_source(self):
        from providers.task import check_batch, usage

        child = self.root / "versions" / "next" / self.root.name
        init(child)
        for folder in (self.root, child):
            cfg = read(folder / "settings.json")
            cfg["budget"]["max_images_per_task"] = 20
            save(folder / "settings.json", cfg)
        first, other = "A-PLUS-01", "A-PLUS-02"
        fit = {"purpose_id": "fit", "evidence": "approved size guide"}
        save(self.file, {"shots": {first: fit}})
        positions = check_batch(
            self.root,
            [
                (t, {"slot": s})
                for t, s in zip("abc", (first, first + "~2", first + "~3"))
            ],
        )
        save(
            self.root / "logs/live.json",
            {
                t: dict(meta, slot=first, status="candidate")
                for t, meta in positions.items()
            },
        )
        different = {"purpose_id": "care", "evidence": "verified instructions"}
        save(self.file, {"shots": {first: different}})
        save(
            child / "analysis/image_plan.json",
            {
                "shots": {
                    first: different,
                    other: dict(fit, headline="New headline"),
                }
            },
        )
        check_batch(child, [("d", {"slot": first})])
        self.assertEqual(usage(child)["available"], 17)
        for root, request in [
            (self.root, {"slot": first}),
            (child, {"slot": other}),
            (child, {"slot": first, "edit_source": {"token": "a"}}),
        ]:
            with self.assertRaisesRegex(ValueError, "reached 3"):
                check_batch(root, [("d", request)])
        save(
            child / "analysis/image_plan.json",
            {"shots": {first: {"purpose_id": "care"}}},
        )
        with self.assertRaisesRegex(ValueError, "evidence"):
            check_batch(child, [("d", {"slot": first})])

    def test_unknown_history_and_explicit_number_mapping_keep_attempt_limit(self):
        from providers.task import check_batch

        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 10
        save(self.root / "settings.json", cfg)
        save(
            self.root / "logs/live.json",
            {t: {"slot": "PT01", "status": "candidate"} for t in "abc"},
        )
        save(self.root / "reports/provenance.json", {"mapping": {"PT02": "PT01 prior"}})
        save(
            self.file,
            {
                "shots": {
                    s: {"purpose_id": "care", "evidence": "photo"}
                    for s in ("PT01", "PT02")
                }
            },
        )
        for slot in ("PT01", "PT02"):
            with self.assertRaisesRegex(ValueError, "reached 3"):
                check_batch(self.root, [("d", {"slot": slot})])

    def test_shared_budget_counts_versions_and_unique_pilots(self):
        from providers.task import account, check_batch, task_lock, usage

        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 5
        save(self.root / "settings.json", cfg)
        child = self.root / "versions" / "revision" / self.root.name
        init(child)
        parent = {
            "a": {"slot": "PT01", "status": "candidate", "started": 10, "elapsed": 5},
            "b": {"slot": "PT01", "status": "candidate", "started": 12, "elapsed": 4},
        }
        save(self.root / "logs/live.json", parent)
        save(
            child / "logs/live.json",
            {
                "a": parent["a"],
                "c": {
                    "slot": "PT01~2",
                    "status": "candidate",
                    "started": 20,
                    "elapsed": 2,
                },
            },
        )
        account(child, persist=True)
        self.assertEqual(usage(child)["remaining"], 2)
        self.assertEqual(usage(self.root)["request_timing"]["active_seconds"], 8)
        with self.assertRaisesRegex(ValueError, "reassess"):
            check_batch(child, [("d", {"slot": "PT01"})])
        with self.assertRaisesRegex(ValueError, "shared request budget"):
            check_batch(child, [(k, {"slot": "PT02"}) for k in "def"])
        with task_lock(child), self.assertRaises(ValueError), task_lock(self.root):
            pass

    def test_english_export_and_actual_encoded_limit(self):
        from unittest.mock import patch

        import numpy as np
        from project import image_filename
        from providers import live

        cfg = read(self.root / "settings.json")
        self.assertEqual(cfg["max_request_bytes"], 12_000_000)
        cfg.update(
            filename_keywords="Travel / Coffee Mug",
            allow_upload=True,
            max_request_bytes=1_500_000,
        )
        save(self.root / "settings.json", cfg)
        self.assertEqual(image_filename(self.root, 2), "travel-coffee-mug-02.jpg")
        file = self.root / "input" / OWN
        Image.fromarray(
            np.random.default_rng(11).integers(0, 256, (1700, 1800, 3), dtype=np.uint8)
        ).save(file)
        origin = "https://example.invalid"
        save(
            self.root / "rights.json", {OWN: {"sha256": sha(file), "upload_to": origin}}
        )
        slot = self.bind(route="C")
        for name in ["gemini", "gpt_image"]:
            with patch.object(
                live,
                "profile",
                return_value=(name, {"base_url": origin, "model": "fixture"}),
            ):
                request = live.prepare(self.root, slot, name)
                self.assertLessEqual(len(request[4]), 1_500_000)
                self.assertTrue(len(request[4]) > 100000)

    def test_history_encoding_v2_and_whole_request_limit(self):
        from unittest.mock import patch

        import numpy as np
        from providers import live

        origin = "https://example.invalid"
        cfg = read(self.root / "settings.json")
        cfg.update(allow_upload=True, max_request_bytes=1_500_000)
        save(self.root / "settings.json", cfg)
        file = self.root / "input" / OWN
        Image.fromarray(
            np.random.default_rng(4).integers(0, 256, (950, 1200, 3), dtype=np.uint8)
        ).save(file)
        save(
            self.root / "rights.json", {OWN: {"sha256": sha(file), "upload_to": origin}}
        )
        slot = self.bind(route="C")
        ledger = self.root / "logs/live.json"
        with patch.object(
            live,
            "profile",
            return_value=("gpt_image", {"base_url": origin, "model": "fixture"}),
        ):
            old = live._prepare(self.root, slot, "gpt_image", False, {}, 2, {})
            save(ledger, {old[0]: dict(old[1], status="candidate")})
            self.assertEqual(live.prepare(self.root, slot)[0], old[0])
            save(ledger, {})
            for limit in (12_000_000, 16_000_000):
                cfg["max_request_bytes"] = limit
                save(self.root / "settings.json", cfg)
                request = live.prepare(self.root, slot)
                self.assertEqual(request[1]["encoded_inputs"][0]["size"], [1200, 950])
                self.assertLessEqual(len(request[4]), limit)
            cfg["max_request_bytes"] = 16_000_001
            save(self.root / "settings.json", cfg)
            self.assertRaises(ValueError, live.prepare, self.root, slot)

    def test_retry_only_before_post(self):
        from unittest.mock import patch

        from providers import live

        spec = {
            "api_key_env": "FIXTURE",
            "base_url": "https://example.invalid",
            "timeout_seconds": 300,
        }
        (self.root / "config.env").write_text("FIXTURE=test", encoding="utf8")
        with (
            patch.object(live, "PRIVATE", self.root),
            patch.object(live.http.client, "HTTPSConnection") as client,
        ):
            conn = client.return_value
            conn.connect.side_effect = [TimeoutError, None]
            conn.getresponse.side_effect = TimeoutError
            self.assertRaises(
                ValueError, live.send, spec, "/v1beta/models/example", b"{}"
            )
            client.assert_not_called()
            self.assertRaises(
                TimeoutError,
                live.send,
                spec,
                "/v1beta/models/example",
                b"{}",
                permit=live._CHECKED,
            )
            self.assertEqual(conn.connect.call_count, 2)
            conn.request.assert_called_once()
            conn.sock.settimeout.assert_called_once_with(300)
            self.assertEqual(client.call_args.kwargs["timeout"], 10)

    def relay_edit(self):
        from unittest.mock import patch

        from providers import live
        from revisions import revise

        origin = "https://relay.example"
        conf = read(SKILL / "config/providers.example.json")
        for spec in conf["providers"].values():
            spec["base_url"] = origin
        save(self.root / "providers.json", conf)
        self.enterContext(patch.object(live, "PRIVATE", self.root))
        cfg = read(self.root / "settings.json")
        cfg["allow_upload"] = True
        cfg["budget"]["max_images_per_task"] = 5
        save(self.root / "settings.json", cfg)
        save(
            self.root / "rights.json",
            {OWN: {"sha256": sha(self.root / "input" / OWN), "upload_to": origin}},
        )
        slot = self.bind("lifestyle", route="C", size=[512, 512])
        token = "a" * 64
        path = self.root / "candidates/live" / f"{slot}-{token}.png"
        path.parent.mkdir(exist_ok=True)
        Image.new("RGB", (512, 512), "red").save(path)
        save(
            self.root / "logs/live.json",
            {
                token: {
                    "slot": slot,
                    "status": "candidate",
                    "provider": "gemini",
                    "model": conf["providers"]["gemini"]["model"],
                    "origin": origin,
                    "file": path.relative_to(self.root).as_posix(),
                    "size": [512, 512],
                    "references": [OWN],
                    "sha256": sha(path),
                }
            },
        )
        revise(
            self.root,
            slot,
            [("scene", "change wall")],
            base=token,
            upload_to=origin,
            keep=["product geometry"],
        )
        return slot, token, origin, conf

    def test_hard_mask_is_explicit_and_never_dropped(self):
        import json
        from unittest.mock import patch

        from providers import live, masks
        from revisions import revise

        slot, token, origin, conf = self.relay_edit()
        path = self.root / "assets/masks/region.png"
        caps = conf["providers"]["gemini"]["capabilities"]

        def bind_mask(region):
            region.save(path)
            revise(
                self.root, slot, [], base=token, upload_to=origin, hard_mask=path.name
            )

        with patch.object(live, "send") as send:
            region = Image.new("L", (512, 512))
            region.putpixel((0, 0), 255)
            bind_mask(region)
            self.assertRaises(ValueError, live.prepare, self.root, slot)
            caps["hard_mask_edit"] = True
            save(self.root / "providers.json", conf)
            for wrong in (
                Image.new("L", (512, 512)),
                region.crop((0, 0, 511, 512)),
                Image.new("RGBA", (512, 512), (255, 255, 255, 0)),
            ):
                bind_mask(wrong)
                self.assertRaises(ValueError, live.prepare, self.root, slot)
            region.putpixel((1, 1), 120)
            bind_mask(region)
            self.assertRaises(ValueError, live.prepare, self.root, slot)
            region.putpixel((1, 1), 0)
            bind_mask(region)
            for alt in ("gemini_2_1", "gpt_image"):
                self.assertRaises(ValueError, live.prepare, self.root, slot, alt)
            req = live.prepare(self.root, slot)
            self.assertEqual(
                req[3], "/v1beta/models/gemini-nano-banana-3:generateContent"
            )
            parts = json.loads(req[4])["contents"][0]["parts"]
            self.assertEqual(req[1]["image_size"], "512")
            self.assertEqual(parts[1]["imageMetadata"]["referenceType"], "BASE_IMAGE")
            self.assertNotIn("imageMetadata", parts[2])
            self.assertEqual(parts[3]["imageMetadata"]["referenceType"], "MASK")
            self.assertEqual(parts[3]["inlineData"]["mimeType"], "image/png")
            self.assertIn("only white pixels", parts[0]["text"])
            self.assertNotIn("transparent mask", parts[0]["text"])
            returned = Image.new("RGBA", (512, 512), "red")
            returned.putpixel((0, 0), (0, 0, 0, 255))
            self.assertTrue(masks.protected_pixels_match(req[4], returned))
            returned.putpixel((1, 1), (0, 0, 0, 255))
            self.assertFalse(masks.protected_pixels_match(req[4], returned))
            self.assertFalse(
                masks.protected_pixels_match(req[4], returned.resize((600, 600)))
            )
            path.write_bytes(b"changed")
            self.assertRaises(ValueError, live.prepare, self.root, slot)
            revise(self.root, slot, [], clear_mask=True)
            self.assertNotIn(
                "edit_mask", live.prepare(self.root, slot, "gemini_2_1")[1]
            )
            send.assert_not_called()

    def test_hard_mask_mismatch_stays_out_of_selection(self):
        import base64
        from io import BytesIO
        from unittest.mock import patch

        from providers import live
        from recovery import decide
        from revisions import restore, revise

        slot, token, origin, conf = self.relay_edit()
        spec = conf["providers"]["gemini"]
        spec["capabilities"]["hard_mask_edit"] = True
        save(self.root / "providers.json", conf)
        region = Image.new("L", (512, 512))
        region.putpixel((0, 0), 255)
        region.save(self.root / "assets/masks/test.png")
        revise(self.root, slot, [], base=token, upload_to=origin, hard_mask="test.png")
        self.approve_scope("gemini", spec)
        buf = BytesIO()
        Image.new("RGB", (512, 512), "cyan").save(buf, "PNG")
        part = {"inlineData": {"data": base64.b64encode(buf.getvalue()).decode()}}
        response = {"candidates": [{"content": {"parts": [part]}}]}
        with patch.object(live, "send", return_value=response):
            preview = live.series(self.root, [slot])
            result = live.series(self.root, [slot], submit=preview["preview"])
        edited = preview["requests"][0]["token"]
        self.assertFalse(result["results"][slot]["protected_pixels_match"])
        self.assertRaises(ValueError, live.choose, self.root, edited, "synthetic")
        self.assertRaises(ValueError, restore, self.root, edited)
        verdict = decide(self.root, edited, "pass", "synthetic")
        self.assertEqual(verdict["verdict"], "regression")

    def test_licensed_target_one_shot_with_only_relay_gpt(self):
        import base64
        from argparse import Namespace
        from unittest.mock import patch

        from product import api_series
        from providers import live
        from revisions import stage_licensed
        from selection import verify_selection

        key = "competitor_refs/sample.png"
        self.make(key, "green")
        save(
            self.a / "competitor_analysis.json",
            {
                "studies": [
                    {
                        "asset": key,
                        "buyer_question": "what?",
                        "new_design": "licensed target",
                    }
                ]
            },
        )
        slot, _, origin, conf = self.relay_edit()
        self.edit(slot, use_style=False, use_product_pilot=False)
        spec = conf["providers"]["gpt_image"]
        target = self.root / "input" / key
        grant = {
            "slot": slot,
            "asset": key,
            "sha256": sha(target),
            "upload_to": origin,
            "model": spec["model"],
            "commercial_edit": True,
            "upload_approved": True,
            "evidence": "single mock edit",
            "photos": [OWN],
            "changes": {"print": "use photo"},
            "keep": ["framing"],
        }
        path = self.a / "licensed_edits.json"
        with patch.object(live, "send") as send:
            for field, invalid in (
                ("slot", "PT99"),
                ("asset", OWN),
                ("sha256", "x"),
                ("upload_to", "https://other.example"),
                ("model", "other"),
                ("commercial_edit", False),
                ("upload_approved", False),
                ("evidence", " "),
                ("photos", [key]),
                ("changes", {"bad key": "wrong"}),
                ("artwork", [{"region": "outside grant"}]),
                ("keep", "wrong"),
            ):
                save(path, {slot: dict(grant, **{field: invalid})})
                self.assertRaises(ValueError, stage_licensed, self.root, slot)
            save(path, {slot: grant})
            stage_licensed(self.root, slot)
            for provider in [None, "gemini", "gpt_image_2_5"]:
                self.assertRaises(ValueError, live.prepare, self.root, slot, provider)
            args = Namespace(
                command="generate",
                slot=slot,
                provider="gpt_image",
                fallback=None,
                submit=None,
                brief=True,
            )
            preview = api_series(self.root, args)
            req = preview["requests"][0]
            self.assertEqual(req["edit_source"]["file"], "input/" + key)
            self.assertEqual(req["endpoint"], "/v1/images/edits")
            self.assertEqual(
                [i["role"] for i in req["encoded_inputs"]], ["edit", "primary"]
            )
            self.approve_scope("gpt_image", spec)
            args.submit = preview["preview"]
            save(path, {slot: dict(grant, changes={"print": "different"})})
            self.assertRaises(ValueError, api_series, self.root, args)
            send.assert_not_called()
            save(path, {slot: grant})
            # Match the synthetic response's aspect to the requested square.
            import io

            sample = io.BytesIO()
            Image.new("RGB", (512, 512), "green").save(sample, "PNG")
            send.return_value = {
                "data": [{"b64_json": base64.b64encode(sample.getvalue()).decode()}]
            }
            result = api_series(self.root, args)
            self.assertEqual(result["results"][slot]["status"], "candidate")
            self.assertEqual(send.call_args.args[1], "/v1/images/edits")
            ledger = read(self.root / "logs/live.json")
            verify_selection(self.root, req["token"], ledger, read(self.file), {})
            from providers.task import check_batch

            self.assertRaisesRegex(
                ValueError, "single-use", check_batch, self.root, [("f" * 64, req)]
            )
            self.assertEqual(send.call_count, 1)

    def test_same_relay_edit_switch_preserves_base_and_budget(self):
        import base64
        from argparse import Namespace
        from unittest.mock import patch

        from product import api_series
        from providers import live

        slot, token, origin, conf = self.relay_edit()
        args = Namespace(
            command="generate",
            slot=slot,
            provider="gemini",
            fallback="gemini_2_1",
            submit=None,
            brief=True,
        )
        with patch.object(live, "send") as send:
            for route, model in (
                ("gemini_2_1", "gemini-nano-banana-2.1"),
                ("gpt_image_2_5", "gpt-image-2.5-sunburst"),
                ("gpt_image", "gpt-image-2.6-sunburst"),
            ):
                args.fallback = route
                view = api_series(self.root, args)
                other = view["fallback"]["request"]
                self.assertEqual(other["model"], model)
                self.assertEqual(other["edit_source"]["token"], token)
                self.assertEqual(other["corrections"], {"scene": "change wall"})
                self.assertEqual(other["origin"], origin)
            conf["providers"]["gpt_image"]["base_url"] = "https://other.example"
            save(self.root / "providers.json", conf)
            self.assertRaises(ValueError, api_series, self.root, args)
            conf["providers"]["gpt_image"]["base_url"] = origin
            save(self.root / "providers.json", conf)
            args.submit = view["preview"]
            self.approve_scope("gemini", conf["providers"]["gemini"])
            self.assertRaises(ValueError, api_series, self.root, args)
            send.assert_not_called()
            path = self.a / "approval.json"
            save(
                path,
                dict(
                    read(path),
                    fallback_scope=view["fallback"]["scope"],
                    fallback_preview=view["fallback"]["preview"],
                    fallback_consent="same relay, same edit",
                ),
            )
            raw = (self.root / other["edit_source"]["file"]).read_bytes()
            send.side_effect = [
                live.NotSent("connect", TimeoutError(), 2),
                {"data": [{"b64_json": base64.b64encode(raw).decode()}]},
            ]
            result = api_series(self.root, args)
            self.assertEqual(result["model"], "gpt-image-2.6-sunburst")
            self.assertEqual(send.call_args.args[1], "/v1/images/edits")
            self.assertEqual(result["task"]["used"], 2)
            entry = read(self.root / "logs/live.json")[other["token"]]
            self.assertEqual(entry["edit_source"]["token"], token)

    def test_edit_does_not_retry_an_unknown_response(self):
        from argparse import Namespace
        from unittest.mock import patch

        from product import api_series
        from providers import live

        slot, _, _, conf = self.relay_edit()
        args = Namespace(
            command="generate",
            slot=slot,
            provider="gemini",
            fallback="gemini_2_1",
            submit=None,
            brief=True,
        )
        view = api_series(self.root, args)
        self.approve_scope("gemini", conf["providers"]["gemini"])
        path = self.a / "approval.json"
        save(
            path,
            dict(
                read(path),
                fallback_scope=view["fallback"]["scope"],
                fallback_preview=view["fallback"]["preview"],
                fallback_consent="same relay",
            ),
        )
        args.submit = view["preview"]
        with patch.object(live, "send", side_effect=live.ProviderError(429)) as send:
            result = api_series(self.root, args)
            self.assertEqual(result["results"][slot]["status"], "unknown")
            self.assertEqual(send.call_count, 1)
            self.assertEqual(result["task"]["used"], 2)

    def test_continuous_same_shot_edits(self):
        import base64
        import json
        from unittest.mock import patch

        from providers import live
        from revisions import revise

        origin = "https://example.invalid"
        cfg = read(self.root / "settings.json")
        cfg["allow_upload"] = True
        cfg["budget"]["max_images_per_task"] = 6
        save(self.root / "settings.json", cfg)
        save(
            self.root / "rights.json",
            {OWN: {"sha256": sha(self.root / "input" / OWN), "upload_to": origin}},
        )
        slot = self.bind(
            "lifestyle", route="C", scene="obsolete styling", repair="obsolete fix"
        )
        token = "a" * 64
        path = self.root / "candidates/live" / f"{slot}-{token}.png"
        path.parent.mkdir(exist_ok=True)
        Image.new("RGB", (500, 500), "seagreen").save(path)
        record = {
            "slot": slot,
            "status": "candidate",
            "file": path.relative_to(self.root).as_posix(),
            "origin": origin,
            "size": [500, 500],
            "sha256": sha(path),
            "references": [OWN],
        }
        ledger = self.root / "logs/live.json"
        save(ledger, {token: record})
        changes = [("material", "flat sheet"), ("finish", "light blue")]
        self.assertRaises(
            ValueError,
            revise,
            self.root,
            slot,
            changes,
            base=token,
            upload_to="https://other.invalid",
        )
        save(ledger, {token: dict(record, slot="PT02")})
        self.assertRaises(
            ValueError, revise, self.root, slot, changes, base=token, upload_to=origin
        )
        save(ledger, {token: record})
        revise(self.root, slot, changes, base=token, upload_to=origin, keep=["framing"])
        for name in ("gemini", "gpt_image"):
            spec = {"model": "fixture", "base_url": origin}
            with (
                patch.object(live, "profile", return_value=(name, spec)),
                patch.object(live, "send") as send,
            ):
                revise(self.root, slot, [("finish", "light blue")])
                first = live.series(self.root, [slot])
                revise(self.root, slot, [("finish", "deep blue")])
                self.assertRaises(
                    ValueError, live.series, self.root, [slot], submit=first["preview"]
                )
                wave = live.series(self.root, [slot])
                self.assertEqual(len(wave["requests"]), 1)
                request = wave["requests"][0]
                self.assertEqual(request["edit_source"]["token"], token)
                self.assertEqual(request["references"], [OWN])
                for phrase in ("deep blue", "flat sheet", "framing"):
                    self.assertIn(phrase, request["prompt"])
                for phrase in ("light blue", "obsolete"):
                    self.assertNotIn(phrase, request["prompt"])
                expected = live.encode_image(path, 7250000, None)["inlineData"]["data"]
                live_req = live.prepare(self.root, slot)
                body = live_req[4]
                if name == "gemini":
                    parts = json.loads(body)["contents"][0]["parts"]
                    self.assertEqual(parts[1]["inlineData"]["data"], expected)
                    self.assertEqual(len(parts), 3)
                else:
                    self.assertEqual(body.count(b'name="image[]"'), 2)
                    self.assertLess(
                        body.index(base64.b64decode(expected)),
                        body.index(b"reference-2."),
                    )
                if name == "gpt_image":
                    region = Image.new("RGBA", (500, 500), "white")
                    region.putpixel((10, 10), (255, 255, 255, 0))
                    mask = self.root / "assets/masks/sample.png"
                    region.save(mask)
                    self.edit(
                        slot,
                        edit_mask={
                            "file": mask.name,
                            "upload_to": origin,
                            "sha256": sha(mask),
                            "target_sha256": sha(path),
                        },
                    )
                    self.assertRaises(ValueError, live.prepare, self.root, slot)
                    spec["capabilities"] = {"mask_edit": True}
                    masked = live.prepare(self.root, slot)
                    self.assertIn(b'name="mask"', masked[4])
                    mask.write_bytes(b"altered")
                    self.assertRaises(ValueError, live.prepare, self.root, slot)
                send.assert_not_called()
        attempts = {
            str(i): {"edit_source": {"token": token}, "slot": slot} for i in range(3)
        }
        with self.assertRaisesRegex(ValueError, "edit limit"):
            live.dispatch(self.root, [live_req], attempts, 1)
        path.write_bytes(b"tampered")
        self.assertRaises(ValueError, revise, self.root, slot, changes)

    def test_locked_pilot_on_both_providers(self):
        import base64
        import json
        from io import BytesIO
        from unittest.mock import patch

        from providers import live

        origin = "https://example.invalid"
        cfg = read(self.root / "settings.json")
        cfg["allow_upload"] = True
        cfg["budget"]["max_images_per_task"] = 8
        save(self.root / "settings.json", cfg)
        save(
            self.root / "rights.json",
            {OWN: {"sha256": sha(self.root / "input" / OWN), "upload_to": origin}},
        )
        pilot = self.bind("lifestyle", route="C", priority="standard")
        design = read(self.file)
        for slot in ("PT02", "PT03"):
            design["shots"][slot] = dict(
                design["shots"][pilot], scene="new scene " + slot
            )
        save(self.file, design)
        slots = [pilot, "PT02", "PT03"]
        path = self.a / "series_reviews.json"
        buf = BytesIO()
        Image.new("RGB", (500, 500), "cyan").save(buf, "PNG")
        data = base64.b64encode(buf.getvalue()).decode()
        for provider in ("gemini", "gpt_image"):
            save(path, {})
            spec = {"model": "fixture", "base_url": origin}
            response = {
                "data": [{"b64_json": data}],
                "candidates": [
                    {"content": {"parts": [{"inlineData": {"data": data}}]}}
                ],
            }
            with (
                patch.object(live, "profile", return_value=(provider, spec)),
                patch.object(live, "send", return_value=response) as send,
            ):
                self.edit(pilot, redesign_reason="compare two authorized providers")
                self.edit("PT02", redesign_reason="compare providers")
                self.edit("PT03", redesign_reason="compare providers")
                self.approve_scope(provider, spec)
                first = live.series(self.root, slots)
                live.series(self.root, slots, submit=first["preview"])
                gate = live.series(self.root, slots)["review_required"][0]
                token = gate["token"]
                approval = dict(
                    gate,
                    approved=True,
                    notes="verified",
                    anchor_for="listing",
                    upload_to=origin,
                )
                for changes in (
                    {"approved": False},
                    {"sha256": "changed"},
                    {"upload_to": "https://other.invalid"},
                ):
                    save(path, {token: dict(approval, **changes)})
                    self.assertRaises(ValueError, live.prepare, self.root, "PT02")
                save(path, {token: approval})
                self.assertEqual(live.prepare(self.root, pilot)[0], token)
                wave = live.series(self.root, slots)
                self.assertEqual(len(wave["requests"]), 2)
                for req in wave["requests"]:
                    self.assertEqual(req["references"], [OWN])
                    self.assertEqual(req["visual_anchor"]["token"], token)
                    self.assertIn("Image 2 is the approved", req["prompt"])
                body = live.prepare(self.root, "PT02")[4]
                if provider == "gemini":
                    parts = json.loads(body)["contents"][0]["parts"]
                    self.assertEqual(len(parts), 3)
                    self.assertNotEqual(parts[1], parts[2])
                else:
                    self.assertEqual(body.count(b'name="image[]"'), 2)
                ledger = read(self.root / "logs/live.json")
                outgoing = live.prepare(self.root, "PT02")
                altered = list(outgoing)
                altered[4] = outgoing[4].replace(b"Image 2", b"Image 9", 1)
                with self.assertRaisesRegex(ValueError, "payload changed"):
                    live.dispatch(self.root, [tuple(altered)], ledger, 1)
                self.assertRaises(ValueError, live.execute, self.root, outgoing)
                self.assertRaises(
                    ValueError, live.dispatch, self.root, [outgoing], {}, 1
                )
                save(path, {})
                from argparse import Namespace

                from product import api_series

                args = Namespace(
                    command="generate", slot="PT02", provider=provider, submit=None
                )
                with self.assertRaisesRegex(ValueError, "approve pilot"):
                    api_series(self.root, args)
                skipped = live.prepare(self.root, "PT02")
                with self.assertRaisesRegex(ValueError, "missing approved pilot"):
                    live.dispatch(self.root, [skipped], ledger, 1)
                save(path, {token: approval})
                send.assert_called_once()
                live.series(self.root, slots, submit=wave["preview"])
                child = wave["requests"][0]["token"]
                from recovery import decide
                from revisions import revise

                before_revision = read(self.file)
                revise(
                    self.root,
                    "PT02",
                    [("tone", "reduce glare")],
                    base=child,
                    upload_to=origin,
                )
                edit = api_series(self.root, args)["requests"][0]
                self.assertEqual(edit["edit_source"]["token"], child)
                self.assertEqual(edit["visual_anchor"]["token"], token)
                self.assertEqual(edit["references"], [OWN])
                self.assertIn("Image 3 is the approved", edit["prompt"])
                if provider == "gemini":
                    def switched(route, spec=spec):
                        if route == "gpt_image":
                            return route, dict(spec, model="gpt-fixture")
                        return "gemini", spec

                    with patch.object(live, "profile", side_effect=switched):
                        args.fallback = "gpt_image"
                        self.assertRaises(ValueError, api_series, self.root, args)
                        save(path, {token: dict(approval, edit_models=["gpt-fixture"])})
                        alt = api_series(self.root, args)["fallback"]["request"]
                        self.assertEqual(alt["edit_source"], edit["edit_source"])
                        self.assertEqual(alt["visual_anchor"], edit["visual_anchor"])
                        self.assertRaises(ValueError, live.prepare, self.root, "PT03", "gpt_image")
                        args.fallback = None
                    save(path, {token: approval})
                decide(self.root, child, "regression", "lost an earlier correction")
                self.assertRaisesRegex(
                    ValueError, "stable edit source", api_series, self.root, args
                )
                save(self.file, before_revision)
                save(
                    path,
                    {
                        child: dict(
                            approval,
                            sha256=read(self.root / "logs/live.json")[child]["sha256"],
                        )
                    },
                )
                self.assertRaises(ValueError, live.prepare, self.root, "PT03")
                save(path, {token: approval})
                (self.root / wave["requests"][0]["visual_anchor"]["file"]).write_bytes(
                    b"changed"
                )
                self.assertRaises(ValueError, live.prepare, self.root, "PT02")

    def test_feature_certainty_and_board(self):
        from shutil import copyfile

        from collection_review import board
        from features import update
        from image_notes import note_image
        from providers.preflight import scope

        scan(self.root)
        note_image(
            self.root,
            OWN,
            ["shape=flat sheet"],
            [],
            "verified outline",
            origin="owner",
            form="original",
            match="exact",
            use="product",
            trust=["shape"],
        )
        slot = self.bind(
            "lifestyle",
            route="C",
            art_direction="soft",
            fact_keys=["shape"],
            photo_shape="flat sheet",
        )
        spec = {"model": "fixture", "base_url": "https://example.invalid"}
        before = scope(self.root, "gemini", spec)
        update(self.root, "shape", "five units", "approximate", "user estimate", "user")
        self.assertNotEqual(scope(self.root, "gemini", spec), before)
        text = prompt(self.root, slot, *job(self.root, slot))
        self.assertIn("approximately five units", text)
        self.assertNotIn("shape: flat sheet", text)
        update(self.root, "shape", "private notes", "unknown", "insufficient", "user")
        self.assertNotIn(
            "private notes", prompt(self.root, slot, *job(self.root, slot))
        )
        update(self.root, "shape", "flat sheet", "confirmed", OWN, "photo")
        self.assertIn("flat sheet", prompt(self.root, slot, *job(self.root, slot)))
        plan_data = read(self.file)
        plan_data["shots"]["PT02"] = plan_data["shots"][slot]
        save(self.file, plan_data)
        folder = self.root / "candidates/selection"
        folder.mkdir()
        with Image.open(self.root / "input" / OWN) as im:
            im.convert("RGB").save(folder / (slot + ".jpg"))
        copyfile(folder / (slot + ".jpg"), folder / "PT02.jpg")
        report = board(self.root)
        self.assertIn("features.shape", report["attention"])
        self.assertIn("collection.distinct_scenes", report["attention"])
        self.assertIn("duplicate:PT01/PT02", report["attention"])

    def test_preview_resume_and_rollback(self):
        from recovery import decide, preview, resume
        from revisions import restore

        slot = self.bind("lifestyle", route="C")
        plan_data = read(self.file)
        folder = self.root / "candidates/live"
        folder.mkdir()
        entries = {}
        for i, token in enumerate(("a" * 64, "b" * 64)):
            path = folder / f"{slot}-{token}.png"
            Image.effect_noise((1500, 1200), 100).save(path)
            entries[token] = {
                "slot": slot,
                "file": path.relative_to(self.root).as_posix(),
                "status": "candidate",
                "sha256": sha(path),
                "corrections": {"tone": "dark"} if not i else {},
            }
            save(
                self.root / "reports/recipes" / (token + ".json"),
                {
                    "profile": plan_data["profile"],
                    "shot": dict(plan_data["shots"][slot], scene=str(i)),
                },
            )
        ledger = self.root / "logs/live.json"
        save(ledger, dict(entries, pending={"status": "unknown", "slot": "PT02"}))
        before = sha(ledger)
        result = preview(self.root, [slot, OWN])
        self.assertLessEqual(result["bytes"], 600000)
        self.assertEqual(preview(self.root, [slot])["bytes"], 0)
        self.assertRaises(ValueError, preview, self.root, [slot] * 3)
        self.assertEqual(
            preview(self.root, [slot], crop=[0, 0, 160, 240])["previews"][0]["size"],
            [160, 240],
        )
        self.assertRaises(ValueError, preview, self.root, [slot], crop=[-2, 0, 12, 20])
        self.assertEqual(resume(self.root)["review"], [slot])
        decide(self.root, "a" * 64, "pass", "accurate")
        self.assertRaises(
            ValueError, decide, self.root, "b" * 64, "pass", "missing previous feature"
        )
        verdict = decide(self.root, "b" * 64, "regression", "color drift", ["tone"])
        self.assertEqual(verdict["restore"], "a" * 64)
        restored = resume(self.root)["slots"][slot]
        self.assertEqual(restored["current"], "a" * 64)
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(restored["latest"], "b" * 64)
        self.assertEqual(read(self.file)["shots"][slot]["scene"], "0")
        self.assertRaises(ValueError, restore, self.root, "b" * 64)
        self.assertEqual(len(resume(self.root)["unknown"]), 1)
        self.assertEqual(sha(ledger), before)
        path.write_bytes(b"broken")
        self.assertEqual(resume(self.root)["damaged"], ["b" * 64])

    def test_approved_switch_with_reference(self):
        import base64
        from argparse import Namespace
        from io import BytesIO
        from unittest.mock import patch

        from product import api_series
        from providers import live

        origin = "https://example.invalid"
        save(
            self.root / "rights.json",
            {OWN: {"sha256": sha(self.root / "input" / OWN), "upload_to": origin}},
        )
        cfg = read(self.root / "settings.json")
        cfg["allow_upload"] = True
        cfg["budget"]["max_images_per_task"] = 2
        save(self.root / "settings.json", cfg)
        slot = self.bind(route="C")
        ledger = self.root / "logs/live.json"
        save(ledger, {"prior": {"status": "unknown", "provider": "gemini"}})
        args = Namespace(
            command="series", slots=[slot], provider="gpt_image", submit=None
        )
        buf = BytesIO()
        sample = Image.new("RGB", (1000, 1000), "white")
        ImageDraw.Draw(sample).rectangle((50, 50, 950, 950), fill="blue")
        sample.save(buf, "PNG")
        response = {"data": [{"b64_json": base64.b64encode(buf.getvalue()).decode()}]}
        with (
            patch.object(
                live,
                "profile",
                return_value=("gpt_image", {"model": "fixture", "base_url": origin}),
            ),
            patch.object(live, "send", return_value=response) as send,
        ):
            self.assertRaises(ValueError, api_series, self.root, args)
            live.reserve_switch(self.root, ["prior"], "explicit test approval")
            args.brief = True
            preview = api_series(self.root, args)
            self.assertNotIn("prompt", preview["requests"][0])
            self.assertIn("prompt", read(self.root / preview["details"])[0])
            card = read(Path(preview["storyboard"]))[0]
            self.assertEqual(card["prompt"], read(self.root / preview["details"])[0]["prompt"])
            self.assertEqual(card["inputs"][0][0], "input/" + OWN)
            args.submit = preview["preview"]
            approval = {
                "scope": "wrong",
                "identity": "fixture",
                "storyboard": "one",
                "consent": "test",
            }
            save(self.a / "approval.json", approval)
            self.assertRaises(ValueError, api_series, self.root, args)
            send.assert_not_called()
            save(self.a / "approval.json", dict(approval, scope=preview["scope"]))
            result = api_series(self.root, args)["results"][slot]
            self.assertEqual(result["status"], "candidate")
            self.assertEqual(send.call_args.args[1], "/v1/images/edits")
            self.assertIn(b"image[]", send.call_args.args[2])
            from zipfile import ZipFile

            from handoff import handoff

            token = result["token"]
            ready = Path(result["ready"]["file"])
            self.assertEqual(ready.read_bytes(), (self.root / result["file"]).read_bytes())
            self.assertFalse((self.root / "reports/collection").exists())
            self.assertFalse((self.a / "series_reviews.json").exists())
            package = handoff(self.root, [token], confirmation="user selected first")
            with ZipFile(package["archive"]) as z:
                self.assertEqual(z.namelist(), [ready.name])
                self.assertEqual(z.read(ready.name), ready.read_bytes())
            self.assertFalse((self.a / "decisions.json").exists())
            self.assertEqual(read(ledger)["prior"]["status"], "unknown")
            self.assertEqual(len(read(ledger)), 2)
            args.submit = None
            self.assertTrue(api_series(self.root, args)["review_required"])
            send.assert_called_once()
            from product import board, deliver

            live.choose(self.root, preview["requests"][0]["token"], "fixture")
            self.assertRaises(ValueError, deliver, self.root)
            report = self.root / "reports/collection" / board(self.root)["review"]
            review = read(report)
            review.update(scores=dict.fromkeys(review["scores"], 95), notes="checked")
            review["items"][slot].update(
                identity=True, facts=True, style=True, evidence="fixture"
            )
            save(report, review)
            output = Path(deliver(self.root)["directory"]) / "sku-red-01.jpg"
            self.assertEqual(
                sha(output), sha(self.root / "candidates/selection/MAIN.jpg")
            )
            self.edit(slot, scene="changed")
            self.assertRaises(ValueError, deliver, self.root)
            self.assertRaises(ValueError, handoff, self.root, [token], confirmation="old")
            send.assert_called_once()

    def test_independent_listing_designs(self):
        self.reference_plan(["lifestyle", "lifestyle", "detail"])
        self.assertEqual(plan(self.root), ["PT01", "PT02"])
        f = self.a / "competitor_analysis.json"
        d = read(f)
        d["designs"] = [
            {
                "kind": "lifestyle",
                "scene": "Original studio",
                "objective": "Show scale",
                "layout": "offset",
                "inspired_by": [v["asset"] for v in d["studies"]],
            }
        ]
        save(f, d)
        self.assertEqual(plan(self.root), ["PT01"])
        row = read(self.file)["shots"]["PT01"]
        self.assertEqual(len(row["inspired_by"]), 3)
        self.assertEqual(row["priority"], "hero")
        self.assertNotIn("Kitchen", str(row))
        d["studies"][0]["use"] = False
        save(f, d)
        self.assertRaises(ValueError, plan, self.root)

    def test_aplus_append_and_proofs(self):
        from aplus import module_plan, proof

        self.bind()
        before = read(self.file)["shots"]
        slots = module_plan(self.root, ["full", "dual", "carousel"], separate=True)
        self.assertEqual(len(slots), 10)
        self.assertEqual(read(self.file)["shots"]["MAIN"], before["MAIN"])
        self.assertRaises(ValueError, module_plan, self.root)
        folder = self.root / "candidates/selection"
        folder.mkdir(exist_ok=True)
        for slot in slots:
            self.edit(
                slot,
                ready=True,
                alt='item "demo" 2.54 cm',
                headline="<test>",
                body="25.4 cm",
            )
            row = job(self.root, slot)[1]
            self.assertEqual(row["tier"], "premium")
            Image.new("RGB", tuple(row["size"]), "crimson").save(
                folder / (slot + ".jpg")
            )
        out = Path(proof(self.root)["directory"])
        for device in ("desktop", "mobile"):
            html = (out / (device + ".html")).read_text(encoding="utf8")
            self.assertIn("&lt;test&gt;", html)
            self.assertIn("10 in", html)
            self.assertIn("1 in", html)
            self.assertNotIn(" cm", html)
            self.assertEqual(read(out / "copy.json")[slots[0]]["body"], "10 in")
            self.assertEqual(html.count("<article>"), 6)
            self.assertIn('src="' + device + "/A-PLUS-", html)
        self.assertIn('src="desktop/A-PLUS-03.jpg"', html)
        original = out / "desktop" / (slots[0] + ".jpg")
        previous = sha(original)
        Image.new("RGB", (1464, 600), "blue").save(folder / (slots[0] + ".jpg"))
        (folder / (slots[-1] + ".jpg")).unlink()
        self.assertRaises(ValueError, proof, self.root)
        self.assertEqual(sha(original), previous)
        self.assertEqual(list(out.parent.iterdir()), [out])
        self.edit(slots[0], size=[600, 600])
        self.assertRaises(ValueError, job, self.root, slots[0])

    def test_aplus_basic_and_opt_in(self):
        from aplus import module_plan

        self.bind()
        self.assertNotIn("A-PLUS", str(read(self.file)))
        slots = module_plan(self.root, ["four", "overlay"], "basic")
        self.edit(slots[0], ready=True)
        self.assertEqual(job(self.root, slots[0])[1]["size"], [220, 200])
        self.assertEqual(read(self.file)["shots"][slots[-1]]["ratio"], "4:1")
        self.assertEqual(plan(self.root, ["main"]), ["MAIN"])
        self.assertIn(slots[0], read(self.file)["shots"])

    def test_aplus_default_four_and_local_estimate(self):
        from aplus_design import estimate

        self.bind()
        self.assertEqual(estimate(self.root, [], "premium")["requests_by_module"], [1] * 4)
        result = estimate(self.root, ["full", "full", "full"], "premium", separate=True)
        self.assertEqual(result["first_pass_requests"], 6)
        self.assertEqual(result["files"], 6)
        self.assertFalse(result["submitted"])
        self.assertNotIn("A-PLUS-01", read(self.file)["shots"])
        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 2
        save(self.root / "settings.json", cfg)
        short = estimate(self.root, ["full", "full", "full"], "premium")
        self.assertEqual(short["gap"], 1)
        self.assertFalse(short["submitted"])

    def test_aplus_outline_recomposes_risky_panels_and_checks_motifs(self):
        from aplus import module_plan

        self.bind()
        rows = [
            {"question": "What is included?", "takeaway": "Five different items",
             "evidence": "approved five-item photo", "visual": "spread of five designs",
             "layout": "spread", "motifs": ["heart", "bow", "puppy", "camera", "strawberry"]},
            {"question": "How to apply?", "takeaway": "Four simple steps",
             "evidence": "verified application instructions", "visual": "numbered steps",
             "layout": "steps", "people": "none"},
        ]
        save(self.root / "analysis/aplus-outline.json", rows)
        slots = module_plan(self.root, outline=True)
        self.assertEqual(len(slots), 4)
        plan_data = read(self.file)["shots"]
        self.assertEqual([plan_data[s]["device"] for s in slots], ["desktop", "mobile", "desktop", "mobile"])
        self.assertTrue(all(not plan_data[s].get("shared_mobile") for s in slots))
        self.edit(slots[0], ready=True, alt="five distinct motifs")
        text = prompt(self.root, slots[0], *job(self.root, slots[0]))
        self.assertIn("Never clone motifs as filler", text)
        self.assertIn("strawberry", text)
        rows[0]["motifs"][-1] = "heart"
        save(self.root / "analysis/aplus-outline.json", rows)
        with self.assertRaisesRegex(ValueError, "repeated motifs"):
            module_plan(self.root, outline=True, append=True)

    def test_live_variants_multi_photo_wide(self):
        import base64
        import json
        from io import BytesIO
        from unittest.mock import patch

        from aplus import module_plan
        from providers import live

        extra = "self_photos/macro.png"
        self.make(extra, "purple")
        competitor = "competitor_refs/layout.png"
        self.make(competitor, "gold")
        studies_path = self.a / "competitor_analysis.json"
        studies = read(studies_path)
        studies["studies"].append(
            {
                "asset": competitor,
                "kind": "lifestyle",
                "use": True,
                "scene": "synthetic reference",
                "layout": "synthetic layout",
            }
        )
        save(studies_path, studies)
        origin = "https://example.invalid"
        save(
            self.root / "rights.json",
            {
                **{
                    k: {"sha256": sha(self.root / "input" / k), "upload_to": origin}
                    for k in (OWN, extra)
                },
                competitor: {
                    "sha256": sha(self.root / "input" / competitor),
                    "upload_approved": True,
                    "approval_evidence": "synthetic user approval",
                    "upload_to": origin,
                },
            },
        )
        cfg = read(self.root / "settings.json")
        self.assertEqual(cfg["budget"]["max_parallel_requests"], 8)
        cfg.update(allow_upload=True)
        cfg["budget"]["max_images_per_task"] = 3
        save(self.root / "settings.json", cfg)
        self.bind()
        slot = module_plan(self.root, ["full"], separate=True)[0]
        self.edit(
            slot,
            source=OWN,
            roles={extra: "Finish only", competitor: "Authorized layout reference"},
            route="D",
            ready=True,
            art_direction="Side light",
            variants=["Wide view", "Side angle", "Close finish"],
            fact_keys=[],
            reference=competitor,
        )
        buf = BytesIO()
        Image.new("RGB", (1680, 720), "navy").save(buf, "PNG")
        mock = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "inlineData": {
                                    "data": base64.b64encode(buf.getvalue()).decode()
                                }
                            }
                        ]
                    }
                }
            ]
        }
        with (
            patch.object(
                live,
                "profile",
                return_value=("gemini", {"model": "sample", "base_url": origin}),
            ),
            patch.object(live, "send", return_value=mock) as send,
        ):
            with self.assertRaisesRegex(ValueError, "competitors are for local analysis"):
                live.series(self.root, [slot], "fast")
            send.assert_not_called()
            from argparse import Namespace

            from product import api_series

            with self.assertRaisesRegex(
                ValueError, "competitors are for local analysis"
            ):
                api_series(self.root, Namespace(command="generate", slot=slot))
            self.edit(slot, roles={extra: "Finish only"})
            peek = live.series(self.root, [slot], "fast")
            self.assertEqual(peek["parallel"], 3)
            self.assertEqual(len({r["prompt"] for r in peek["requests"]}), 3)
            self.assertEqual(peek["requests"][0]["references"], [OWN, extra])
            self.assertIn("shape: fixture", peek["requests"][0]["prompt"])
            self.assertIn("Image 2: Finish only", peek["requests"][0]["prompt"])
            self.approve_scope("gemini", {"model": "sample", "base_url": origin})
            self.assertRaisesRegex(
                ValueError,
                "one pilot",
                live.series,
                self.root,
                [slot],
                "fast",
                submit=peek["preview"],
            )
            send.assert_not_called()
            first = live.series(self.root, [slot])
            live.series(self.root, [slot], submit=first["preview"])
            gate = live.series(self.root, [slot])["review_required"][0]
            save(
                self.a / "series_reviews.json",
                {
                    gate["token"]: dict(
                        gate,
                        approved=True,
                        notes="verified",
                        anchor_for="aplus",
                        upload_to=origin,
                    )
                },
            )
            wave = live.series(self.root, [slot])
            done = live.series(self.root, [slot], submit=wave["preview"])
            self.assertEqual(send.call_count, 3)
            body = json.loads(send.call_args.args[-2])
            self.assertEqual(
                body["generationConfig"]["imageConfig"]["aspectRatio"], "21:9"
            )
            self.assertEqual(len(body["contents"][0]["parts"]), 4)
            self.assertEqual(send.call_args.args[-1], "application/json")
            for rec in done["results"].values():
                self.assertEqual(rec["native_size"], [1680, 720])
                self.assertEqual(rec["size"], [1464, 600])
            token = wave["requests"][-1]["token"]
            self.assertEqual(
                live.choose(self.root, token, "scale and finish checked")["slot"], slot
            )
            self.assertEqual(
                len(live.series(self.root, [slot], "fast")["completed"]), 3
            )
            self.assertEqual(send.call_count, 3)
            self.edit(slot, scene="different shot")
            self.assertRaises(ValueError, live.choose, self.root, token, "changed")
            self.assertRaises(ValueError, live.series, self.root, [slot], "fast")
        self.assertRaises(ValueError, live.unpack, "gemini", mock)
        self.assertRaises(ValueError, live.directions, {"variants": ["same", " Same "]})

    def test_local_selection_for_proof(self):
        from aplus import module_plan, proof
        from providers.live import choose

        self.bind()
        slots = module_plan(self.root, ["dual"])
        for slot in slots:
            self.edit(slot, ready=True, alt="a test panel")
            with self.assertRaisesRegex(ValueError, "choose"):
                proof(self.root)
            v = render(self.root, slot)
            self.assertEqual(choose(self.root, v, "check shape")["slot"], slot)
        self.assertTrue(
            (
                Path(proof(self.root)["directory"]) / "desktop" / (slot + ".jpg")
            ).is_file()
        )
        self.edit(slot, scene="a different use")
        self.assertRaises(ValueError, choose, self.root, v, "stale")

    def test_reference_limit_and_dimensions(self):
        more = [f"self_photos/view{i}.png" for i in range(3)]
        for i, k in enumerate(more):
            self.make(k, (10 + i, 48, 70, 255))
        slot = self.bind("lifestyle", route="D", roles=dict.fromkeys(more, "side"))
        self.assertRaises(ValueError, job, self.root, slot)
        self.edit(
            slot,
            roles={more[0]: "texture", more[1]: "side"},
            art_direction="Window",
            fact_keys=[],
        )
        state, row = job(self.root, slot)
        state["facts"]["width"] = "40 cm"
        self.assertIn("width: 40 cm", prompt(self.root, slot, state, row))

    def test_live_photo_permission(self):
        import base64
        from io import BytesIO

        from PIL.PngImagePlugin import PngInfo
        from providers.live import encode

        path = self.root / "input" / OWN
        meta = PngInfo()
        meta.add_text("Private", "exclude")
        with Image.open(path) as im:
            im.load()
            im.save(path, pnginfo=meta)
        origin = "https://example.invalid"
        state = {"hashes": {OWN: sha(path)}, "rights": {}}
        self.assertRaises(ValueError, encode, self.root, state, OWN, origin)
        state["rights"][OWN] = {"sha256": sha(path), "upload_to": origin}
        self.assertRaises(ValueError, encode, self.root, state, OWN, origin + "/other")
        part = encode(self.root, state, OWN, origin)
        with Image.open(
            BytesIO(base64.b64decode(part["inlineData"]["data"]))
        ) as cleaned:
            self.assertNotIn("Private", cleaned.info)
        state["hashes"]["competitor_refs/copy.png"] = sha(path)
        self.assertRaises(ValueError, encode, self.root, state, OWN, origin)

    def test_generation(self):
        import base64
        from unittest.mock import patch

        from providers import live

        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 3
        cfg["allow_upload"] = True
        save(self.root / "settings.json", cfg)
        slot = self.bind("lifestyle")
        conf = read(SKILL / "config/providers.example.json")
        for name, entry in conf["providers"].items():
            entry.update(
                enabled=True,
                protocol=name,
                model="fixture",
                auth={"type": "bearer"},
                base_url="https://example.invalid",
            )
        save(self.root / "providers.json", conf)
        from io import BytesIO

        buf = BytesIO()
        Image.new("RGB", (512, 512)).save(buf, "PNG")
        data = base64.b64encode(buf.getvalue()).decode()
        with (
            patch.object(live, "PRIVATE", self.root),
            patch.object(live, "send") as send,
        ):
            self.edit(slot, route="C")
            self.assertRaises(ValueError, live.generate, self.root, slot)
            self.edit(slot, route="B")
            preview = live.generate(self.root, slot)
            self.assertEqual(preview["provider"], "gemini")
            self.assertRaises(ValueError, live.generate, self.root, slot, None, "wrong")
            send.assert_not_called()
            send.return_value = {
                "candidates": [{"content": {"parts": [{"inlineData": {"data": data}}]}}]
            }
            token = preview["preview"]
            self.approve_scope("gemini", conf["providers"]["gemini"])
            self.assertRaisesRegex(
                ValueError,
                "original product",
                live.generate,
                self.root,
                slot,
                submit=token,
            )
            send.assert_not_called()
            save(
                self.root / "rights.json",
                {
                    OWN: {
                        "sha256": sha(self.root / "input" / OWN),
                        "upload_to": "https://example.invalid",
                    }
                },
            )
            slot = self.bind(
                "lifestyle", route="C", redesign_reason="mock provider comparison"
            )
            self.approve_scope("gemini", conf["providers"]["gemini"])
            token = live.generate(self.root, slot)["preview"]
            result = live.generate(self.root, slot, submit=token)
            with Image.open(self.root / result["file"]) as candidate:
                self.assertEqual(candidate.size, (500, 500))
            with Image.open(self.root / result["native_file"]) as original:
                self.assertEqual(original.size, (512, 512))
            self.assertFalse(result["upscaled"])
            self.assertEqual(result, live.generate(self.root, slot, submit=token))
            send.assert_called_once()
            self.assertIn("generateContent", send.call_args.args[1])
            self.edit(slot, size=read(self.root / "settings.json")["size"])
            other = live.generate(self.root, slot, "gpt_image")
            send.return_value = {"data": [{"b64_json": data}]}
            self.approve_scope("gpt_image", conf["providers"]["gpt_image"])
            gpt = live.generate(self.root, slot, "gpt_image", other["preview"])
            self.assertTrue(gpt["upscaled"])
            with Image.open(self.root / gpt["file"]) as candidate:
                self.assertEqual(candidate.size, (2000, 2000))
            self.assertEqual(send.call_args.args[1], "/v1/images/edits")
            self.edit(slot, scene="different")
            token = live.generate(self.root, slot)["preview"]
            send.side_effect = TimeoutError
            self.approve_scope("gemini", conf["providers"]["gemini"])
            self.assertRaises(ValueError, live.generate, self.root, slot, None, token)
            self.assertEqual(
                live.generate(self.root, slot, submit=token)["status"], "unknown"
            )
            self.assertEqual(send.call_count, 3)

    def test_gpt_edit_payload_contains_authorized_product_reference(self):
        from providers import live

        conf = read(SKILL / "config/providers.example.json")
        conf["providers"]["gpt_image"].update(
            base_url="https://example.invalid", model="gpt-image-test"
        )
        save(self.root / "providers.json", conf)
        origin = "https://example.invalid"
        cfg = read(self.root / "settings.json")
        cfg["allow_upload"] = True
        save(self.root / "settings.json", cfg)
        slot = self.bind("lifestyle", route="C")
        save(
            self.root / "rights.json",
            {OWN: {"sha256": sha(self.root / "input" / OWN), "upload_to": origin}},
        )
        plan(self.root, ["lifestyle"])
        slot = next(iter(read(self.file)["shots"]))
        self.edit(slot, source=OWN, route="C", ready=True)
        from unittest.mock import patch

        with patch.object(live, "PRIVATE", self.root):
            token, info, _, path, body, _, text, content_type = live.prepare(
                self.root, slot, "gpt_image"
            )
        self.assertEqual(path, "/v1/images/edits")
        self.assertIn("multipart/form-data; boundary=", content_type)
        self.assertIn(b'name="model"', body)
        self.assertIn(b"gpt-image-test", body)
        self.assertIn(b'name="image[]"', body)
        self.assertIn(b"Content-Type: image/png", body)
        self.assertEqual(info["references"], [OWN])
        self.assertTrue(token and text)

    def test_live_series_coordinator(self):
        import time
        from threading import Lock
        from unittest.mock import patch

        from providers.live import dispatch

        cfg = read(self.root / "settings.json")
        cfg["budget"].update(
            max_images_per_task=8,
            max_cost_per_image=None,
            max_cost_per_task=None,
        )
        save(self.root / "settings.json", cfg)
        requests = [
            (
                str(i),
                {"slot": f"PT{i:02}"},
                "spec",
                "/generate",
                b"x",
                (512, 512),
                "prompt",
            )
            for i in range(5)
        ]
        gate = Lock()
        active = 0
        peak = 0

        def fake_execute(root, request, **kwargs):
            nonlocal active, peak
            with gate:
                active += 1
                peak = max(peak, active)
            time.sleep(0.04)
            with gate:
                active -= 1
            return {"status": "candidate", "slot": request[1]["slot"]}

        with (
            patch("providers.live.execute", side_effect=fake_execute),
            patch("providers.preflight.validate_batch"),
        ):
            dispatch(self.root, requests, {}, 2)
        ledger = read(self.root / "logs/live.json")
        self.assertEqual(len(ledger), 5)
        self.assertEqual(peak, 2)
        self.assertTrue(all(item["status"] == "candidate" for item in ledger.values()))

    def test_default_wave_runs_eight_and_stops_before_ninth(self):
        from threading import Barrier
        from unittest.mock import patch

        from providers.live import dispatch

        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 9
        save(self.root / "settings.json", cfg)
        parallel = cfg["budget"]["max_parallel_requests"]
        self.assertEqual(parallel, 8)
        requests = [(str(i), {"slot": f"PT{i:02}"}) for i in range(1, 10)]
        wave = Barrier(8, timeout=5)

        def simulate_response(root, request, **kwargs):
            token, info = request
            self.assertNotEqual(token, "9")
            wave.wait()
            return dict(info, status="unknown" if token == "1" else "candidate")

        with (
            patch("providers.live.execute", side_effect=simulate_response),
            patch("providers.preflight.validate_batch"),
        ):
            dispatch(self.root, requests, {}, parallel)
        ledger = read(self.root / "logs/live.json")
        self.assertEqual(set(ledger), {str(i) for i in range(1, 9)})
        self.assertEqual(ledger["1"]["status"], "unknown")

    def test_live_series_stops_on_partial_batch_failure(self):
        from unittest.mock import patch

        from providers.live import dispatch

        cfg = read(self.root / "settings.json")
        cfg["budget"].update(
            max_images_per_task=8,
            max_cost_per_image=None,
            max_cost_per_task=None,
        )
        save(self.root / "settings.json", cfg)
        requests = [
            (
                str(i),
                {"slot": f"PT{i:02}"},
                "spec",
                "/generate",
                b"x",
                (512, 512),
                "prompt",
            )
            for i in range(3)
        ]

        def fake_execute(root, request, **kwargs):
            return {
                "status": "unknown" if request[0] == "1" else "candidate",
                "slot": request[1]["slot"],
            }

        with (
            patch("providers.live.execute", side_effect=fake_execute) as execute,
            patch("providers.preflight.validate_batch"),
        ):
            dispatch(self.root, requests, {}, 2)
        self.assertEqual(execute.call_count, 2)

    def test_series_pilot_and_budget(self):
        from unittest.mock import patch

        from providers import live

        cfg = read(self.root / "settings.json")
        cfg["budget"].update(max_images_per_task=3, reserve_images=1)
        save(self.root / "settings.json", cfg)

        def request(root, slot, provider):
            return (slot, {"slot": slot}, None, None, b"fixture", [500, 500], "brief")

        def execute(root, req, **kwargs):
            path = root / "candidates/live" / f"{req[0]}-{req[0]}.png"
            Image.new("RGB", (500, 500)).save(path)
            return {
                "file": path.relative_to(root).as_posix(),
                "size": [500, 500],
                "sha256": sha(path),
                "status": "candidate",
            }

        slots = ["PT01", "PT02", "PT03"]
        with (
            patch.object(live, "prepare", side_effect=request),
            patch("providers.preflight.validate_batch"),
            patch.object(live, "execute", side_effect=execute) as sent,
        ):
            preview = live.series(self.root, slots)
            self.assertEqual(len(preview["requests"]), 1)
            self.assertRaises(ValueError, live.series, self.root, slots, "fast")
            live.series(self.root, slots, submit=preview["preview"])
            gate = live.series(self.root, slots)["review_required"][0]
            self.assertEqual(sent.call_count, 1)
            self.assertRaises(
                ValueError, live.series, self.root, slots, submit=preview["preview"]
            )
            save(
                self.a / "series_reviews.json",
                {gate["token"]: dict(gate, approved=True, notes="verified")},
            )
            self.assertRaises(ValueError, live.series, self.root, slots)
            cfg["budget"]["reserve_images"] = 0
            save(self.root / "settings.json", cfg)
            resume = live.series(self.root, slots)
            self.assertEqual(len(resume["requests"]), 2)
            live.series(self.root, slots, submit=resume["preview"])
            self.assertEqual(len(live.series(self.root, slots)["completed"]), 3)
            self.assertEqual(sent.call_count, 3)
            (self.root / "candidates/live/PT01-PT01.png").write_bytes(b"changed")
            self.assertRaises(ValueError, live.series, self.root, slots)

    def test_series_review_binding(self):
        from collection_review import board

        slot = self.bind("lifestyle")
        folder = self.root / "candidates/selection"
        folder.mkdir()
        self.assertEqual(board(self.root)["attention"], [slot])
        image = Image.new("RGB", (500, 500), "white")
        image.putpixel((200, 200), (100, 100, 100))
        image.save(folder / (slot + ".jpg"), quality=100)
        report = board(self.root)
        path = self.root / "reports/collection" / report["review"]
        review = read(path)
        review["items"][slot].update(
            identity=True, facts=True, style=True, evidence="synthetic"
        )
        review.update(scores=dict.fromkeys(review["scores"], 90), notes="reviewed")
        save(path, review)
        self.assertEqual(board(self.root)["status"], "reviewed")
        review["items"][slot]["facts"] = False
        save(path, review)
        self.assertEqual(board(self.root)["status"], "candidate")
        image.putpixel((201, 200), (20, 20, 20))
        image.save(folder / (slot + ".jpg"), quality=100)
        self.assertIsNone(board(self.root)["score"])

    def test_series_unresolved_blocks_resubmit(self):
        from unittest.mock import patch

        from providers import live

        requests = [
            ("t", {"slot": "PT01"}, None, None, b"fixture", [500, 500], "brief")
        ]
        with patch.object(live, "execute") as sent:
            self.assertRaises(
                ValueError,
                live.dispatch,
                self.root,
                requests,
                {"old": {"status": "unknown"}},
                1,
            )
            sent.assert_not_called()

    def make(self, name, color="crimson", kind="panel"):
        im = Image.new("RGBA", (500, 420))
        d = ImageDraw.Draw(im)
        if kind == "hook":
            d.arc((100, 70, 390, 360), -60, 245, fill=color, width=55)
        elif kind == "vine":
            d.line((30, 312, 450, 90), fill=color, width=3)
            for i in range(12):
                d.ellipse(
                    (30 + i * 35, 295 - i * 18, 61 + i * 35, 328 - i * 18), fill=color
                )
        else:
            d.rectangle((40, 38, 459, 381), fill=color)
            d.ellipse((70, 70, 100, 100), fill=(0, 0, 0, 0))
            d.text((155, 71), "PRINT -> 7A / 12 pcs", fill="black")
        im.save(self.root / "input" / name)

    def bind(self, kind="main", *, photo_shape="fixture", **fields):
        scan(self.root)
        m = read(self.a / "asset_manifest.json")
        p = read(self.a / "product_identity.json")
        p["facts"]["shape"] = {"source": "photo", "asset": OWN, "value": photo_shape}
        p.update(reviewed=list(m["files"]), revision=m["revision"])
        notes = {
            k: {
                "sha256": v["sha256"],
                "original_checked": True,
                "notes": "synthetic sample",
            }
            for k, v in m["files"].items()
        }
        p["observations"] = {
            k: v
            for k, v in notes.items()
            if k.startswith(("self_photos/", "supplier_photos/"))
        }
        cp = self.a / "competitor_analysis.json"
        studies = read(cp)
        for item in studies["studies"]:
            item["observation"] = notes[item["asset"]]
        save(cp, studies)
        save(self.a / "product_identity.json", p)
        save(
            self.a / "visual_brief.json",
            {
                "audience": "test",
                "camera": "front",
                "lighting": "soft",
                "layout": "center",
            },
        )
        slot = plan(self.root, [kind])[0]
        self.edit(
            slot,
            source=OWN,
            size=[1000, 1000] if kind == "main" else [500, 500],
            ready=True,
        )
        self.edit(slot, **fields)
        return slot

    def edit(self, slot, **changes):
        plan_data = read(self.file)
        plan_data["shots"][slot].update(changes)
        save(self.file, plan_data)

    def draw(self, *args, **kw):
        return render(self.root, self.bind(*args, **kw))

    def report(self, v):
        return read(self.root / "reports" / (v + ".json"))

    def decide(self, v, points=92, **checks):
        f = self.root / "reports" / (v + ".review.json")
        r = read(f)
        r.update(
            reviewer="synthetic",
            evidence="test only",
            scores=dict.fromkeys(r["scores"], points),
            checks=dict.fromkeys(r["checks"], True),
        )
        r["checks"].update(checks)
        save(f, r)
        return review_version(self.root, v)

    def test_legacy_missing_all_notes(self):
        self.bind()
        file = self.a / "product_identity.json"
        profile = read(file)
        profile.pop("observations")
        save(file, profile)
        with self.assertRaisesRegex(ValueError, "missing image observations"):
            plan(self.root)

    def test_original_vs_toned_layer(self):
        v = self.draw("detail", ev=-0.8)
        report = self.report(v)
        self.assertEqual(report["changed_pixels"], 0)
        self.assertIn("tone_or_color", report["identity"]["flags"])
        self.assertEqual(
            report["identity"]["source_sha256"], sha(self.root / "input" / OWN)
        )
        self.assertFalse(self.decide(v, 100)["passed"])
        self.assertRaises(ValueError, export, self.root, v, "png")
        file = self.root / "reports" / (v + ".review.json")
        res = read(file)
        res["identity_review"] = "Synthetic, changed beyond tolerance."
        res["checks"]["material"] = False
        save(file, res)
        self.assertIn("material", review_version(self.root, v)["veto"])

    def test_outline_changed_by_matte(self):
        k = "masks/wrong.png"
        mask = Image.new("L", (500, 420))
        ImageDraw.Draw(mask).rectangle((40, 38, 459, 381), fill=255)
        mask.save(self.root / "input" / k)
        v = self.draw("white", mask=k)
        self.assertIn("source_alpha_changed", self.report(v)["identity"]["flags"])

    def test_both_axes(self):
        f = self.a / "product_identity.json"
        p = read(f)
        dims = {"width": "9 1/2 in", "height": "4 5/8 in"}
        for k, v in dims.items():
            p["facts"][k] = {"source": "user", "value": v}
        save(f, p)
        save(
            self.root / "input/product_info.json",
            {"sku": self.root.name, "confirmed": dims},
        )
        v = self.draw("dimensions", orthogonal=True, axis="both")
        self.assertEqual(self.report(v)["labels"], list(dims.values()))
        self.assertEqual(self.report(v)["errors"], [])

    def test_loaded_reference(self):
        self.reference_plan(["lifestyle"])
        f = self.a / "competitor_analysis.json"
        d = read(f)
        d["studies"][0]["requires_contact"] = True
        save(f, d)
        plan(self.root, sequence=True)
        self.edit("PT01", ready=True)
        with self.assertRaisesRegex(ValueError, "loaded subject"):
            job(self.root, "PT01")
        self.edit("PT01", loaded_subject_verified=True)
        self.assertEqual(job(self.root, "PT01")[1]["route"], "C")

    def test_metal_hook(self):
        self.make(OWN, "silver", "hook")
        v = self.draw()
        self.assertFalse(self.report(v)["errors"])
        self.assertGreater(self.report(v)["occupancy"], 0.85)

    def test_printed_flag(self):
        self.assertRaises(ValueError, self.draw, rotate=2)
        v = self.draw()
        self.assertEqual(self.report(v)["changed_pixels"], 0)
        self.assertFalse(self.decide(v, 100, logo_print=False)["passed"])

    def test_transparent_gift_bag(self):
        self.make(OWN, (130, 170, 200, 102))
        v = self.draw("white")
        self.assertIn("warning", self.report(v))
        self.assertGreater(self.report(v)["translucent_fraction"], 0.95)
        im = Image.new("RGBA", (400, 400))
        ImageDraw.Draw(im).rectangle((25, 25, 372, 372), fill=(220, 221, 222, 110))
        im.save(self.root / "input" / OWN)
        clear = self.draw("white")
        self.assertEqual(self.report(clear)["protected_pixels"], 0)
        self.assertIn("warning", self.report(clear))

    def test_dust_is_local(self):
        k = "masks/dust.png"
        im = Image.new("L", (500, 420))
        im.putpixel((200, 200), 255)
        im.save(self.root / "input" / k)
        self.assertRaises(ValueError, self.draw, dust=k)
        v = self.draw(dust=k, dust_verified=True)
        self.assertEqual(self.report(v)["changed_pixels"], 0)
        self.assertRaises(ValueError, self.draw, dust=k)
        im.putpixel((2, 2), 255)
        im.save(self.root / "input" / k)
        self.assertRaises(ValueError, self.draw, dust=k, dust_verified=True)

    def test_christmas_vine(self):
        self.make(OWN, "green", "vine")
        v = self.draw("detail")
        self.assertGreater(self.report(v)["empty_fraction"], 0.9)
        self.assertGreater(self.report(v)["protected_pixels"], 0)

    def test_storage_bin_dimensions(self):
        self.assertRaises(
            ValueError, self.draw, "dimensions", orthogonal=True, axis="width"
        )
        p = read(self.a / "product_identity.json")
        p["facts"]["width"] = {"source": "user", "value": "15 cm"}
        save(self.a / "product_identity.json", p)
        self.assertRaises(ValueError, self.bind)
        info = self.root / "input/product_info.json"
        save(info, {"sku": self.root.name, "confirmed": {"width": "15 cm"}})
        v = self.draw("dimensions", orthogonal=True, axis="width")
        self.assertEqual(self.report(v)["labels"], ["15 cm"])
        self.assertIn(
            "15 cm", (self.root / "source_files" / v / "layout.svg").read_text()
        )

    def test_printed_packaging_tamper(self):
        v = self.draw("contents")
        f = self.root / "candidates" / (v + ".png")
        with Image.open(f) as im:
            im.putpixel((250, 250), (1, 2, 3))
            im.save(f)
        result = check(f, self.root / "source_files" / v, self.report(v)["recipe"])
        self.assertIn("product", result["errors"])
        self.assertRaises(ValueError, export, self.root, v, "png")

    def test_variant_isolation(self):
        self.bind()
        b = self.root.parent / "SKU-BLUE"
        init(b)
        self.assertRaises(ValueError, job, b, "MAIN")
        self.assertRaises(
            ValueError,
            asset,
            self.root,
            snapshot(self.root),
            "../SKU-BLUE/input/" + OWN,
        )
        self.assertEqual(
            read(b / "analysis/product_identity.json")["facts"]["shape"]["source"],
            "unknown",
        )
        with locked(self.root), self.assertRaises(ValueError), locked(self.root):
            pass

    def test_single_view(self):
        self.assertRaises(ValueError, self.draw, "detail", route="D")
        self.assertRaises(ValueError, self.draw, "main", caption_key="shape")

    def test_multi_view(self):
        second = "self_photos/side.png"
        self.make(second, "purple")
        self.bind("detail", route="D", roles={second: "side"})
        self.assertEqual(len(simulate(self.root, "PT01", "multi_reference", "ab")), 2)

    def test_supplier_conflict(self):
        k = "supplier_photos/unverified.png"
        self.make(k, "blue")
        self.assertRaises(ValueError, self.draw, source=k)
        p = read(self.a / "product_identity.json")
        p["conflicts"] = [{"field": "color", "resolution": ""}]
        save(self.a / "product_identity.json", p)
        self.assertRaises(ValueError, snapshot, self.root)
        p["conflicts"][0]["resolution"] = "ignore supplier"
        p["facts"]["material"] = {"source": "supplier", "value": "fiction"}
        save(self.a / "product_identity.json", p)
        self.bind()
        self.assertNotIn("fiction", prompt(self.root, "MAIN", *job(self.root, "MAIN")))

    def test_competitor_no_pixels(self):
        k = "competitor_refs/other.png"
        self.make(k, "blue")
        self.assertRaises(ValueError, self.bind)
        save(
            self.a / "competitor_analysis.json",
            {
                "studies": [
                    {"asset": k, "buyer_question": "how?", "new_design": "independent"}
                ]
            },
        )
        self.assertRaises(ValueError, self.draw, source=k)
        self.assertRaises(ValueError, self.draw, "lifestyle", background=k)

    def test_real_api_unavailable(self):
        for name in ("gemini", "gpt_image"):
            self.assertRaises(NotImplementedError, Adapter(name).validate_provider)
            self.assertRaises(
                NotImplementedError,
                select,
                Request("text_to_image", "test", (512, 512)),
                name,
            )

    def test_timeout_no_resubmission(self):
        self.bind()
        for fault in ("timeout", None):
            self.assertRaises(
                ValueError, simulate, self.root, "MAIN", "edit", fault=fault
            )
        record = next(iter(read(self.root / "logs/mock.json").values()))
        self.assertEqual(record["status"], "unknown")
        self.assertEqual(len(record["attempts"]), 1)

    def test_retry_resume_and_budget(self):
        self.bind()
        f = self.root / "settings.json"
        cfg = read(f)
        cfg["budget"].update(max_cost_per_task=0.02, max_images_per_task=1)
        save(f, cfg)
        r = simulate(self.root, "MAIN", "edit", fault="offline")
        self.assertEqual(len(r[0]["attempts"]), 2)
        self.assertEqual(r, simulate(self.root, "MAIN", "edit"))
        self.assertRaises(ValueError, simulate, self.root, "MAIN", "edit", "mock-a")

    def test_rework_preserves_best(self):
        first = self.draw()
        self.assertEqual(review_version(self.root, first)["status"], "pending_review")
        self.assertRaises(ValueError, export, self.root, first, "png")
        self.decide(first, 96)
        self.edit("MAIN", fill=0.87)
        second = render(self.root, "MAIN")
        self.decide(second, 86)
        self.assertEqual(best(self.root, "MAIN")[1], first)
        self.assertTrue((self.root / export(self.root, first, "png")).exists())
        self.assertEqual(
            check(self.root / export(self.root, first, "jpg"))["format"], "JPEG"
        )
        self.edit("MAIN", fill=0.6)
        bad = render(self.root, "MAIN")
        self.assertIn("coverage", self.report(bad)["errors"])
        self.assertRaises(ValueError, export, self.root, bad, "png")
        proposal = repair(self.root, bad, "coverage")
        self.assertEqual(read(self.root / "rejected" / proposal)["fill"], 0.9)
        self.assertIn("stop", repair(self.root, bad, "unrecoverable"))

    def test_background_rights_and_stale_assets(self):
        k = "backgrounds/plate.png"
        Image.new("RGB", (400, 400), "beige").save(self.root / "input" / k)
        self.assertRaises(ValueError, self.draw, "lifestyle", background=k)
        save(
            self.root / "rights.json",
            {
                k: {
                    "sha256": sha(self.root / "input" / k),
                    "commercial_edit": True,
                    "evidence": "test",
                }
            },
        )
        v = self.draw("lifestyle", background=k, shadow="floor")
        self.assertFalse(self.report(v)["errors"])
        self.make(OWN, "blue")
        self.assertRaises(ValueError, render, self.root, "PT01")

    def test_corrupt(self):
        (self.root / "input" / OWN).write_bytes(b"invalid")
        self.assertEqual(scan(self.root)["errors"], [OWN])
        self.assertRaises(ValueError, self.bind)

    def test_batch_and_feedback(self):
        import argparse

        from product import run

        v = self.draw()
        projects = [str(self.root), str(self.root.parent / "absent")]
        result = run(
            argparse.Namespace(
                project=".", command="batch", projects=projects, slot="MAIN", font=None
            )
        )
        self.assertEqual(result[0]["version"], v)
        self.assertIn("blocked", result[1])
        self.decide(v)
        run(
            argparse.Namespace(
                project=str(self.root),
                command="feedback",
                version=v,
                action="reject",
                reason="wrong angle",
            )
        )
        self.assertIsNone(best(self.root, "MAIN"))
        self.assertRaises(ValueError, export, self.root, v, "png")

    def test_auto_coverage_only(self):
        bad = self.draw(fill=0.5)
        new = repair(self.root, bad, "coverage", apply=True)
        self.assertFalse(self.report(new)["errors"])
        self.assertEqual(self.report(new)["recipe"]["previous"], bad)
        self.assertEqual(self.report(new)["recipe"]["round"], 1)
        self.assertTrue(self.report(bad)["errors"])
        self.assertRaises(ValueError, repair, self.root, new, "coverage", apply=True)
        self.assertRaises(ValueError, repair, self.root, new, "structure", apply=True)

    def test_ab_preflight(self):
        self.bind()
        f = self.root / "settings.json"
        cfg = read(f)
        cfg["budget"]["max_cost_per_task"] = 0.04
        save(f, cfg)
        self.assertRaises(ValueError, simulate, self.root, "MAIN", "edit", "ab")
        self.assertFalse((self.root / "logs/mock.json").exists())

    def test_bad_mask_and_duplicate_views(self):
        k = "masks/rgba.png"
        self.make(k, "green")
        self.assertRaises(ValueError, self.draw, mask=k)
        self.assertRaises(
            ValueError,
            select,
            Request(
                "multi_reference",
                "same image",
                (600, 600),
                (("same", "primary"), ("same", "back")),
            ),
        )

    def test_tone_and_conservative(self):
        f = self.a / "product_constraints.json"
        c = read(f)
        c["angle_mode"] = "Conservative"
        save(f, c)
        v = self.draw("detail", rotate=4, ev=0.1, gains=[1.01, 1, 1])
        self.assertFalse(self.report(v)["errors"])
        self.assertRaises(ValueError, self.draw, "detail", rotate=6)
        self.assertRaises(ValueError, self.draw, "detail", ev=3)

    def reference_plan(self, kinds):
        refs = []
        for i, k in enumerate(kinds):
            asset = f"competitor_refs/{20 - i}.png"
            self.make(asset, (i, 72, 200, 255))
            refs.append(
                {
                    "asset": asset,
                    "kind": k,
                    "layout": f"layout {i}",
                    "scene": f"Kitchen counter {i}",
                    "camera": "table height",
                }
            )
        save(self.a / "competitor_analysis.json", {"studies": refs})
        self.bind()
        plan(self.root, sequence=True)
        return read(self.file)["shots"]

    def test_four_kitchens_in_reference_order(self):
        kinds = ["main"] + ["lifestyle"] * 4 + ["effect"]
        rows = self.reference_plan(kinds)
        self.assertEqual([r["kind"] for r in rows.values()], kinds)
        self.assertTrue(all(r["size"] == [2000, 2000] for r in rows.values()))
        self.assertEqual(rows["PT04"]["layout"], "layout 4")
        self.edit("PT04", ready=True)
        data = prompt(self.root, "PT04", *job(self.root, "PT04"))
        self.assertIn("Kitchen counter 4", data)
        self.assertIn("table height", data)
        self.assertNotIn("competitor_refs", data)
        self.assertNotIn("Kitchen counter 3", data)

    def test_reference_standard_order(self):
        kinds = ["main", "lifestyle", "feature", "detail", "dimensions"]
        self.assertEqual(
            [r["kind"] for r in self.reference_plan(kinds).values()], kinds
        )
        self.assertEqual(plan(self.root, ["white"]), ["PT01"])
        self.assertEqual(read(self.file)["shots"]["PT01"]["kind"], "white")

    def test_main_is_default_listing_pilot(self):
        from providers.preflight import pilot_for

        self.reference_plan(["main", "lifestyle"])
        design = read(self.a / "image_plan.json")
        self.assertEqual(pilot_for(design, "PT01"), "MAIN")

    def test_scene_main_candidate_is_supported_and_flagged(self):
        slot = self.bind("main_lifestyle")
        self.assertEqual(slot, "MAIN")
        version = render(self.root, slot)
        self.assertIn("may not meet Amazon main-image rules", self.report(version)["warning_main"])

    def test_scene_and_effect_hero(self):
        other = "self_photos/installed.png"
        Image.new("RGB", (400, 300), "navy").save(self.root / "input" / other)
        for kind in ("main_scene", "main_effect"):
            self.reference_plan([kind, "lifestyle"])
            self.edit("MAIN", source=OWN, panel_source=other, ready=True)
            mixed = render(self.root, "MAIN")
            self.assertEqual(self.report(mixed)["changed_pixels"], 0)
            decision = self.decide(mixed)
            self.assertIn("marketplace_warnings", decision)
            self.assertNotIn("amazon_mixed_main", decision["veto"])
            self.assertTrue((self.root / export(self.root, mixed, "png")).is_file())
            pure = render(self.root, "MAIN", white=True)
            self.assertNotEqual(pure, mixed)
            self.assertNotIn("panel_bounds", self.report(pure)["recipe"])
            self.assertTrue(self.decide(pure)["passed"])
            self.assertEqual(list(read(self.file)["shots"]), ["MAIN", "PT01"])
            self.edit("MAIN", panel_source="competitor_refs/20.png")
            self.assertRaises(ValueError, render, self.root, "MAIN")

    def test_regions_and_photo(self):
        self.reference_plan(["effect", "feature"])
        f = self.a / "competitor_analysis.json"
        data = read(f)
        data["studies"][0]["product_box"] = [0.05, 0.1, 0.45, 0.9]
        data["studies"][1].update(
            product_box=[0.05, 0.1, 0.45, 0.9], caption_box=[0.5, 0.4, 0.95, 0.6]
        )
        save(f, data)
        plan(self.root, sequence=True)
        self.edit("PT01", ready=True)
        v = render(self.root, "PT01")
        width = read(self.file)["shots"]["PT01"]["size"][0]
        self.assertLessEqual(self.report(v)["bounds"][2], width * 0.45)
        self.edit("PT02", ready=True, caption_key="shape")
        v = render(self.root, "PT02")
        self.assertEqual(self.report(v)["labels"], ["fixture"])
        self.assertFalse(self.report(v)["errors"])
        self.edit("PT02", product_box=[1, 1, 0, 0])
        self.assertRaises(ValueError, render, self.root, "PT02")

    def test_full_scene_and_override(self):
        f = self.root / "settings.json"
        cfg = read(f)
        cfg.update(size=[1200, 900])
        save(f, cfg)
        Image.new("RGB", (500, 400), "navy").save(self.root / "input" / OWN)
        self.reference_plan(["lifestyle"])
        self.edit("PT01", ready=True, route="A", full_photo=True)
        v = render(self.root, "PT01")
        self.assertEqual(self.report(v)["size"], [1200, 900])
        self.assertEqual(self.report(v)["changed_pixels"], 0)

    def test_mattes(self):
        im = Image.new("RGB", (280, 250), "white")
        ImageDraw.Draw(im).ellipse((31, 21, 225, 220), fill="indigo")
        for method in ["white", "grabcut"]:
            mask = matte(im, method, {})
            self.assertEqual(
                (mask.getpixel((0, 0)), mask.getpixel((120, 120))), (0, 255)
            )

    def test_mask_and_routing(self):
        k = "masks/subject.png"
        with Image.open(self.root / "input" / OWN) as im:
            im.getchannel("A").save(self.root / "input" / k)
        v = self.draw(mask=k)
        self.assertEqual(render(self.root, "MAIN"), v)
        self.assertRaises(
            ValueError, simulate, self.root, "MAIN", "mask_edit", "mock-b"
        )
        self.assertEqual(simulate(self.root, "MAIN", "mask_edit")[0]["status"], "done")


class OriginalComparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.ref = self.folder / "reference.png"
        self.test = self.folder / "candidate.png"
        self.source = Image.new("RGBA", (160, 140))
        ImageDraw.Draw(self.source).rectangle((25, 25, 134, 114), fill="crimson")
        self.source.save(self.ref)

    def compare(self, image, **opts):
        from fidelity import compare

        image.save(self.test)
        return compare(self.ref, self.test, same_view=True, **opts)

    def test_translated_and_colored(self):
        image = Image.new("RGBA", (340, 280))
        image.paste(self.source, (90, 110))
        report = self.compare(image)
        self.assertEqual(report["flags"], [])
        self.assertFalse(report["approved"])
        ImageDraw.Draw(image).rectangle((120, 150, 210, 215), fill="navy")
        report = self.compare(image)
        self.assertIn("tone_or_color", report["flags"])
        self.assertTrue(report["difference_boxes"])

    def test_hole_and_extra_piece(self):
        image = self.source.copy()
        d = ImageDraw.Draw(image)
        d.rectangle((50, 43, 60, 53), fill=(0, 0, 0, 0))
        result = self.compare(image)
        self.assertEqual(result["missing_pixels"], 121)
        self.assertIn("outline", result["flags"])
        d.rectangle((4, 57, 13, 70), fill="crimson")
        self.assertIn("aspect_ratio", self.compare(image)["flags"])

    def test_inconclusive(self):
        from fidelity import compare

        self.assertEqual(compare(self.ref, self.ref)["status"], "inconclusive")
        rgb = self.source.convert("RGB")
        rgb.save(self.test)
        self.assertIn(
            "reference_mask_required",
            compare(self.test, self.test, same_view=True)["flags"],
        )
        self.assertIn(
            "candidate_mask_required", self.compare(rgb.resize((300, 250)))["flags"]
        )
        self.assertRaises(
            ValueError, compare, self.ref, self.test, self.test, None, True
        )

    def test_single_pixel(self):
        image = self.source.copy()
        image.putpixel((40, 48), (10, 10, 10, 255))
        result = self.compare(image, exact=True)
        self.assertIn("exact_difference", result["flags"])
        self.assertEqual(result["difference_boxes"], [[40, 48, 41, 49]])

    def test_batch_inspect_partial_failure(self):
        from argparse import Namespace

        from product import run

        items = run(
            Namespace(
                project=".",
                command="inspect",
                file=self.ref,
                more=[self.test, self.ref],
            )
        )
        self.assertEqual(items[0], items[2])
        self.assertTrue(items[1]["errors"])
