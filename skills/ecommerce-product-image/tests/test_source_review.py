"""Mixed-source evidence and approved pilot reuse with offline provider fixtures."""

import base64
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import test_studio as fixture

# isort: split
import product
from features import update
from handoff import handoff
from image_notes import note_image
from PIL import Image
from project import job, prompt, read, save, scan, sha, snapshot
from providers import live
from recovery import decide
from revisions import revise
from selection import confirm_pilot
from source_review import report

ORIGIN = "https://example.invalid"
OWN = fixture.OWN
REF = "supplier_photos/front.png"
SIDE = "supplier_photos/side.png"


class SourceReview(unittest.TestCase):
    def setUp(self):
        self.t = fixture.Studio()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        self.root = self.t.root
        self.enterContext(
            patch("socket.socket", side_effect=AssertionError("offline only"))
        )
        self.t.make(REF, "green")
        self.t.make(SIDE, "orange")
        cfg = read(self.root / "settings.json")
        cfg["allow_upload"] = True
        cfg["budget"]["max_images_per_task"] = 10
        save(self.root / "settings.json", cfg)
        self.spec = {"base_url": ORIGIN, "model": "fixture"}
        buf = io.BytesIO()
        with Image.open(self.root / "input" / OWN) as im:
            im.resize((500, 500)).save(buf, "PNG")
        payload = base64.b64encode(buf.getvalue()).decode()
        response = {
            "candidates": [{"content": {"parts": [{"inlineData": {"data": payload}}]}}],
            "data": [{"b64_json": payload}],
        }
        self.profile = self.enterContext(
            patch.object(live, "profile", return_value=("gemini", self.spec))
        )
        self.send = self.enterContext(patch.object(live, "send", return_value=response))

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            product.main(["-p", str(self.root), *args])
        return json.loads(out.getvalue())

    def prepare(self, own=False, grant=True):
        if not own:
            (self.root / "input" / OWN).unlink()
        scan(self.root)
        manifest = read(self.t.a / "asset_manifest.json")
        observations = {
            k: {"sha256": r["sha256"], "original_checked": True, "notes": "fixture"}
            for k, r in manifest["files"].items()
        }
        profile = read(self.t.a / "product_identity.json")
        profile.update(
            reviewed=list(observations),
            revision=manifest["revision"],
            observations=observations,
        )
        profile["facts"]["material"] = {
            "source": "supplier",
            "value": "unverified metal claim",
        }
        if own:
            profile["facts"]["shape"] = {
                "source": "photo",
                "asset": OWN,
                "value": "square",
            }
            self.classify(OWN, origin="owner", form="original")
        save(self.t.a / "product_identity.json", profile)
        save(
            self.t.a / "visual_brief.json",
            {
                "audience": "buyers",
                "camera": "front",
                "lighting": "soft",
                "layout": "center",
            },
        )
        if grant:
            save(
                self.root / "rights.json",
                {
                    k: {
                        "sha256": v["sha256"],
                        "upload_to": ORIGIN,
                        "evidence": "fixture",
                        "commercial_edit": True,
                    }
                    for k, v in observations.items()
                },
            )

    def classify(
        self,
        key=REF,
        *,
        origin="supplier",
        form="retouched",
        match="exact",
        use="product",
        field="shape",
        value="square",
    ):
        return note_image(
            self.root,
            key,
            [field + "=" + value],
            ["color"],
            "private observation",
            True,
            origin=origin,
            form=form,
            match=match,
            use=use,
            trust=[field],
        )

    def design(self, provider="gemini"):
        self.profile.return_value = (provider, self.spec)
        slots = self.cli("plan", "lifestyle", "detail")
        for slot in slots:
            self.t.edit(slot, ready=True, size=[500, 500])
        self.t.approve_scope(provider, self.spec)
        return slots

    def pilot(self, slots):
        first = self.cli("series", *slots)
        self.assertEqual(len(first["requests"]), 1)
        self.assertNotIn("visual_anchor", first["requests"][0])
        return self.cli("series", *slots, "--submit", first["preview"])["results"][
            slots[0]
        ]["token"]

    def blocked_cli(self, message, *args):
        with (
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as stop,
        ):
            product.main(["-p", str(self.root), *args])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn(message, err.getvalue())
        return json.loads(out.getvalue()) if out.getvalue() else None

    def test_hd_requests_bind_pixels_keep_fallback_and_mask(self):
        from providers.live import GPT_HD, payload

        for ratio, (w, h) in GPT_HD.items():
            self.assertEqual((w % 16, h % 16), (0, 0))
            self.assertTrue(max(w, h) <= 3840 and 1 / 3 <= w / h <= 3)
            self.assertTrue(655360 <= w * h <= 8294400)
            body = payload("gpt_image", "gpt-image-2.6-sunburst", "test", [], ratio)[1]
            self.assertIn(f"\r\n{w}x{h}\r\n".encode(), body)
        for model, mask in (
            ("gpt-image-2.5-sunburst", None),
            ("gpt-image-2.6-sunburst", b"mask"),
        ):
            self.assertIn(
                b"1024x1024", payload("gpt_image", model, "test", [], mask=mask)[1]
            )

        def google(model):
            return payload("gemini", model, "test", [])[1]["generationConfig"][
                "imageConfig"
            ]

        self.assertEqual(
            google("gemini-nano-banana-3"), {"imageSize": "2K", "aspectRatio": "1:1"}
        )
        self.assertEqual(google("gemini-nano-banana-2.1"), {"aspectRatio": "1:1"})

    def test_hd_upgrade_finds_v3_charge_instead_of_resending(self):
        self.prepare(own=True)
        self.spec["model"] = "gpt-image-2.6-sunburst"
        slot = self.design("gpt_image")[0]
        old = live._prepare(self.root, slot, "gpt_image", False, {}, 3, {})
        current = live.prepare(self.root, slot, "gpt_image")
        self.assertIn(b"1024x1024", old[4])
        self.assertIn(b"2048x2048", current[4])
        self.assertNotEqual(old[0], current[0])
        save(self.root / "logs/live.json", {old[0]: dict(old[1], status="unknown")})
        self.assertEqual(live.prepare(self.root, slot, "gpt_image")[0], old[0])
        with self.assertRaisesRegex(ValueError, "reconcile"):
            live.series(self.root, [slot], provider="gpt_image")
        self.send.assert_not_called()

    def test_small_native_is_disclosed_without_retry(self):
        self.prepare(own=True)
        self.spec["model"] = "gpt-image-2.6-sunburst"
        slot = self.design("gpt_image")[0]
        self.t.edit(slot, size=[2000, 2000])
        self.t.approve_scope("gpt_image", self.spec)
        preview = self.cli("generate", slot, "--provider", "gpt_image")
        row = self.cli(
            "generate", slot, "--provider", "gpt_image", "--submit", preview["preview"]
        )["results"][slot]
        self.assertEqual(row["native_size"], [500, 500])
        self.assertEqual(row["requested_size"], [2048, 2048])
        self.assertTrue(row["ready"]["upscaled"])
        self.assertIn("Upscaled", row["resolution_warning"])
        self.assertTrue(self.cli("resume")["resolution_warnings"][0]["upscaled"])
        self.assertEqual(self.send.call_count, 1)

    def shared_design(self, *modules):
        self.prepare(own=True)
        self.spec["model"] = "gemini-nano-banana-3"
        slots = self.cli("aplus", *(modules or ("full", "full", "full")))
        for slot in slots:
            self.t.edit(slot, ready=True, scene="table", alt="item on table")
        self.t.edit(slots[0], approved_labels=["MATCHING MOMENTS"])
        self.t.approve_scope("gemini", self.spec)
        buf = io.BytesIO()
        frame = Image.new("RGB", (1920, 1080), "green")
        frame.paste("red", (0, 0, 400, 1080))
        frame.paste("blue", (1100, 0, 1920, 1080))
        frame.paste("yellow", (0, 0, 1920, 120))
        frame.save(buf, "PNG")
        self.send.return_value["candidates"][0]["content"]["parts"][0]["inlineData"][
            "data"
        ] = base64.b64encode(buf.getvalue()).decode()
        return slots

    def test_shared_aplus_three_calls_six_exports_and_proof(self):
        from zipfile import ZipFile

        slots = self.shared_design()
        self.assertEqual(len(slots), 3)
        preview = self.cli("series", *slots)
        self.assertEqual(preview["new_requests_this_wave"], 1)
        request = read(self.root / preview["storyboard"])[0]
        self.assertIn("central 70%", request["prompt"])
        self.assertIn("premium 16:9 A+ master image", request["prompt"])
        self.assertIn("one dominant visual idea", request["prompt"])
        self.assertIn("MATCHING MOMENTS", request["prompt"])
        self.assertEqual(request["requested_size"], [2720, 1530])
        self.assertEqual(request["mobile_target"], [600, 450])
        first = self.cli("series", *slots, "--submit", preview["preview"])["results"][
            slots[0]
        ]
        self.assertIn("below requested", first["resolution_warning"])
        self.assertFalse(first["upscaled"])
        self.assertEqual(first["ready"]["size"], [1464, 600])
        token = first["token"]
        self.assertEqual(first["ready"]["checks_requested"], [])
        self.assertIn(
            "both crops",
            str(self.cli("handoff", token, "--checks")["files"][0]["checks_requested"]),
        )
        mobile = first["ready"]["mobile"]
        with Image.open(mobile["file"]) as im:
            self.assertEqual(im.size, (600, 450))
            self.assertGreater(
                im.getpixel((200, 6))[0], 240
            )  # Top stripe is absent from desktop.
        confirm_pilot(self.root, token, "approved", ORIGIN)
        preview = self.cli("series", *slots)
        self.assertEqual(preview["new_requests_this_wave"], 2)
        rows = self.cli("series", *slots, "--submit", preview["preview"])["results"]
        tokens = [token] + [rows[s]["token"] for s in slots[1:]]
        archive = self.cli("handoff", *tokens, "--pack", "approved")
        with ZipFile(archive["archive"]) as z:
            self.assertEqual(len(z.namelist()), 6)
            self.assertEqual(sum(n.endswith("-mobile.jpg") for n in z.namelist()), 3)
        new = self.cli("handoff", token, "--mobile-focus", "1", "0.5")["files"][0]
        self.assertNotEqual(new["mobile"]["sha256"], mobile["sha256"])
        self.assertEqual(new["sha256"], first["ready"]["sha256"])
        self.assertNotEqual(
            archive["archive"],
            self.cli("handoff", *tokens, "--pack", "updated")["archive"],
        )
        desktop = self.cli("handoff", token, "--desktop-focus", "0.5", "0")["files"][0]
        self.assertNotEqual(desktop["sha256"], new["sha256"])
        self.assertEqual(desktop["mobile"]["sha256"], new["mobile"]["sha256"])
        for t in tokens:
            self.cli("choose", t, "checked both")
        out = Path(self.cli("proof")["directory"])
        self.assertEqual(len(read(out / "copy.json")), 6)
        self.assertEqual(sha(out / "desktop/A-PLUS-01.jpg"), desktop["sha256"])
        self.assertEqual(
            sha(out / "mobile/A-PLUS-01-mobile.jpg"), new["mobile"]["sha256"]
        )
        self.assertEqual(self.send.call_count, 3)
        review = self.cli("board")
        path = self.root / "reports/collection" / review["review"]
        report = read(path)
        for item in report["items"].values():
            item.update(identity=True, facts=True, style=True, evidence="checked both")
        report.update(
            notes="offline review",
            scores=dict.fromkeys(report["scores"], 95),
            collection=dict.fromkeys(report["collection"], True),
        )
        save(path, report)
        self.assertEqual(len(self.cli("deliver")["files"]), 6)
        (self.root / first["native_file"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "native"):
            handoff(self.root, [token], confirmation="selected")

    def test_one_mobile_replacement_preserves_desktop_recipe(self):
        slot = self.shared_design("full")[0]
        token = self.pilot([slot])
        before = read(self.t.file)["shots"][slot]
        self.blocked_cli("focus", "handoff", token, "--mobile-focus", "2", "0")
        new = self.cli("aplus", "--mobile-only", slot)[0]
        rows = read(self.t.file)["shots"]
        self.assertEqual(before, rows[slot])
        self.assertEqual(rows[new]["ratio"], "4:3")
        self.assertEqual(live.prepare(self.root, slot)[0], token)
        self.assertNotIn("mobile", handoff(self.root, [token])["files"][0])
        self.blocked_cli("replacement", "aplus", "--mobile-only", slot)
        self.assertEqual(self.send.call_count, 1)

        from zipfile import ZipFile

        self.t.edit(new, ready=True, scene="closer")
        self.t.approve_scope("gemini", self.spec)
        confirm_pilot(self.root, token, "approved", ORIGIN)
        buf = io.BytesIO()
        Image.new("RGB", (800, 600), "red").save(buf, "PNG")
        self.send.return_value["candidates"][0]["content"]["parts"][0]["inlineData"][
            "data"
        ] = base64.b64encode(buf.getvalue()).decode()
        preview = self.cli("series", slot, new)
        self.assertEqual(len(preview["requests"]), 1)
        result = self.cli("series", slot, new, "--submit", preview["preview"])[
            "results"
        ][new]
        self.assertEqual(result["ready"]["size"], [600, 450])
        archive = self.cli("handoff", token, result["token"], "--pack", "both approved")
        with ZipFile(archive["archive"]) as z:
            self.assertEqual(len(z.namelist()), 2)
        self.assertEqual(self.send.call_count, 2)

    def reuse(self, ref, *target):
        return self.cli(
            "reuse",
            "--ref",
            str(ref),
            "--evidence",
            "approved appearance private note",
            "--upload-to",
            ORIGIN,
            *target,
        )

    def empty_reuse(self):
        for key in (OWN, REF, SIDE):
            (self.root / "input" / key).unlink()
        path = self.root.parent / "finished.png"
        Image.new("RGB", (750, 720), "purple").save(path)
        return path

    def shoot_reuse(self, slots):
        for slot in slots:
            self.t.edit(slot, ready=True, scene="approved view", alt="display")
        provider = self.profile.return_value[0]
        self.t.approve_scope(provider, self.spec)
        args = ["series", *slots, "--provider", provider]
        peek = self.cli(*args)
        self.assertIsNone(peek["pilot"])
        self.assertEqual(len(peek["requests"]), len(slots))
        for card in read(self.root / peek["storyboard"]):
            self.assertIn("user-approved finished images", card["prompt"])
            self.assertNotIn("approved appearance private note", card["prompt"])
            self.assertTrue(all((self.root / k).is_file() for k, _ in card["inputs"]))
        return self.cli(*args, "--submit", peek["preview"])["results"]

    def test_single_scope_ignores_other_shot_and_skips_preview_checkpoint(self):
        self.prepare()
        self.classify()
        pilot, other = self.design()
        self.t.edit(pilot, purpose_id="capacity", evidence="capacity photo")
        with patch("recovery.resume", side_effect=AssertionError("full checkpoint")):
            preview = self.cli("generate", pilot)
        approval = self.t.a / "approval.json"
        save(approval, dict(read(approval), scope=preview["scope"]))
        self.t.edit(other, scene="unrelated new detail")
        self.assertEqual(self.cli("series", pilot)["scope"], preview["scope"])
        self.blocked_cli(
            "confirm product", "series", pilot, other, "--submit", preview["preview"]
        )
        result = self.cli("generate", pilot, "--submit", preview["preview"])
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(
            read(self.root / "logs/live.json")[result["results"][pilot]["token"]]["position"],
            "purpose:listing:desktop:capacity"
        )
        self.assertTrue((self.root / "reports/resume.json").is_file())

    def test_single_scope_requires_target_pilot_budget_and_exact_legacy(self):
        from providers.preflight import scope

        self.prepare()
        self.classify()
        pilot, other = self.design()

        def current():
            return scope(self.root, "gemini", self.spec, other)

        before = current()
        preview = self.cli("generate", pilot)
        self.t.edit(other, scene="changed detail")
        self.assertNotEqual(current(), before)
        args = ("generate", pilot, "--submit", preview["preview"])
        self.blocked_cli("confirm product", *args)
        approval = self.t.a / "approval.json"
        save(approval, dict(read(approval), scope=preview["scope"]))
        before = current()
        self.t.edit(pilot, scene="changed primary")
        self.assertNotEqual(current(), before)
        self.blocked_cli("confirm product", *args)
        before = current()
        cfg = read(self.root / "settings.json")
        cfg["budget"]["reserve_images"] = 1
        save(self.root / "settings.json", cfg)
        self.assertNotEqual(current(), before)
        self.send.assert_not_called()

    def test_finished_single_scope_cannot_authorize_sibling(self):
        slots = self.reuse(self.empty_reuse(), "--aplus", "full", "full")["slots"]
        for slot in slots:
            self.t.edit(slot, ready=True, scene="product view", alt="display")
        first, second = slots
        preview = self.cli("generate", second)
        self.t.approve_scope("gemini", self.spec)
        approval = self.t.a / "approval.json"
        save(approval, dict(read(approval), scope=preview["scope"]))
        self.t.edit(first, scene="another view")
        self.assertEqual(self.cli("generate", second)["scope"], preview["scope"])
        self.blocked_cli(
            "confirm product", "generate", first, "--submit", preview["preview"]
        )
        self.send.assert_not_called()

    def test_crop_bounds_control_both_estimate_and_finished_plan(self):
        ref = self.empty_reuse()
        rows = [
            dict(
                question=f"Q{i}",
                takeaway=f"Benefit {i}",
                visual="display",
                evidence="verified photo",
                layout=layout,
                **constraints,
            )
            for i, (layout, constraints) in enumerate(
                [
                    ("scene", {"essential_bounds": [0.02, 0.2, 0.7, 0.8]}),
                    (
                        "columns",
                        {
                            "essential_bounds": [0.15, 0.16, 0.85, 0.84],
                            "mobile_readable": True,
                            "purpose_id": "fit",
                        },
                    ),
                    ("center", {"mobile_readable": False}),
                    ("steps", {"essential_bounds": [0.2, 0.3, 0.8, 0.7]}),
                ]
            )
        ]
        path = self.t.a / "aplus-outline.json"
        save(path, rows)
        estimate = self.cli("aplus", "--estimate", "--outline")
        self.assertEqual(estimate["requests_by_module"], [2, 1, 2, 2])
        slots = self.reuse(ref, "--aplus", "--outline")["slots"]
        self.assertEqual(len(slots), estimate["first_pass_requests"])
        shared = read(self.t.file)["shots"][slots[2]]
        self.assertEqual(shared["purpose_id"], "fit")
        self.assertTrue(shared["shared_mobile"])
        for bounds in ([True, 0, 1, 1], [0, 0, 2, 1], [0.8, 0, 0.2, 1], []):
            rows[0]["essential_bounds"] = bounds
            save(path, rows)
            self.blocked_cli("essential_bounds", "aplus", "--estimate", "--outline")
        self.send.assert_not_called()

    def test_outline_estimate_skips_checkpoints_and_matches_reuse(self):
        ref = self.empty_reuse()
        rows = [
            {
                "question": f"Q{i}",
                "takeaway": f"Benefit {i}",
                "evidence": "photo",
                "visual": "display",
                "layout": layout,
                "motifs": ["circle", "star"],
            }
            for i, layout in enumerate(
                ["side-copy", "scene", "columns", "closeup", "steps"]
            )
        ]
        save(self.t.a / "aplus-outline.json", rows)
        state = read(self.root / "state.json")
        with patch(
            "recovery.resume", side_effect=AssertionError("unexpected checkpoint")
        ):
            plan = self.cli("aplus", "--estimate", "--outline")
        self.assertEqual(plan["requests_by_module"], [2, 1, 2, 1, 2])
        self.assertEqual(plan["files"], 10)
        self.assertEqual(read(self.root / "state.json"), state)
        slots = self.reuse(ref, "--aplus", "--outline")["slots"]
        self.assertEqual(len(slots), plan["first_pass_requests"])
        for slot in slots:
            self.t.edit(slot, ready=True, alt="display")
        preview = self.cli("series", *slots)
        for card in read(self.root / preview["storyboard"]):
            self.assertEqual(card["prompt"].count("A+ layout:"), 1)
            self.assertIn("circle", card["prompt"])
        self.t.edit(slots[2], approved_labels=["CIRCLE"])
        extra = self.cli("aplus", "--mobile-only", slots[2])[0]
        row = read(self.t.file)["shots"][extra]
        self.assertEqual(row["motifs"], rows[1]["motifs"])
        self.assertEqual(row["approved_labels"], ["CIRCLE"])
        self.send.assert_not_called()

    def test_migrate_exhausted_project_requires_fresh_scope_and_exact_batch(self):
        self.prepare()
        self.classify()
        slot = self.design()[0]
        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 0
        save(self.root / "settings.json", cfg)
        self.blocked_cli("gap 1", "generate", slot)
        state = self.cli(
            "on-demand", "--replace-fixed", "0", "--evidence", "project only"
        )
        self.assertEqual(state["budget_mode"], "on_demand")
        preview = self.cli("generate", slot)
        args = ["generate", slot, "--submit", preview["preview"]]
        self.blocked_cli("confirm product", *args)
        self.t.approve_scope("gemini", self.spec)
        self.blocked_cli("explicit user request", *args)
        approval = self.t.a / "approval.json"
        save(
            approval,
            dict(read(approval), user_request="one image", requested_tokens=[]),
        )
        self.blocked_cli("explicitly requested", *args)
        self.send.assert_not_called()
        save(
            approval, dict(read(approval), requested_tokens=preview["requested_tokens"])
        )
        result = self.cli(*args)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(result["task"]["used"], 1)
        self.assertIsNone(result["task"]["available"])
        self.assertEqual(self.cli("on-demand", "--stop")["budget_mode"], "stopped")

    def test_review_one_reference_across_aplus_modules(self):
        slots = self.reuse(self.empty_reuse(), "--aplus", *["full"] * 4)["slots"]
        for slot in slots:
            self.t.edit(slot, ready=True, scene="product view", alt="display")
        preview = self.cli("series", *slots)
        self.assertEqual(preview["aplus_reference_review"], [slots])
        for card in read(self.root / preview["storyboard"]):
            self.assertNotIn("tattoo", card["prompt"].lower())
            self.assertIn("cloning samples", card["prompt"])
            self.assertNotIn("approved headline", card["prompt"])
        self.assertNotIn("aplus_reference_review", self.cli("series", slots[0]))
        self.send.assert_not_called()

    def test_same_module_frames_do_not_trigger_reference_review(self):
        from aplus import shared_reference_slots

        shots = {s: {"kind": "a-plus", "group": 1} for s in ("one", "two")}
        requests = [{"slot": s, "references": ["shared"]} for s in shots]
        self.assertEqual(shared_reference_slots(shots, requests), [])
        shots["two"]["group"] = 2
        requests[1]["references"] = ["different"]
        self.assertEqual(shared_reference_slots(shots, requests), [])

    def test_reuse_external_gpt_edit_no_photos(self):
        path = self.empty_reuse()
        self.profile.return_value = ("gpt_image", self.spec)
        result = self.reuse(
            path, "--kind", "lifestyle", "--edit", "replace backdrop with blue"
        )
        self.send.assert_not_called()
        slot = result["slots"][0]
        self.assertEqual(snapshot(self.root)["facts"], {})
        row = self.shoot_reuse([slot])[slot]
        self.assertEqual(self.send.call_args.args[1], "/v1/images/edits")
        self.assertEqual(self.send.call_args.args[2].count(b'name="image[]"'), 1)
        self.assertIn(b"replace backdrop with blue", self.send.call_args.args[2])
        self.assertEqual(row["ready"]["checks_requested"], [])
        explicit = self.cli("handoff", row["token"], "--checks")
        self.assertIn(
            "approved finished", str(explicit["files"][0]["checks_requested"])
        )
        self.assertEqual(self.send.call_count, 1)

    def test_reuse_listing_aplus_listing_keeps_previous_recipes(self):
        self.prepare(own=True)
        listing = self.design()
        token = self.pilot(listing)
        old = read(self.t.file)["shots"]
        added = self.reuse(token, "--aplus", "full", "full", "full")["slots"]
        self.assertEqual(len(added), 3)
        buf = io.BytesIO()
        Image.new("RGB", (1536, 864), "blue").save(buf, "PNG")
        inline = self.send.return_value["candidates"][0]["content"]["parts"][0][
            "inlineData"
        ]
        old_payload = inline["data"]
        inline["data"] = base64.b64encode(buf.getvalue()).decode()
        result = self.shoot_reuse(added)
        for slot in added:
            self.assertEqual(result[slot]["ready"]["mobile"]["size"], [600, 450])
        source = result[added[1]]["token"]
        more = self.reuse(source, "--native", "--kind", "main", "detail")["slots"]
        self.assertEqual(more, ["MAIN", "PT03"])
        inline["data"] = old_payload
        other = self.shoot_reuse(more)
        ledger = read(self.root / "logs/live.json")
        self.assertEqual(
            ledger[other["MAIN"]["token"]]["finished"]["files"],
            [ledger[source]["native_file"]],
        )
        self.assertEqual(self.send.call_count, 6)
        for slot, previous in old.items():
            self.assertEqual(read(self.t.file)["shots"][slot], previous)
        archive = handoff(
            self.root,
            [token, source, other["PT03"]["token"]],
            confirmation="user selected",
        )
        self.assertTrue(Path(archive["archive"]).is_file())
        self.assertEqual(self.cli("resume")["unanchored"], [])
        self.assertEqual(self.reuse(token, "--aplus", "full")["slots"], ["A-PLUS-04"])
        self.assertEqual(read(self.t.file)["shots"]["A-PLUS-04"]["group"], 4)

    def test_reuse_rechecks_approval_and_candidate(self):
        self.prepare(own=True)
        token = self.pilot(self.design())
        slot = self.reuse(token, "--kind", "white")["slots"][0]
        self.t.edit(slot, ready=True)
        self.t.approve_scope("gemini", self.spec)
        preview = self.cli("generate", slot)
        self.assertEqual(len(preview["requests"][0]["references"]), 1)
        decide(self.root, token, "revise", "wrong count")
        with self.assertRaisesRegex(ValueError, "rejected"):
            live.series(self.root, [slot], submit=preview["preview"])
        self.assertEqual(self.send.call_count, 1)

    def test_reuse_rejects_wrong_grant_and_tampered_external(self):
        path = self.empty_reuse()
        self.blocked_cli(
            "confirmation",
            "reuse",
            "--ref",
            str(path),
            "--evidence",
            " ",
            "--upload-to",
            ORIGIN,
            "--kind",
            "main",
        )
        self.blocked_cli(
            "distinct",
            "reuse",
            "--ref",
            str(path),
            "--ref",
            str(path),
            "--evidence",
            "selected",
            "--upload-to",
            ORIGIN,
            "--kind",
            "main",
        )
        result = self.reuse(path, "--kind", "white", "--new-style")
        slot = result["slots"][0]
        self.t.edit(slot, ready=True)
        self.spec["base_url"] = "https://different.invalid"
        with self.assertRaisesRegex(ValueError, "consent"):
            live.prepare(self.root, slot)
        self.spec["base_url"] = ORIGIN
        req = live.prepare(self.root, slot)
        self.assertNotIn("photographic style", req[6])
        (self.root / req[1]["finished"]["files"][0]).write_bytes(b"altered")
        with self.assertRaisesRegex(ValueError, "changed"):
            live.prepare(self.root, slot)
        self.send.assert_not_called()

    def test_reuse_respects_direction_and_budget(self):
        path = self.empty_reuse()
        result = self.reuse(
            path,
            "--kind",
            "detail",
            "--visible",
            "pattern",
            "--visible",
            "print_direction",
        )
        slot = result["slots"][0]
        self.t.edit(
            slot,
            ready=True,
            artwork=[
                {
                    "region": "surface",
                    "motif": "star",
                    "source": result["references"][0],
                    "source_view": "applied",
                    "target_view": "applied",
                }
            ],
        )
        self.assertFalse(live.prepare(self.root, slot)[1]["artwork"][0]["mirror"])
        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = 0
        save(self.root / "settings.json", cfg)
        with self.assertRaisesRegex(ValueError, "budget"):
            live.series(self.root, [slot])
        self.send.assert_not_called()

    def test_reuse_orders_three_images_and_limits_artwork_to_named_image(self):
        path = self.empty_reuse()
        paths = [path.with_name(f"input-{i}.png") for i in (1, 2)]
        for i, file in enumerate(paths):
            Image.new("RGB", (640, 640), (15, 10, i)).save(file)
        result = self.reuse(
            path,
            "--ref",
            str(paths[0]),
            "--ref",
            str(paths[1]),
            "--visible",
            "2.pattern",
            "--aplus",
            "full",
        )
        slot = result["slots"][0]
        item = {
            "region": "front",
            "motif": "star",
            "source": result["references"][0],
            "source_view": "original",
            "target_view": "original",
        }
        self.t.edit(slot, ready=True, artwork=[item])
        with self.assertRaisesRegex(ValueError, "trusted exact pattern"):
            live.prepare(self.root, slot)
        item["source"] = result["references"][1]
        self.t.edit(slot, artwork=[item])
        req = live.prepare(self.root, slot)
        self.assertEqual(req[1]["artwork"][0]["image"], 2)
        self.assertEqual(
            [sha(self.root / k) for k in req[1]["finished"]["files"]],
            [sha(path), sha(paths[0]), sha(paths[1])],
        )
        mobile = self.cli("aplus", "--mobile-only", slot)[0]
        self.t.edit(mobile, ready=True)
        self.assertEqual(
            live.prepare(self.root, mobile)[1]["references"], result["references"]
        )
        self.send.assert_not_called()

    def test_reuse_does_not_override_other_shots_or_ordinary_pilot(self):
        self.prepare(own=True)
        slots = self.design()
        path = self.root.parent / "external.png"
        Image.new("RGB", (512, 512), "teal").save(path)
        extra = self.reuse(path, "--kind", "detail")["slots"][0]
        self.t.edit(extra, ready=True)
        self.blocked_cli("approve pilot", "generate", slots[1])
        self.blocked_cli("separately", "series", slots[0], extra)
        self.reuse(path, "--slots", slots[1])
        self.t.edit(slots[1], ready=True)
        self.assertFalse(read(self.t.file)["shots"][slots[1]]["use_product_pilot"])
        self.assertNotIn("finished", read(self.t.file)["shots"][slots[0]])
        self.send.assert_not_called()

    def test_reuse_basic_and_external_competitor_copy(self):
        path = self.empty_reuse()
        slots = self.reuse(path, "--tier", "basic", "--aplus", "header")["slots"]
        self.assertEqual(read(self.t.file)["shots"][slots[0]]["size"], [970, 600])
        competitor = self.root / "input/competitor_refs/layout.png"
        competitor.write_bytes(path.read_bytes())
        scan(self.root)
        self.blocked_cli(
            "competitor or blocked",
            "reuse",
            "--ref",
            str(path),
            "--evidence",
            "looks good",
            "--upload-to",
            ORIGIN,
            "--kind",
            "white",
        )
        self.send.assert_not_called()

    def demand_project(self):
        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_images_per_task"] = None
        save(self.root / "settings.json", cfg)
        self.prepare()
        self.classify()
        slot = self.design()[0]
        first = self.cli("resume")["first_pass"]
        self.assertEqual(first["recommended"], "on_demand")
        self.assertEqual(first["fixed_options"], [2, 4])
        self.blocked_cli("budget", "generate", slot)
        result = self.cli("on-demand", "--evidence", "explicit uncapped project only")
        self.assertEqual(result["budget_mode"], "on_demand")
        self.assertIsNone(self.cli("resume")["first_pass"])
        self.send.assert_not_called()
        return slot

    def test_on_demand_requires_exact_user_batch_and_survives_revisions(self):
        slot = self.demand_project()
        approval = self.t.a / "approval.json"
        for index in range(3):
            if index:
                self.t.edit(
                    slot, scene=f"new view {index}", redesign_reason="user requested"
                )
            self.t.approve_scope("gemini", self.spec)
            batch = self.cli("series", slot, "--brief")
            self.assertIsNone(batch["after_batch_remaining"])
            self.assertEqual(batch["task"]["used"], index)
            self.assertEqual(batch["requested_tokens"], [batch["requests"][0]["token"]])
            base = read(approval)
            save(approval, dict(base, requested_tokens=batch["requested_tokens"]))
            self.blocked_cli(
                "explicit user request", "series", slot, "--submit", batch["preview"]
            )
            save(
                approval,
                dict(base, user_request="one picture", requested_tokens=["wrong"]),
            )
            self.blocked_cli(
                "explicitly requested", "series", slot, "--submit", batch["preview"]
            )
            self.assertEqual(self.send.call_count, index)
            save(
                approval,
                dict(
                    base,
                    user_request="one picture",
                    requested_tokens=batch["requested_tokens"],
                ),
            )
            result = self.cli("series", slot, "--submit", batch["preview"])
            self.assertEqual(result["results"][slot]["status"], "candidate")
            self.assertNotIn("explicit uncapped project", str(self.send.call_args))
            self.assertNotIn("one picture", str(self.send.call_args))
        self.t.edit(slot, scene="another shot")
        self.blocked_cli("reached 3", "generate", slot)
        self.assertEqual(self.send.call_count, 3)

    def test_on_demand_stop_invalidates_pending_approval_even_after_reactivation(self):
        slot = self.demand_project()
        self.t.approve_scope("gemini", self.spec)
        batch = self.cli("generate", slot)
        approval = self.t.a / "approval.json"
        save(
            approval,
            dict(
                read(approval),
                user_request="make one",
                requested_tokens=batch["requested_tokens"],
                unlimited_requests="legacy",
            ),
        )
        self.assertEqual(self.cli("on-demand", "--stop")["budget_mode"], "stopped")
        self.assertIn("stop paid", self.cli("resume")["next"])
        self.blocked_cli("budget", "generate", slot)
        self.cli("on-demand", "--evidence", "re-authorized uncapped project")
        self.blocked_cli(
            "confirm product", "generate", slot, "--submit", batch["preview"]
        )
        self.send.assert_not_called()

    def test_on_demand_preserves_fixed_limits_and_stops_on_payment_error(self):
        self.blocked_cli(
            "fixed request limit", "on-demand", "--evidence", "never raise the cap"
        )
        self.assertEqual(
            read(self.root / "settings.json")["budget"]["max_images_per_task"], 10
        )
        slot = self.demand_project()
        self.t.approve_scope("gemini", self.spec)
        batch = self.cli("generate", slot)
        approval = self.t.a / "approval.json"
        save(
            approval,
            dict(
                read(approval),
                user_request="make one",
                requested_tokens=batch["requested_tokens"],
            ),
        )
        self.send.side_effect = live.ProviderError(402, "payment required")
        result = self.blocked_cli("", "generate", slot, "--submit", batch["preview"])
        self.assertIn("balance", result["results"][slot]["action"])
        self.assertEqual(result["task"]["unknown"], 1)
        self.t.edit(slot, scene="new view")
        self.blocked_cli("reconcile", "generate", slot)
        self.assertEqual(self.send.call_count, 1)

    def test_artwork_uses_evidence_and_render_checks_survive_revisions(self):
        self.prepare()
        note_image(
            self.root,
            REF,
            ["pattern=flower", "print_direction=reverse print"],
            ["color"],
            "private source note",
            True,
            origin="supplier",
            form="original",
            match="exact",
            use="product",
            trust=["pattern", "print_direction"],
        )
        slot = self.design()[0]
        item = {
            "source": REF,
            "region": "front",
            "motif": "flower",
            "source_view": "paper",
            "target_view": "paper",
        }
        applied = dict(item, region="wrist", target_view="applied")
        self.t.edit(slot, artwork=[item, applied])
        self.t.approve_scope("gemini", self.spec)
        preview = self.cli("series", slot, "--full")
        req = preview["requests"][0]
        self.assertEqual(preview["after_batch_remaining"], 9)
        self.assertEqual(preview["max_body_bytes"], req["bytes"])
        self.assertEqual([p["mirror"] for p in req["artwork"]], [False, True])
        self.assertTrue(req["encoded_inputs"][0]["priority"])
        self.assertIn("mirror the motif horizontally once", req["prompt"])
        self.assertNotIn("private source note", req["prompt"])
        self.assertNotIn(REF, req["prompt"])
        self.assertEqual(
            read(Path(preview["storyboard"]))[0]["artwork"], req["artwork"]
        )
        self.send.assert_not_called()
        self.t.edit(slot, artwork=[item])
        with self.assertRaisesRegex(ValueError, "preview changed"):
            live.series(self.root, [slot], submit=preview["preview"])
        self.send.assert_not_called()
        self.t.edit(slot, artwork=[item, applied])
        result = self.cli("series", slot, "--submit", preview["preview"])["results"][
            slot
        ]
        self.assertEqual(result["ready"]["checks_requested"], [])
        settings = read(self.root / "settings.json")
        checks = self.cli("handoff", result["token"], "--checks")["files"][0][
            "checks_requested"
        ]
        self.assertEqual(read(self.root / "settings.json"), settings)
        self.assertEqual(
            self.cli("handoff", result["token"])["files"][0]["checks_requested"], []
        )
        self.assertEqual(len(checks), 2)
        self.assertIn("水平镜像一次", checks[1])
        token = result["token"]
        revise(
            self.root,
            slot,
            [("background", "soft light")],
            base=token,
            upload_to=ORIGIN,
            keep=["framing"],
        )
        before = read(self.t.file)
        for args in ({}, {"base": token, "drop": ["background"]}):
            with self.assertRaisesRegex(ValueError, "--only"):
                revise(self.root, slot, [("glare", "reduce glare")], only=True, **args)
        self.assertEqual(read(self.t.file), before)
        self.cli(
            "revise",
            slot,
            "--only",
            "--base",
            token,
            "--change",
            "glare",
            "reduce glare",
        )
        edit = live.series(self.root, [slot])["requests"][0]
        self.assertIn("wrist: Image 2", edit["prompt"])
        self.assertEqual(edit["preserve"], ["framing"])
        self.assertNotIn("soft light", edit["prompt"])
        self.assertEqual(edit["retired"], ["background"])
        self.t.edit(slot, artwork=[item])
        self.assertEqual(
            handoff(self.root, [token], checks=True)["files"][0]["checks_requested"],
            checks,
        )
        self.assertEqual(self.send.call_count, 1)

    def test_supplier_only_without_claims_or_silent_upload(self):
        self.prepare(grant=False)
        with self.assertRaisesRegex(ValueError, "incomplete identity"):
            snapshot(self.root)
        self.cli(
            "image-note",
            REF,
            "--fact",
            "shape=square",
            "--uncertain",
            "color",
            "--origin",
            "supplier",
            "--form",
            "retouched",
            "--match",
            "exact",
            "--use",
            "product",
            "--trust",
            "shape",
            "--evidence",
            "private note",
        )
        with (
            patch.object(Image, "open", side_effect=AssertionError),
            patch("project.sha", side_effect=AssertionError),
        ):
            self.assertEqual(self.cli("source-report")["mode"], "reference_only")
            self.assertEqual(
                self.cli("source-report", "--full")["sources"][REF]["trust"], ["shape"]
            )
        self.assertEqual(snapshot(self.root)["facts"], {})
        slots = self.design()
        self.assertEqual(read(self.t.file)["shots"][slots[0]]["source"], REF)
        with self.assertRaisesRegex(ValueError, "commercial edit"):
            job(self.root, slots[0])
        save(
            self.root / "rights.json",
            {
                REF: {
                    "commercial_edit": True,
                    "sha256": sha(self.root / "input" / REF),
                    "evidence": "licensed",
                }
            },
        )
        slots = self.design()
        with self.assertRaisesRegex(ValueError, "upload consent"):
            live.prepare(self.root, slots[0])
        self.send.assert_not_called()

    def test_product_reuse_gemini_and_local_pack(self):
        self.prepare()
        self.classify()
        slots = self.design()
        added = self.cli("aplus", "full")
        self.assertEqual(
            read(self.t.file)["shots"][added[0]]["source"],
            REF,
        )
        self.t.approve_scope("gemini", self.spec)
        token = self.pilot(slots)
        self.cli("confirm-pilot", token, "--evidence", "user selected")
        with self.assertRaisesRegex(ValueError, "consent"):
            live.series(self.root, slots)
        receipt = self.cli(
            "confirm-pilot",
            token,
            "--evidence",
            "same relay approved",
            "--upload-to",
            ORIGIN,
        )
        self.assertTrue(receipt["product_reuse_allowed"])
        self.assertFalse(receipt["style_allowed"])
        preview = self.cli("series", *slots)
        request = preview["requests"][0]
        self.assertEqual(request["visual_anchor"]["purpose"], "product")
        self.assertEqual(request["references"], [REF])
        board = read(self.root / preview["storyboard"])[0]
        self.assertEqual(board["inputs"][-1][1], "approved product appearance")
        text = board["prompt"]
        self.assertIn("visible shape", text)
        self.assertIn("Image 2 is the user-approved", text)
        self.assertIn("independently", text)
        for private in (
            "private observation",
            "unverified metal claim",
            "approved series style",
        ):
            self.assertNotIn(private, text)
        body = json.loads(live.prepare(self.root, slots[1])[4])
        self.assertEqual(len(body["contents"][0]["parts"]), 3)
        token2 = self.cli("series", *slots, "--submit", preview["preview"])["results"][
            slots[1]
        ]["token"]
        with patch.object(live, "profile", side_effect=AssertionError):
            self.assertIn(
                "archive", handoff(self.root, [token, token2], confirmation="chosen")
            )
        revise(self.root, slots[1], [("light", "soft")], base=token2, upload_to=ORIGIN)
        edited = live.prepare(self.root, slots[1])
        self.assertIn("Image 3 is the user-approved", edited[6])
        self.assertIn("Image 2 is a product reference", edited[6])
        self.assertNotIn("series style only", edited[6])
        self.assertEqual(self.send.call_count, 2)

    def test_third_party_gpt_and_revocation(self):
        self.prepare()
        self.classify(origin="third_party", form="scene")
        slots = self.design("gpt_image")
        token = self.pilot(slots)
        confirm_pilot(self.root, token, "approved", ORIGIN)
        outgoing = live.prepare(self.root, slots[1])
        self.assertEqual(outgoing[4].count(b'name="image[]"'), 2)
        self.assertEqual(outgoing[1]["encoded_inputs"][-1]["role"], "product")
        decide(self.root, token, "revise", "wrong shape")
        with self.assertRaises(ValueError):
            live.dispatch(self.root, [outgoing], read(self.root / "logs/live.json"), 1)
        self.assertEqual(self.send.call_count, 1)

    def test_mixed_conflict_and_retraction(self):
        self.prepare(own=True)
        self.classify(value="round")
        self.assertEqual(report(self.root)["mode"], "mixed")
        self.assertIn("shape", report(self.root)["conflicts"])
        slot = self.design()[0]
        self.assertEqual(job(self.root, slot)[1]["source"], OWN)
        self.t.edit(slot, roles={REF: "shape"})
        with self.assertRaisesRegex(ValueError, "conflicting attributes"):
            job(self.root, slot)
        note_image(self.root, REF, [], ["shape"], "uncertain", True)
        self.assertEqual(report(self.root, full=True)["sources"][REF]["trust"], [])
        with self.assertRaisesRegex(ValueError, "profile changed"):
            job(self.root, slot)
        self.classify()
        self.assertFalse(report(self.root)["conflicts"])
        self.t.make(REF, "navy")
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            job(self.root, slot)
        scan(self.root)
        self.assertIn(REF, report(self.root)["unclassified"])

    def test_variant_is_limited_to_shared_structure(self):
        self.prepare(own=True)
        for a in (
            {"match": "similar"},
            {"match": "unknown"},
            {"match": "variant"},
            {"field": "material"},
            {"match": "variant", "use": "detail", "field": "texture"},
            {"origin": "unknown"},
        ):
            with self.assertRaises(ValueError):
                self.classify(**a)
        self.classify(match="variant", use="detail", field="holes", value="round")
        slot = self.design()[0]
        self.t.edit(slot, roles={REF: "shared mounting hole"})
        text = prompt(self.root, slot, *job(self.root, slot))
        self.assertEqual(
            live.prepare(self.root, slot)[1]["whole_variant_references"], [REF]
        )
        self.assertIn("different variant", text)
        self.assertIn("visible holes", text)
        self.t.edit(slot, source=REF, roles={})
        with self.assertRaisesRegex(ValueError, "not approved for this role"):
            job(self.root, slot)
        self.classify(match="unknown", use="layout")
        slot = self.design()[0]
        self.t.edit(slot, roles={REF: "layout"})
        with self.assertRaisesRegex(ValueError, "not approved for this role"):
            job(self.root, slot)

    def test_product_pilot_opt_out_and_correction(self):
        self.prepare()
        self.classify()
        slots = self.design()
        self.t.edit(slots[1], use_product_pilot=False)
        self.t.approve_scope("gemini", self.spec)
        token = self.pilot(slots)
        confirm_pilot(self.root, token, "local approval")
        req = live.prepare(self.root, slots[1])
        self.assertNotIn("visual_anchor", req[1])
        self.assertEqual(req[1]["pilot_review"]["token"], token)
        self.assertEqual(len(json.loads(req[4])["contents"][0]["parts"]), 2)
        update(self.root, "shape", "round", "confirmed", "user correction", "user")
        with self.assertRaises(ValueError):
            live.prepare(self.root, slots[1])

    def test_ambiguous_supplier_fields_and_invalidated_photo_observation(self):
        self.prepare()
        self.classify()
        self.classify(SIDE, use="detail", value="round")
        slot = self.design()[0]
        with self.assertRaisesRegex(ValueError, "conflicting"):
            job(self.root, slot)
        self.classify(SIDE, use="layout", value="round")
        slot = self.design()[0]
        job(self.root, slot)
        self.send.assert_not_called()

    def test_own_variant_cannot_substantiate_facts(self):
        self.prepare(own=True)
        self.classify(
            OWN, origin="owner", form="original", match="variant", use="detail"
        )
        with self.assertRaisesRegex(ValueError, "original photo"):
            snapshot(self.root)
        with self.assertRaisesRegex(ValueError, "original photo"):
            update(self.root, "shape", "square", "confirmed", OWN, "photo")

    def test_no_silent_loss_of_originals_when_pilot_would_overflow(self):
        self.prepare(own=True)
        self.classify()
        self.classify(SIDE, use="detail")
        slots = self.design()
        self.t.edit(slots[1], roles={REF: "contour", SIDE: "shape"})
        self.t.approve_scope("gemini", self.spec)
        token = self.pilot(slots)
        confirm_pilot(self.root, token, "reuse", ORIGIN)
        with self.assertRaisesRegex(ValueError, "three inputs"):
            live.prepare(self.root, slots[1])
        self.assertEqual(self.send.call_count, 1)

    def test_existing_pilot_requires_renewed_consent_for_new_use(self):
        self.prepare(own=True)
        slots = self.design()
        design = read(self.t.file)
        for shot in design["shots"].values():
            del shot["use_product_pilot"]
        save(self.t.file, design)
        self.t.approve_scope("gemini", self.spec)
        token = self.pilot(slots)
        confirm_pilot(self.root, token, "old selection", ORIGIN)
        self.assertNotIn("visual_anchor", live.prepare(self.root, slots[1])[1])
        self.t.edit(slots[1], use_product_pilot=True)
        with self.assertRaisesRegex(ValueError, "consent"):
            live.prepare(self.root, slots[1])
        confirm_pilot(self.root, token, "new use approved", ORIGIN)
        self.assertEqual(
            live.prepare(self.root, slots[1])[1]["visual_anchor"]["purpose"], "product"
        )

    def confirmed(self, **facts):
        path = self.root / "input/product_info.json"
        save(path, dict(read(path), confirmed=facts))

    def test_supplier_only_uses_user_specs_but_not_private_fields(self):
        self.confirmed(color="burgundy", quantity=14, purchase_notes="private cost")
        self.prepare()
        self.classify()
        slots = self.design()
        for provider in ("gemini", "gpt_image"):
            self.profile.return_value = (provider, self.spec)
            req = live.prepare(self.root, slots[0])
            self.assertIn("burgundy", req[6])
            self.assertIn("14", req[6])
            self.assertNotIn("private cost", req[6])
            self.assertNotIn("unverified metal", req[6])

    def test_conflicting_count_requires_resolution_and_aliases_do_not_coexist(self):
        self.confirmed(component_count=14)
        self.prepare(own=True)
        path = self.t.a / "product_identity.json"
        data = read(path)
        data["facts"]["component_count"] = {
            "source": "photo",
            "asset": OWN,
            "value": 12,
        }
        save(path, data)
        self.assertIn("component_count", report(self.root)["conflicts"])
        slot = self.design()[0]
        with self.assertRaisesRegex(ValueError, "component_count"):
            live.prepare(self.root, slot)
        update(self.root, "count", "14", "confirmed", "explicit correction", "user")
        self.assertEqual(
            job(self.root, slot)[0]["facts"],
            {"shape": "square", "component_count": "14"},
        )
        self.assertNotIn("component_count", report(self.root)["conflicts"])
        with self.assertRaises(ValueError):
            update(self.root, "quantity", "12", "confirmed", OWN, "photo")

    def test_observation_disagreement_is_not_a_claim(self):
        self.prepare(own=True)
        self.classify()
        for key, count in [(OWN, "count=14"), (REF, "quantity=12")]:
            note_image(self.root, key, [count], [], "count in image", True)
        self.assertIn("component_count", report(self.root)["conflicts"])
        self.assertNotIn("component_count", snapshot(self.root)["facts"])

    def test_invalid_photo_correction_never_becomes_fact(self):
        self.prepare(own=True)
        for k, v in [
            ("shape", "triangle"),
            ("width", "20 cm"),
            ("material", "gold"),
            ("quantity", "14"),
        ]:
            with self.subTest(key=k), self.assertRaises(ValueError):
                update(self.root, k, v, "confirmed", OWN, "photo")
        self.assertFalse((self.t.a / "feature_updates.json").exists())
        note_image(self.root, OWN, ["count=14"], [], "complete contents", True)
        update(self.root, "component_count", "14", "confirmed", OWN, "photo")
        self.assertEqual(
            job(self.root, self.design()[0])[0]["facts"]["component_count"], "14"
        )

    def test_correction_rebinds_text_and_blocks_stale_literals(self):
        self.confirmed(component_count=12, width="10 cm")
        self.prepare(own=True)
        slot = self.design()[0]
        self.t.edit(
            slot,
            scene="Show exactly {count} pieces",
            approved_labels=["{component_count} Pieces", "Width {width}"],
        )
        for k, v in [("quantity", "14"), ("width", "20 cm")]:
            update(self.root, k, v, "confirmed", "corrected", "user")
        for provider in ("gemini", "gpt_image"):
            self.profile.return_value = (provider, self.spec)
            req = live.prepare(self.root, slot)
            self.assertIn("Show exactly 14 pieces", req[6])
            self.assertIn("14 Pieces", req[6])
            self.assertIn("7.87 in", req[6])
            self.assertNotIn("{count}", req[6])
            for changes in (
                {"approved_labels": ["12 pieces"]},
                {"scene": "Show exactly 12 pieces"},
                {"art_direction": "12件装"},
                {"approved_labels": ["Width 10 cm"]},
            ):
                self.t.edit(
                    slot,
                    **dict(
                        {
                            "scene": "display",
                            "approved_labels": [],
                            "art_direction": "clean",
                        },
                        **changes,
                    ),
                )
                with self.assertRaises(ValueError):
                    live.prepare(self.root, slot)
            self.t.edit(
                slot,
                scene="Show exactly {count} pieces",
                approved_labels=["{component_count} Pieces", "Width {width}"],
            )
        update(self.root, "count", "not known", "unknown", "retracted", "user")
        for label in ("{quantity} pcs", "12 pcs"):
            self.t.edit(slot, scene="show product", approved_labels=[label])
            with self.assertRaises(ValueError):
                live.prepare(self.root, slot)
        self.send.assert_not_called()

    def test_revision_keeps_initial_core_facts(self):
        self.confirmed(color="burgundy", component_count=14)
        self.prepare(own=True)
        slots = self.design()
        token = self.pilot(slots)
        revise(
            self.root, slots[0], [("lighting", "soft")], base=token, upload_to=ORIGIN
        )
        req = live.prepare(self.root, slots[0])
        self.assertIn("burgundy", req[6])
        self.assertIn("14", req[6])
        self.assertIn("Correct lighting: soft", req[6])

    def test_unused_layout_note_preserves_pack_but_changed_source_is_blocked(self):
        self.prepare(own=True)
        self.classify()
        slots = self.design()
        token = self.pilot(slots)
        confirm_pilot(self.root, token, "first", ORIGIN)
        self.classify(SIDE, match="similar", use="layout")
        self.assertIn("archive", handoff(self.root, [token], confirmation="approved"))
        self.assertEqual(
            live.prepare(self.root, slots[1])[1]["visual_anchor"]["token"], token
        )
        self.t.make(OWN, "navy")
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            handoff(self.root, [token], confirmation="approved")

    def test_switched_pilot_warns_about_existing_dependent_versions(self):
        self.prepare(own=True)
        slots = self.design()
        self.t.edit(slots[0], variants=["front", "side"])
        self.t.approve_scope("gemini", self.spec)

        def render():
            preview = self.cli("series", *slots)
            return self.cli("series", *slots, "--submit", preview["preview"])["results"]

        choices = render()
        first = choices[slots[0]]["token"]
        other = choices[slots[0] + "~2"]["token"]
        confirm_pilot(self.root, first, "selected", ORIGIN)
        item = render()[slots[1]]["token"]
        change = confirm_pilot(self.root, other, "new selection", ORIGIN)
        self.assertEqual(change["pilot_mismatches"], {item: slots[1]})
        pack = handoff(self.root, [other, item], confirmation="keep both")
        self.assertEqual(pack["pilot_mismatches"], {item: slots[1]})
        self.assertIn("archive", pack)
        self.assertEqual(self.send.call_count, 3)

    def test_decisions_only_hash_reviewed_candidate_until_full_recovery(self):
        self.prepare(own=True)
        slots = self.design()
        first = self.pilot(slots)
        confirm_pilot(self.root, first, "selected", ORIGIN)
        preview = self.cli("series", *slots)
        second = self.cli("series", *slots, "--submit", preview["preview"])["results"][
            slots[1]
        ]["token"]
        with patch("recovery.sha", wraps=sha) as hashes:
            self.cli("decide", second, "pass", "--evidence", "checked")
            self.assertEqual(hashes.call_count, 1)
        (self.root / read(self.root / "logs/live.json")[first]["file"]).write_bytes(
            b"changed"
        )
        self.assertEqual(self.cli("resume", "--brief")["damaged_count"], 1)

    def test_priority_follows_verified_detail_without_reordering_or_promoting_variants(
        self,
    ):
        self.prepare(own=True)
        self.classify(SIDE, use="detail", field="holes", value="round")
        self.classify(match="variant", use="detail")
        slot = self.design()[1]
        self.t.edit(slot, roles={SIDE: "detail", REF: "structure"})
        req = live.prepare(self.root, slot)[1]
        self.assertEqual(req["references"], [OWN, SIDE, REF])
        self.assertEqual(
            [bool(r.get("priority")) for r in req["encoded_inputs"]],
            [False, True, False],
        )
        for key in (REF, "invalid"):
            self.t.edit(slot, priority_reference=key)
            with self.assertRaisesRegex(ValueError, "priority_reference"):
                live.prepare(self.root, slot)

    def test_reviewing_candidate_does_not_replace_user_pilot_approval(self):
        self.prepare(own=True)
        slots = self.design()
        token = self.pilot(slots)
        confirm_pilot(self.root, token, "approved", ORIGIN)
        update(self.root, "count", "14", "confirmed", "correction", "user")
        decide(self.root, token, "pass", "reviewed")
        self.assertEqual(self.cli("resume", "--brief")["reconfirm_pilots"], [slots[0]])
        with self.assertRaisesRegex(ValueError, "reconfirm pilot"):
            live.prepare(self.root, slots[1])
        confirm_pilot(self.root, token, "user confirmed after correction", ORIGIN)
        self.assertEqual(
            live.prepare(self.root, slots[1])[1]["visual_anchor"]["token"], token
        )

    def test_legacy_photo_cannot_invent_corrections_and_count_alias_can_be_withdrawn(
        self,
    ):
        scan(self.root)
        with self.assertRaisesRegex(ValueError, "record the visible"):
            update(self.root, "shape", "triangle", "confirmed", OWN, "photo")
        note_image(self.root, OWN, ["count=3"], [], "visible")
        row = note_image(self.root, OWN, [], ["quantity"], "actually hidden", True)[
            "image"
        ]
        self.assertEqual(row["facts"], {})
        self.assertIn("quantity", row["uncertain"])

    def test_bound_storyboard_and_correction_rechecked_before_submit(self):
        self.confirmed(component_count=12)
        self.prepare(own=True)
        slot = self.design()[0]
        self.t.edit(
            slot,
            scene="Show {quantity} pieces",
            approved_labels=["{component_count} pcs"],
        )
        self.t.approve_scope("gemini", self.spec)
        preview = self.cli("series", slot)
        from pathlib import Path

        self.assertEqual(
            read(Path(preview["storyboard"]))[0]["scene"], "Show 12 pieces"
        )
        update(self.root, "quantity", "14", "confirmed", "correction", "user")
        self.t.approve_scope("gemini", self.spec)
        with self.assertRaisesRegex(ValueError, "preview changed"):
            live.series(self.root, [slot], submit=preview["preview"])
        fresh = self.cli("series", slot, "--full")
        self.assertIn("Show 14 pieces", fresh["requests"][0]["prompt"])
        self.cli("series", slot, "--submit", fresh["preview"])
        self.assertEqual(self.send.call_count, 1)
