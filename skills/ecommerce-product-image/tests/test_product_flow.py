"""Offline integration of intake, product corrections, approvals and handoff."""

import base64
import io
import json
import shutil
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import test_studio as fixture

# isort: split
import product
import project
from features import update
from handoff import handoff
from image_notes import note_image
from PIL import Image
from project import init, read, save, scan, sha
from providers import live, task
from recovery import decide, resume
from revisions import restore, revise
from selection import confirm_pilot

ORIGIN = "https://example.invalid"
OWN = fixture.OWN


class ProductFlow(unittest.TestCase):
    def setUp(self):
        self.t = fixture.Studio()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        self.root = self.t.root
        self.enterContext(patch("socket.socket", side_effect=AssertionError("offline")))

    def test_intake_rename_and_evidence_class(self):
        dest = self.root.parent / "INTAKE"
        self.enterContext(
            patch(
                "preview_budget.location",
                side_effect=lambda p: (p / "reports/preview", "task"),
            )
        )

        def cli(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                product.main(["-p", str(dest), *map(str, args)])
            return json.loads(output.getvalue())

        image = self.root / "input" / OWN
        self.t.make("self_photos/second.png", "yellow")
        self.t.make("self_photos/third.png", "blue")
        first = cli("peek", image, image.parent, "--kind", "self_photos")
        self.assertEqual((first["distinct"], first["next_offset"]), (3, 2))
        photo = first["previews"][0]
        self.assertTrue((dest / photo["file"]).is_file())
        key = photo["input"]
        note = cli("image-note", key, "--fact", "count=3", "--evidence", "front")
        self.assertTrue((dest / note["file"]).exists())
        self.assertEqual(cli("image-notes", "--source", key)["pending_import"], 1)
        last = cli("peek", image, image.parent, "--kind", "self_photos", "--offset", 2)
        self.assertIsNone(last["next_offset"])
        for kind in ("self_photos", "supplier_photos"):
            folder = dest / "input" / kind
            folder.mkdir(parents=True)
            shutil.copyfile(image, folder / "new.png")
        shutil.copyfile(image.parent / "second.png", dest / "input" / OWN)
        self.assertEqual(cli("init")["inherited_notes"], 1)
        notes = cli("image-notes")["images"]
        self.assertEqual(
            [row["source"]["key"] for row in notes], ["self_photos/new.png"]
        )
        reused = cli("preview", "self_photos/new.png")
        self.assertEqual(reused["bytes"], 0)
        self.assertEqual(reused["budget"], last["budget"])

    def test_local_notes_do_not_grant_rights_or_keep_retracted_counts(self):
        for kind in ("supplier_photos", "competitor_refs"):
            key = kind + "/study.png"
            self.t.make(key, "green")
            scan(self.root)
            note_image(self.root, key, ["count=3", "shape=round"], [], "front")
            corrected = note_image(
                self.root, key, [], ["count"], "occlusion", update=True
            )
            self.assertEqual(corrected["image"]["facts"], {"shape": "round"})
            self.assertEqual(corrected["image"]["uncertain"], ["count"])
        self.assertEqual(read(self.root / "rights.json"), {})
        save(self.root / "rights.json", {key: {"blocked": True}})
        with self.assertRaises(ValueError):
            note_image(self.root, key, ["shape=round"], [], "front")

    def test_on_demand_shared_grant_honors_local_limits_and_stop(self):
        from providers.preflight import within_budget

        child = self.root / "versions" / "r2" / self.root.name
        init(child)
        with self.assertRaisesRegex(ValueError, "explicit"):
            task.set_on_demand(self.root, " ")
        with self.assertRaisesRegex(ValueError, "original project"):
            task.set_on_demand(child, "child")
        self.assertEqual(task.usage(child)["budget_mode"], "unconfirmed")
        task.set_on_demand(self.root, "one project without a count cap")
        self.assertFalse(read(self.root / "settings.json")["allow_upload"])
        self.assertTrue(within_budget(child, 100))
        task.check_batch(child, [("a", {"slot": "PT01"})])
        task.account(child, persist=True)
        cfg = read(child / "settings.json")
        cfg["budget"]["max_images_per_task"] = 1
        save(child / "settings.json", cfg)
        self.assertEqual(task.usage(child)["remaining"], 1)
        self.assertFalse(within_budget(child, 2))
        with self.assertRaisesRegex(ValueError, "version request budget"):
            task.check_batch(child, [(k, {"slot": "PT01"}) for k in "ab"])
        task.set_on_demand(self.root, None)
        with self.assertRaisesRegex(ValueError, "stopped"):
            task.check_batch(child, [("a", {"slot": "PT01"})])

    def test_on_demand_never_supersedes_money_or_shared_count_limit(self):
        cfg = read(self.root / "settings.json")
        cfg["budget"]["max_cost_per_task"] = 1
        save(self.root / "settings.json", cfg)
        with self.assertRaisesRegex(ValueError, "monetary"):
            task.set_on_demand(self.root, "test")
        child = self.root / "versions" / "r2" / self.root.name
        init(child)
        with self.assertRaisesRegex(ValueError, "monetary"):
            task.check_batch(child, [("t", {"slot": "MAIN"})])
        cfg["budget"].update(max_images_per_task=1, max_cost_per_task=None)
        save(self.root / "settings.json", cfg)
        task.account(child, persist=True)
        cfg["budget"]["max_images_per_task"] = None
        save(self.root / "settings.json", cfg)
        with self.assertRaisesRegex(ValueError, "fixed request limit"):
            task.set_on_demand(self.root, "test")

    def test_migration_keeps_history_unknowns_and_independent_version_caps(self):
        child = self.root / "versions" / "copy" / self.root.name
        other = self.root / "versions" / "other" / self.root.name
        for folder in (self.root, child, other):
            if folder != self.root:
                init(folder)
            cfg = read(folder / "settings.json")
            cfg["budget"]["max_images_per_task"] = 1
            save(folder / "settings.json", cfg)
        save(child / "logs/live.json", {"key": {"slot": "PT01", "status": "unknown"}})
        task.account(child, persist=True)
        ledger = self.root / "request-ledger.json"
        before = read(ledger)
        with self.assertRaisesRegex(ValueError, "fixed request limit"):
            task.set_on_demand(self.root, "wrong count", replace_fixed=2)
        with self.assertRaisesRegex(ValueError, "version name"):
            task.set_on_demand(self.root, "bad path", replace_fixed=1, versions=[".."])
        self.assertIsNone(task.demand_grant(self.root))
        self.assertEqual(read(ledger), before)
        task.set_on_demand(
            self.root, "project and copy", replace_fixed=1, versions=["copy"]
        )
        self.assertEqual(read(ledger), dict(before, max_images_per_task=None))
        self.assertEqual(task.usage(other)["version_limit"], 1)
        self.assertEqual(task.usage(child)["available"], 0)
        self.assertEqual(task.usage(child)["unknown"], 1)
        with self.assertRaisesRegex(ValueError, "unresolved request"):
            task.check_batch(child, [("fresh", {"slot": "MAIN"})])
        save(
            child / "logs/live.json",
            {"key": {"slot": "PT01", "status": "unknown", "acknowledged_charge": True}},
        )
        self.assertIsNone(task.usage(child)["available"])
        with self.assertRaisesRegex(ValueError, "do not replay"):
            task.check_batch(child, [("key", {"slot": "PT01"})])
        task.check_batch(child, [("fresh", {"slot": "MAIN"})])
        task.set_on_demand(self.root, None)
        self.assertEqual(task.usage(other)["available"], 0)
        with self.assertRaisesRegex(ValueError, "stopped"):
            task.check_batch(child, [("fresh", {"slot": "MAIN"})])

    def test_migration_preflights_every_file_and_fails_closed_on_interruption(self):
        child = self.root / "versions" / "local" / self.root.name
        init(child)
        for folder in (self.root, child):
            cfg = read(folder / "settings.json")
            cfg["budget"]["max_images_per_task"] = 4
            save(folder / "settings.json", cfg)
        for changes, reason in [
            ({"max_cost_per_image": 1}, "monetary"),
            ({"max_images_per_task": 2}, "conflicts"),
        ]:
            save(
                child / "settings.json",
                dict(cfg, budget=dict(cfg["budget"], **changes)),
            )
            with self.assertRaisesRegex(ValueError, reason):
                task.set_on_demand(
                    self.root, "authorized", replace_fixed=4, versions=["local"]
                )
            self.assertEqual(task.usage(self.root)["limit"], 4)
            self.assertIsNone(task.demand_grant(self.root))
        save(child / "settings.json", cfg)

        def interrupted(path, data):
            if path == child.resolve() / "settings.json":
                raise OSError("interrupted")
            save(path, data)

        with (
            patch.object(task, "save", side_effect=interrupted),
            self.assertRaises(OSError),
        ):
            task.set_on_demand(
                self.root, "authorized", replace_fixed=4, versions=["local"]
            )
        self.assertEqual(task.usage(child)["budget_mode"], "stopped")
        with self.assertRaisesRegex(ValueError, "stopped"):
            task.check_batch(child, [("fresh", {"slot": "MAIN"})])

    def test_estimate_matches_dispatch_after_reserves(self):
        from aplus_design import estimate

        cfg = read(self.root / "settings.json")
        cfg["budget"].update(max_images_per_task=5, reserve_images=2)
        save(self.root / "settings.json", cfg)
        result = estimate(self.root, [], "premium")
        self.assertEqual(result["budget"]["remaining"], 5)
        self.assertEqual(result["budget"]["available"], 3)
        self.assertEqual(result["gap"], 1)
        requests = [(str(i), {"slot": f"PT{i:02d}"}) for i in range(4)]
        task.check_batch(self.root, requests[:3])
        with self.assertRaisesRegex(ValueError, "gap 1"):
            task.check_batch(self.root, requests)

    def test_parent_and_ledger_cannot_raise_each_other(self):
        parent = self.root
        cfg = read(parent / "settings.json")
        cfg["budget"]["max_images_per_task"] = 5
        save(parent / "settings.json", cfg)
        child = parent / "versions" / "v2" / parent.name
        init(child)
        save(parent / "logs/live.json", {"a": {"slot": "MAIN", "status": "candidate"}})
        task.account(child, persist=True)
        cfg["budget"]["max_images_per_task"] = 1
        save(parent / "settings.json", cfg)
        self.assertEqual(task.usage(child)["remaining"], 0)
        with self.assertRaisesRegex(ValueError, "shared request budget"):
            task.check_batch(child, [("b", {"slot": "PT01"})])
        task.account(child, persist=True)
        cfg["budget"]["max_images_per_task"] = 8
        save(parent / "settings.json", cfg)
        self.assertEqual(task.usage(child)["limit"], 5)
        cfg["budget"]["max_images_per_task"] = 2
        save(child / "settings.json", cfg)
        self.assertEqual(task.usage(child)["remaining"], 2)
        with self.assertRaisesRegex(ValueError, "version request budget"):
            task.check_batch(child, [(k, {"slot": "PT01"}) for k in "bcd"])

    def design(self, count=2, variants=False, style=False):
        cfg = read(self.root / "settings.json")
        cfg["allow_upload"] = True
        cfg["budget"]["max_images_per_task"] = 12
        save(self.root / "settings.json", cfg)
        save(
            self.root / "rights.json",
            {OWN: {"sha256": sha(self.root / "input" / OWN), "upload_to": ORIGIN}},
        )
        slot = self.t.bind(
            "lifestyle",
            route="C",
            priority="standard",
            use_style=False,
            art_direction="plain",
            fact_keys=["shape"],
        )
        plan = read(self.t.file)
        for i in range(2, count + 1):
            plan["shots"][f"PT{i:02}"] = dict(
                plan["shots"][slot],
                scene=f"view {i}",
                use_style=style,
                fact_keys=["shape", "trim"]
                if i == 2 and (self.t.a / "feature_updates.json").exists()
                else ["shape"],
            )
        if variants:
            plan["shots"][slot]["variants"] = ["front", "side", "top"]
        save(self.t.file, plan)
        spec = {"base_url": ORIGIN, "model": "fixture"}
        self.t.approve_scope("gemini", spec)
        buf = io.BytesIO()
        with Image.open(self.root / "input" / OWN) as mock:
            mock.resize((500, 500)).save(buf, "PNG")
        part = {"inlineData": {"data": base64.b64encode(buf.getvalue()).decode()}}
        self.profile = self.enterContext(
            patch.object(live, "profile", return_value=("gemini", spec))
        )
        self.send = self.enterContext(
            patch.object(
                live,
                "send",
                return_value={"candidates": [{"content": {"parts": [part]}}]},
            )
        )
        return list(plan["shots"])

    def invoke(self, slots, submit=None):
        return product.api_series(
            self.root,
            SimpleNamespace(
                slots=slots,
                command="series",
                provider="gemini",
                submit=submit,
                brief=True,
            ),
        )

    def render(self, slots):
        return {
            k: v["token"]
            for k, v in self.invoke(slots, self.invoke(slots)["preview"])[
                "results"
            ].items()
        }

    def test_batch_uses_fresh_inventory_and_local_pack(self):
        slots = self.design(7)
        first = self.render(slots)
        self.assertEqual(list(first), ["PT01"])
        pilot = first["PT01"]
        with self.assertRaises(ValueError):
            self.invoke(slots[1:])
        confirm_pilot(self.root, pilot, "user checked product")
        with patch.object(project, "inventory", wraps=project.inventory) as scans:
            preview = self.invoke(slots)
            self.assertEqual(scans.call_count, 1)
            self.assertEqual(len(preview["requests"]), 6)
            for req in preview["requests"]:
                self.assertEqual(req["pilot_review"]["token"], pilot)
                self.assertNotIn("visual_anchor", req)
                self.assertEqual(req["references"], [OWN])
            body = json.loads(live.prepare(self.root, "PT02")[4])
            self.assertEqual(len(body["contents"][0]["parts"]), 2)
            scans.reset_mock()
            results = self.invoke(slots, preview["preview"])["results"]
            self.assertEqual(scans.call_count, 2)
            tokens = [pilot] + [v["token"] for v in results.values()]
            self.profile.side_effect = AssertionError("no provider for local checks")
            cfg = read(self.root / "settings.json")
            cfg["allow_upload"] = False
            save(self.root / "settings.json", cfg)
            scans.reset_mock()
            self.assertIn(
                "archive", handoff(self.root, tokens, confirmation="user selection")
            )
            self.assertEqual(scans.call_count, 1)
            self.assertEqual(self.send.call_count, 7)
            self.t.make(OWN, "orange")
            with self.assertRaisesRegex(ValueError, "inputs changed"):
                handoff(self.root, tokens, confirmation="user selection")

    def test_unstyled_review_and_tamper_detection(self):
        from collection_review import board

        slots = self.design(1)
        token = self.render(slots)["PT01"]
        self.profile.side_effect = AssertionError("offline")
        live.choose(self.root, token, "checked")
        report = board(self.root)
        path = self.root / "reports/collection" / report["review"]
        review = read(path)
        self.assertNotIn("cohesion", review["scores"])
        review.update(scores=dict.fromkeys(review["scores"], 95), notes="checked")
        review["items"]["PT01"].update(identity=True, facts=True, evidence="checked")
        save(path, review)
        self.assertEqual(board(self.root)["status"], "reviewed")
        recipe = self.root / "reports/recipes" / (token + ".json")
        save(recipe, dict(read(recipe), token="other"))
        with self.assertRaisesRegex(ValueError, "recipe changed"):
            handoff(self.root, [token], confirmation="checked")

    def test_pilot_variants_style_opt_in_and_switch(self):
        slots = self.design(variants=True, style=True)
        results = self.render(slots)
        self.assertEqual(set(results), {"PT01", "PT01~2", "PT01~3"})
        choice = results["PT01~2"]
        confirm_pilot(self.root, results["PT01~3"], "third")
        confirm_pilot(self.root, choice, "second")
        status = resume(self.root)
        self.assertEqual(status["pilots"]["PT01"]["token"], choice)
        self.assertEqual(status["slots"]["PT01"]["current"], choice)
        with self.assertRaisesRegex(ValueError, "consent"):
            self.invoke(slots)
        confirm_pilot(self.root, choice, "optional light", ORIGIN)
        req = self.invoke(slots)["requests"][0]
        self.assertEqual(req["visual_anchor"]["token"], choice)
        body = json.loads(live.prepare(self.root, "PT02")[4])
        self.assertEqual(len(body["contents"][0]["parts"]), 3)
        decide(self.root, choice, "revise", "wrong count")
        for action in (
            lambda: confirm_pilot(self.root, choice, "wrong"),
            lambda: revise(
                self.root, "PT01", [("lighting", "soft")], base=choice, upload_to=ORIGIN
            ),
            lambda: self.invoke(slots),
        ):
            with self.assertRaises(ValueError):
                action()

    def test_incremental_corrections_do_not_read_images(self):
        update(self.root, "trim", "blue", "confirmed", "specified", "user")
        slots = self.design(3)
        pilot = self.render(slots)["PT01"]
        confirm_pilot(self.root, pilot, "checked")
        others = self.render(slots)
        with (
            patch.object(project, "inventory", side_effect=AssertionError),
            patch.object(Image, "open", side_effect=AssertionError),
            patch("features.sha", side_effect=AssertionError),
            patch("recovery.resume", side_effect=AssertionError),
            redirect_stdout(io.StringIO()) as output,
        ):
            product.main(
                [
                    "-p",
                    str(self.root),
                    "feature",
                    "trim",
                    "red",
                    "--status",
                    "confirmed",
                    "--source",
                    "user",
                    "--evidence",
                    "corrected",
                ]
            )
            impact = json.loads(output.getvalue())
        self.assertEqual(impact["check_shots"], ["PT02"])
        self.assertEqual(impact["candidates_to_review"], 1)
        self.assertEqual(self.send.call_count, 3)
        with self.assertRaisesRegex(ValueError, "user evidence"):
            update(self.root, "trim", "green", "confirmed", OWN, "photo")
        for action in (
            lambda: restore(self.root, others["PT02"]),
            lambda: handoff(self.root, [others["PT02"]], confirmation="selected"),
        ):
            with self.assertRaisesRegex(ValueError, "corrected facts"):
                action()
        handoff(self.root, [others["PT03"]], confirmation="selected")
        decide(self.root, others["PT02"], "pass", "checked corrected trim")
        handoff(self.root, [others["PT02"]], confirmation="checked")
        self.assertEqual(
            update(self.root, "count", "2", "confirmed", "user counted", "user")[
                "candidates_to_review"
            ],
            3,
        )
        with self.assertRaises(ValueError):
            self.invoke(slots)
        self.assertEqual(self.send.call_count, 3)
