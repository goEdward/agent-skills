"""Mixed-source evidence and approved pilot reuse with offline provider fixtures."""

import base64
import io
import json
import unittest
from contextlib import redirect_stdout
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
