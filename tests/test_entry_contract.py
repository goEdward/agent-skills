import json
import runpy
import tempfile
import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"
auditor = runpy.run_path(str(SKILLS / "skill-auditor/scripts/auditor.py"))


class EntryContract(unittest.TestCase):
    def test_entries(self):
        for skill in SKILLS.glob("*/skill.manifest.json"):
            root = skill.parent
            data = json.loads(skill.read_text(encoding="utf-8"))
            self.assertEqual(data["name"], root.name)
            self.assertEqual(data["entry"], "SKILL.md")
            self.assertEqual(data.get("agentOverrides", {}), {
                p.parent.name: p.relative_to(root).as_posix() for p in root.glob("agents/*/SKILL.md")
            })
            for client, directory in data.get("agentRules", {}).items():
                self.assertIn(client, data["agents"])
                self.assertTrue(list((root / directory).glob("*.md")))
            if data.get("localSecretsTemplate"):
                self.assertTrue((root / data["localSecretsTemplate"]).is_file())
            if data.get("manualInvocationOnly"):
                self.assertIn("allow_implicit_invocation: false",
                              (root / "agents/openai.yaml").read_text(encoding="utf-8"))
            if root.name in {"sync-skills", "skill-auditor"}:
                self.assertIs(data.get("maintainerOnly"), True)
            for entry in [root / "SKILL.md", *root.glob("agents/*/SKILL.md")]:
                with self.subTest(entry=entry):
                    text = entry.read_text(encoding="utf-8")
                    meta = auditor["parse_frontmatter"](text)
                    self.assertEqual(meta.get("name"), root.name)
                    self.assertTrue(meta.get("description"))
                    if root.name == "web-access":
                        self.assertLessEqual(len(text), 2000)
                    _, broken = auditor["extract_doc_references"](root, entry)
                    self.assertFalse(broken, broken)

    def test_overlay_resolves_shared_sibling(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            entry = root / "agents/codex/references/nested/doc.md"
            entry.parent.mkdir(parents=True)
            entry.write_text("[shared](../base.md)", encoding="utf-8")
            (root / "references").mkdir()
            (root / "references/base.md").touch()
            for base in (root, root / "agents" / ".."):
                with self.subTest(base=base):
                    doc = base / entry.relative_to(root)
                    self.assertEqual(auditor["extract_doc_references"](base, doc), (["references/base.md"], []))

    def test_implicit_encoding(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "scripts").mkdir()
            script = root / "scripts/read.py"
            script.write_text("path.read_text()", encoding="utf-8")
            self.assertTrue(auditor["portability_warnings"](root))
            script.write_text("path.read_text(encoding='utf-8')", encoding="utf-8")
            self.assertFalse(auditor["portability_warnings"](root))
