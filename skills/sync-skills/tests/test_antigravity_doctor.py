from __future__ import annotations

import importlib.util
import json
import os
import platform
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parent.parent


def load_sync_tool_module():
    spec = importlib.util.spec_from_file_location(
        "sync_skills_tool_antigravity", SKILL_ROOT / "scripts" / "sync_tool.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SyncToolAntigravityDoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sync_tool = load_sync_tool_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.root = Path(self.tmp.name).resolve()
        self.fake_home = self.root / "home"
        self.fake_repo = self.fake_home / "agent-skills"
        self.fake_agy_config = self.fake_home / ".gemini" / "config"
        self.fake_agy_skills = self.fake_agy_config / "skills"
        self.fake_agy_skills_json = self.fake_agy_config / "skills.json"
        self.fake_agy_rule = self.fake_agy_config / "rules" / "skills-management.md"
        self.fake_secrets = self.fake_home / ".config" / "agent-secrets" / "sync-skills.env"

        (self.fake_repo / "skills" / "sync-skills").mkdir(parents=True)
        (self.fake_repo / "skills" / "sync-skills" / "SKILL.md").write_text(
            "---\nname: sync-skills\ndescription: sync\n---\n",
            encoding="utf-8",
        )
        (self.fake_repo / "rules").mkdir(parents=True)
        rule_text = "---\ntrigger: model_decision\ndescription: rule\n---\n# Rule\n"
        (self.fake_repo / "rules" / "skills-management.md").write_text(rule_text, encoding="utf-8")

        self.fake_agy_skills.mkdir(parents=True)
        self.fake_agy_rule.parent.mkdir(parents=True, exist_ok=True)
        self.fake_agy_rule.write_text(rule_text, encoding="utf-8")

        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(Path, "home", return_value=self.fake_home))
        for attr, value in {
            "DEFAULT_SECRETS_FILE": self.fake_secrets,
            "ANTIGRAVITY_CONFIG_DIR": self.fake_agy_config,
            "ANTIGRAVITY_SKILLS_DIR": self.fake_agy_skills,
            "ANTIGRAVITY_SKILLS_JSON": self.fake_agy_skills_json,
            "ANTIGRAVITY_RULE_FILE": self.fake_agy_rule,
            "CODEX_DIR": self.fake_home / ".codex",
            "CODEX_SKILLS_DIR": self.fake_home / ".codex" / "skills",
            "CODEX_AGENTS_MD": self.fake_home / ".codex" / "AGENTS.md",
            "CLAUDE_DIR": self.fake_home / ".claude",
            "CLAUDE_SKILLS_DIR": self.fake_home / ".claude" / "skills",
        }.items():
            self.stack.enter_context(mock.patch.object(self.sync_tool, attr, value))

    def _link_dir(self, src: Path, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if platform.system() == "Windows":
            import shutil

            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            (dst / ".agent-skills-managed.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "managedBy": "agent-skills",
                        "repoRoot": str(self.fake_repo.resolve()),
                        "skill": src.name,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            return
        os.symlink(src, dst, target_is_directory=True)

    def _link_sync_skill(self) -> None:
        src = self.fake_repo / "skills" / "sync-skills"
        dst = self.fake_agy_skills / "sync-skills"
        self._link_dir(src, dst)

    def test_doctor_passes_with_direct_mount_and_no_skills_json(self) -> None:
        self._link_sync_skill()
        res = self.sync_tool.run_doctor(self.fake_repo, {})
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["antigravity"]["skillsMounted"])
        self.assertEqual(res["antigravity"]["legacySkillsJsonErrors"], [])

    def test_doctor_rejects_tilde_skills_json_even_when_direct_mount_exists(self) -> None:
        self._link_sync_skill()
        for tilde_path in ("~/agent-skills/skills", "~\\agent-skills\\skills", "~/custom-skills"):
            with self.subTest(tilde_path=tilde_path):
                self.fake_agy_skills_json.write_text(
                    json.dumps({"entries": [{"path": tilde_path}]}),
                    encoding="utf-8",
                )
                res = self.sync_tool.run_doctor(self.fake_repo, {})
                self.assertFalse(res["ok"], f"Expected doctor failure for {tilde_path}")
                self.assertTrue(
                    any("does not expand '~'" in issue and tilde_path in issue for issue in res["issues"]),
                    res["issues"],
                )

    def test_doctor_fails_when_direct_mount_missing_and_only_tilde_skills_json_exists(self) -> None:
        self.fake_agy_skills_json.write_text(
            json.dumps({"entries": [{"path": "~/agent-skills/skills"}]}),
            encoding="utf-8",
        )
        res = self.sync_tool.run_doctor(self.fake_repo, {})
        self.assertFalse(res["ok"])
        self.assertFalse(res["antigravity"]["skillsMounted"])
        self.assertGreaterEqual(len(res["issues"]), 2)

    def test_relative_skills_json_path_resolves_against_antigravity_config_dir_not_cwd(self) -> None:
        self._link_sync_skill()
        prev_cwd = os.getcwd()
        try:
            # Resolve against ~/.gemini/config/ -> matches <repo>/skills
            os.chdir(self.root)
            self.fake_agy_skills_json.write_text(
                json.dumps({"entries": [{"path": "../../agent-skills/skills"}]}),
                encoding="utf-8",
            )
            errors, warnings = self.sync_tool.inspect_antigravity_skills_json(self.fake_repo)
            self.assertEqual(errors, [])
            self.assertTrue(any("still contains legacy repo entry" in w for w in warnings))

            # CWD is repo root, but "skills" must resolve against ~/.gemini/config/, NOT CWD
            os.chdir(self.fake_repo)
            self.fake_agy_skills_json.write_text(
                json.dumps({"entries": [{"path": "skills"}]}),
                encoding="utf-8",
            )
            resolved = self.sync_tool.resolve_antigravity_entry_path("skills")
            self.assertEqual(resolved, (self.fake_agy_config / "skills").resolve())
            errors2, warnings2 = self.sync_tool.inspect_antigravity_skills_json(self.fake_repo)
            self.assertEqual(errors2, [])
            self.assertEqual(warnings2, [])
        finally:
            os.chdir(prev_cwd)

    def test_doctor_reports_claude_code_mount_status(self) -> None:
        self._link_sync_skill()

        res_no_claude = self.sync_tool.run_doctor(self.fake_repo, {})
        self.assertTrue(res_no_claude["ok"], res_no_claude)
        self.assertEqual(res_no_claude["claude"], {"installed": False, "syncSkillMounted": False})

        claude_dir = self.fake_home / ".claude"
        claude_dir.mkdir(parents=True)
        res_missing = self.sync_tool.run_doctor(self.fake_repo, {})
        self.assertFalse(res_missing["ok"])
        self.assertEqual(res_missing["claude"], {"installed": True, "syncSkillMounted": False})
        self.assertTrue(any("Claude Code skill mount" in i for i in res_missing["issues"]))

        self._link_dir(
            self.fake_repo / "skills" / "sync-skills",
            claude_dir / "skills" / "sync-skills",
        )
        res_ok = self.sync_tool.run_doctor(self.fake_repo, {})
        self.assertTrue(res_ok["ok"], res_ok)
        self.assertEqual(res_ok["claude"], {"installed": True, "syncSkillMounted": True})

    def test_windows_doctor_accepts_managed_copy_and_rejects_junction(self) -> None:
        import shutil

        dst = self.fake_agy_skills / "sync-skills"
        shutil.copytree(self.fake_repo / "skills" / "sync-skills", dst)
        (dst / ".agent-skills-managed.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "managedBy": "agent-skills",
                    "repoRoot": str(self.fake_repo.resolve()),
                    "skill": "sync-skills",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        with mock.patch.object(self.sync_tool.platform, "system", return_value="Windows"):
            self.assertTrue(self.sync_tool.is_skill_mounted_to_repo(dst, self.fake_repo))
            # A symlink/junction on Windows must be rejected by doctor so users migrate to real copies
            with mock.patch.object(self.sync_tool, "is_reparse_or_symlink", return_value=True):
                self.assertFalse(self.sync_tool.is_skill_mounted_to_repo(dst, self.fake_repo))

        # Managed marker also lets sync_tool resolve the real Git repo when invoked from a Windows copy
        (self.fake_repo / ".git").mkdir(exist_ok=True)
        resolved = self.sync_tool.read_managed_copy_repo_root(dst)
        self.assertEqual(resolved, self.fake_repo.resolve())

    def test_doctor_detects_broken_rule_symlink_and_quotes_fix_command(self) -> None:
        self._link_sync_skill()
        res_ok = self.sync_tool.run_doctor(self.fake_repo, {})
        self.assertIn(f'"{self.fake_repo / "setup.py"}"', res_ok["fixCommand"])
        if platform.system() != "Windows":
            self.fake_agy_rule.unlink()
            os.symlink(self.fake_repo / "rules" / "missing-target.md", self.fake_agy_rule)
            res = self.sync_tool.run_doctor(self.fake_repo, {})
            self.assertFalse(res["ok"])
            self.assertEqual(res["antigravity"]["globalRule"], "broken")


if __name__ == "__main__":
    unittest.main()
