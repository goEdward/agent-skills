"""Run evidence and packaging checks even on hosts with no imaging packages."""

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

    def test_no_wire_defaults(self):
        cfg = read(SKILL / "config/providers.example.json")
        for name in ["gemini", "gpt_image"]:
            provider = cfg["providers"][name]
            for field in [
                "enabled",
                "protocol",
                "base_url",
                "model",
                "pricing",
                "capabilities",
            ]:
                self.assertFalse(provider[field])
