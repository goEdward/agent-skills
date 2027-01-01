"""Run evidence and packaging checks even on hosts with no imaging packages."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from project import (
    asset,
    digest,
    init,
    inventory,
    plan,
    prompt,
    read,
    save,
    sha,
    snapshot,
    valid_slot,
)


class Contracts(unittest.TestCase):
    def test_model_switch_stays_on_relay(self):
        entry = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for term in (
            "换 GPT",
            "--provider gpt_image",
            "/v1/images/edits",
            "禁止把对话内置生图列为选项",
            "禁止重放未决请求",
        ):
            self.assertIn(term, entry)

    def test_gallery_overview_no_setup(self):
        from references_inbox import overview

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "missing"
            result = overview(
                [
                    "EXAMPLE001",
                    "https://amazon.com/dp/EXAMPLE001?track=one",
                    "bad",
                    "EXAMPLE002",
                ],
                root,
            )
            self.assertFalse(root.exists())
            self.assertEqual(result["invalid_inputs"], [3])
            self.assertEqual(
                [p["inputs"] for p in result["pages"].values()], [[1, 2], [4]]
            )
            self.assertNotIn("track", str(result))

    def test_gallery_overview_only_verified_listing(self):
        from project import save, sha
        from references_inbox import canonical, overview

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            key = "competitor_refs/" + "a" * 64 + ".png"
            source = root / "input" / key
            source.parent.mkdir(parents=True)
            source.write_bytes(b"fixture")
            url = canonical("EXAMPLE001")
            row = {"section": "main", "asset": key, "sha256": sha(source)}
            other = dict(row, section="brand", asset=key.replace("a" * 64, "b" * 64))
            (root / "input" / other["asset"]).write_bytes(b"fixture")
            save(
                root / "analysis/browser_sources.json",
                {url: {"status": "ok", "assets": [other, row, row]}},
            )
            self.assertEqual(overview([url], root)["pages"][url]["gallery"], [key])
            source.write_bytes(b"changed")
            self.assertEqual(overview([url], root)["pages"][url]["gallery"], [])

    def test_bundled_links(self):
        for f in SKILL.rglob("*.md"):
            for link in re.findall(r"\]\(([^)]+)\)", f.read_text(encoding="utf8")):
                if "://" not in link and not link.startswith("#"):
                    self.assertTrue((f.parent / link.split("#")[0]).is_file(), link)

    def test_private_project(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base) / "DEMO"
            init(root)
            self.assertRaises(ValueError, init, root)
            self.assertRaises(ValueError, snapshot, root)
            self.assertEqual(read(root / "rights.json"), {})
            self.assertFalse(read(root / "settings.json")["allow_upload"])

    def test_license_bound_to_bytes_and_role(self):
        with tempfile.TemporaryDirectory() as base:
            root = Path(base) / "SKU"
            init(root)
            k = "supplier_photos/sample"
            source = root / "input" / k
            source.write_bytes(b"rights demonstration")
            state = {"hashes": {k: sha(source)}, "rights": {}}
            self.assertRaises(ValueError, asset, root, state, k)
            state["rights"][k] = {
                "sha256": sha(source),
                "commercial_edit": True,
                "evidence": "test only",
            }
            self.assertEqual(asset(root, state, k), source)
            self.assertRaises(ValueError, asset, root, state, k, "background")
            source.write_bytes(b"different image")
            self.assertRaises(ValueError, asset, root, state, k)

    def test_slot_confinement(self):
        for bad in ("../MAIN", "A-PLUS/../../", "PT01\\outside", "ABS", "MAIN "):
            self.assertRaises(ValueError, valid_slot, bad)

    def test_observations_and_lighting(self):
        # Metadata fixtures only. No image decoder, visual model or renderer.
        with tempfile.TemporaryDirectory() as base:
            root = Path(base) / "DEMO"
            init(root)
            a = root / "analysis"
            own = "self_photos/front.json"
            ref = "competitor_refs/kitchen.json"
            for key in (own, ref):
                save(root / "input" / key, {"fixture": key})
            info, hashes = inventory(root)
            revision = digest([info, hashes])
            save(
                a / "asset_manifest.json",
                {
                    "revision": revision,
                    "files": {k: {"sha256": v} for k, v in hashes.items()},
                },
            )
            profile = read(a / "product_identity.json")
            profile.update(
                revision=revision,
                reviewed=list(hashes),
                observations={
                    own: {
                        "sha256": hashes[own],
                        "original_checked": True,
                        "notes": "front panel",
                    }
                },
            )
            profile["facts"]["shape"] = {
                "source": "photo",
                "asset": own,
                "value": "rectangle",
            }
            save(a / "product_identity.json", profile)
            save(
                a / "visual_brief.json",
                {
                    "audience": "home cooks",
                    "camera": "front",
                    "lighting": "daylight",
                    "layout": "center",
                },
            )
            item = {
                "asset": ref,
                "kind": "lifestyle",
                "scene": "kitchen",
                "layout": "top left",
                "lighting": "warm side light",
            }
            path = a / "competitor_analysis.json"
            save(path, {"studies": [item]})
            with self.assertRaisesRegex(ValueError, "missing image observations"):
                plan(root)
            for h, checked in (("old", True), (hashes[ref], False)):
                item["observation"] = {
                    "sha256": h,
                    "original_checked": checked,
                    "notes": "private observation",
                }
                save(path, {"studies": [item]})
                with self.assertRaisesRegex(ValueError, "stale original"):
                    plan(root)
            item["observation"]["original_checked"] = True
            save(path, {"studies": [item]})
            plan(root, sequence=True)
            row = read(a / "image_plan.json")["shots"]["PT01"]
            state = snapshot(root)
            text = prompt(root, "PT01", state, row)
            self.assertIn("warm side light", text)
            self.assertNotIn("private observation", text)
            del row["lighting"]
            self.assertIn("daylight", prompt(root, "PT01", state, row))

    def test_ready_to_configure_provider_template(self):
        cfg = read(SKILL / "config/providers.example.json")
        self.assertEqual(cfg["default"], "gemini")
        for name, model, protocol in (
            ("gemini", "gemini-nano-banana-3", "gemini"),
            ("gpt_image", "gpt-image-2.6-sunburst", "gpt_image"),
        ):
            row = cfg["providers"][name]
            self.assertEqual(row["model"], model)
            self.assertEqual(row["protocol"], protocol)
            self.assertEqual(row["auth"], {"type": "bearer"})
            self.assertEqual(row["timeout_seconds"], 120)
            self.assertEqual(row["api_key_env"], "IMAGE_API_KEY")
            self.assertTrue(row["enabled"])
            self.assertEqual(row["base_url"], "")
        self.assertEqual(
            (SKILL / "templates/config.example.env").read_text(encoding="utf8"),
            "IMAGE_API_KEY=\n",
        )
        from provider_setup import valid_origin

        for value in ("https://proxy.example", "https://proxy.example/"):
            self.assertEqual(valid_origin(value), "https://proxy.example")
        for value in (
            "http://proxy.example",
            "https://api.openai.com",
            "https://generativelanguage.googleapis.com.",
            "https://user:pass" + chr(64) + "proxy.example",
            "https://proxy.example/v1",
            "https://proxy.example/?key=x",
            "",
        ):
            with self.assertRaises(ValueError):
                valid_origin(value)

    def test_private_provider_configuration_uses_one_hidden_key(self):
        import stat
        from unittest.mock import patch

        from provider_setup import configure

        with tempfile.TemporaryDirectory() as base:
            values = iter(("shared-secret", ""))
            with patch(
                "provider_setup.getpass.getpass", side_effect=lambda _: next(values)
            ):
                result = configure(
                    "https://proxy.example/",
                    None,
                    None,
                    secret_reader=lambda _: next(values),
                    target=Path(base),
                )
            cfg = read(Path(base) / "providers.json")
            keys = (Path(base) / "config.env").read_text()
            self.assertEqual(
                set(keys.splitlines()),
                {"IMAGE_API_KEY=shared-secret", "GPT_IMAGE_API_KEY=shared-secret"},
            )
            self.assertNotIn("shared-secret", json.dumps(result))
            self.assertNotIn(
                "shared-secret", (Path(base) / "providers.json").read_text()
            )
            self.assertTrue(
                all(
                    row["enabled"] and row["base_url"] == "https://proxy.example"
                    for row in cfg["providers"].values()
                )
            )
            if sys.platform != "win32":
                self.assertEqual(
                    stat.S_IMODE((Path(base) / "config.env").stat().st_mode), 0o600
                )

    def test_image_budget_defaults_are_separate_and_scoped(self):
        root = Path(__file__).resolve().parents[1]
        defaults = json.loads((root / "config/defaults.json").read_text())
        manifest = json.loads((root / "skill.manifest.json").read_text())
        docs = (root / "references/recovery.md").read_text()
        self.assertEqual(defaults["max_request_bytes"], 12_000_000)
        self.assertEqual(defaults["budget"]["max_parallel_requests"], 8)
        self.assertEqual(manifest["version"], "0.24.0")
        self.assertEqual(defaults["review_mode"], "quick")
        self.assertIn("不改动 Codex 全局 Token 设置", docs)
        self.assertIn("20000000", docs)
        self.assertIn("30000000", docs)
