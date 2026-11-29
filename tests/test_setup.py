from __future__ import annotations

import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_setup_module():
    spec = importlib.util.spec_from_file_location("agent_skills_setup", REPO_ROOT / "setup.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SetupAntigravityMountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.setup = load_setup_module()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.root = Path(self.tmp.name).resolve()
        self.fake_home = self.root / "home"
        self.fake_repo = self.fake_home / "agent-skills"
        self.fake_skills_dir = self.fake_repo / "skills"
        self.fake_rules_dir = self.fake_repo / "rules"
        self.fake_local_views = self.fake_repo / ".local-views"

        self.fake_agy_config = self.fake_home / ".gemini" / "config"
        self.fake_agy_skills = self.fake_agy_config / "skills"
        self.fake_agy_skills_json = self.fake_agy_config / "skills.json"
        self.fake_agy_rules = self.fake_agy_config / "rules"
        self.fake_agy_plugins = self.fake_agy_config / "plugins"

        self.fake_codex = self.fake_home / ".codex"
        self.fake_claude = self.fake_home / ".claude"

        self._create_sample_repo()

        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(Path, "home", return_value=self.fake_home))
        for attr, value in {
            "REPO_ROOT": self.fake_repo,
            "SKILLS_DIR": self.fake_skills_dir,
            "RULES_DIR": self.fake_rules_dir,
            "SKILL_MGMT_RULE_SRC": self.fake_rules_dir / "skills-management.md",
            "LOCAL_VIEWS_DIR": self.fake_local_views,
            "ANTIGRAVITY_CONFIG_DIR": self.fake_agy_config,
            "ANTIGRAVITY_SKILLS_DIR": self.fake_agy_skills,
            "ANTIGRAVITY_SKILLS_JSON": self.fake_agy_skills_json,
            "ANTIGRAVITY_RULES_DIR": self.fake_agy_rules,
            "ANTIGRAVITY_PLUGINS_DIR": self.fake_agy_plugins,
            "CODEX_DIR": self.fake_codex,
            "CODEX_SKILLS_DIR": self.fake_codex / "skills",
            "CODEX_AGENTS_MD": self.fake_codex / "AGENTS.md",
            "CLAUDE_DIR": self.fake_claude,
            "CLAUDE_SKILLS_DIR": self.fake_claude / "skills",
        }.items():
            self.stack.enter_context(mock.patch.object(self.setup, attr, value))

    def _create_sample_repo(self) -> None:
        alpha = self.fake_skills_dir / "alpha-skill"
        alpha.mkdir(parents=True)
        (alpha / "SKILL.md").write_text("---\nname: alpha-skill\ndescription: Alpha\n---\n", encoding="utf-8")

        beta = self.fake_skills_dir / "beta-override"
        (beta / "scripts").mkdir(parents=True)
        (beta / "agents" / "antigravity").mkdir(parents=True)
        (beta / "SKILL.md").write_text("---\nname: beta-override\ndescription: Base\n---\n", encoding="utf-8")
        (beta / "scripts" / "tool.py").write_text("print('base')\n", encoding="utf-8")
        (beta / "agents" / "antigravity" / "SKILL.md").write_text(
            "---\nname: beta-override\ndescription: Antigravity override\n---\n",
            encoding="utf-8",
        )

        self.fake_rules_dir.mkdir(parents=True)
        (self.fake_rules_dir / "skills-management.md").write_text("# rule\n", encoding="utf-8")

    def test_dead_to_portable_path_removed(self) -> None:
        self.assertFalse(
            hasattr(self.setup, "to_portable_path"),
            "to_portable_path should be removed so tilde paths are never written to skills.json",
        )

    def test_fresh_mount_uses_direct_links_with_absolute_targets_and_no_skills_json(self) -> None:
        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(all_skills, maintainer_mode=True, only_arg=None)

        report = self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )

        self.assertCountEqual(report["mounted"], ["alpha-skill", "beta-override"])
        self.assertFalse(self.fake_agy_skills_json.exists())

        alpha_link = self.fake_agy_skills / "alpha-skill"
        beta_link = self.fake_agy_skills / "beta-override"
        self.assertTrue(self.setup.is_reparse_or_symlink(alpha_link))
        self.assertTrue(self.setup.is_reparse_or_symlink(beta_link))
        self.assertEqual(alpha_link.resolve(), (self.fake_skills_dir / "alpha-skill").resolve())
        self.assertEqual(beta_link.resolve(), (self.fake_local_views / "antigravity" / "beta-override").resolve())
        self.assertNotIn("~", str(alpha_link.resolve()))
        self.assertNotIn("~", str(beta_link.resolve()))

        verify = self.setup.run_verify(selected, agent="antigravity", user_mode=False)
        self.assertTrue(verify["ok"], verify)
        self.assertEqual(verify["errors"], [])

    def test_rerun_cleans_legacy_tilde_and_absolute_skills_json_without_duplicates(self) -> None:
        self.fake_agy_config.mkdir(parents=True, exist_ok=True)
        custom_dir = (self.root / "external-team-skills").resolve()
        custom_dir.mkdir(parents=True)
        self.fake_agy_skills_json.write_text(
            json.dumps(
                {
                    "inherits": [{"path": str(self.root / "shared.json")}],
                    "entries": [
                        {"path": "~/agent-skills/skills"},
                        {"path": "~\\agent-skills\\.local-views\\antigravity"},
                        {"path": str(self.fake_skills_dir.resolve())},
                        {"path": "../../agent-skills/skills"},
                        {"path": str(custom_dir)},
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(all_skills, maintainer_mode=True, only_arg=None)

        first = self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )
        self.assertEqual(len(first["cleanedLegacySkillsJson"]), 4)
        self.assertTrue(self.fake_agy_skills_json.is_file())

        remaining = json.loads(self.fake_agy_skills_json.read_text(encoding="utf-8"))
        self.assertEqual(remaining["inherits"], [{"path": str(self.root / "shared.json")}])
        self.assertEqual(remaining["entries"], [{"path": str(custom_dir)}])

        # Second run should be idempotent with no duplicate links or further cleanup
        second = self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )
        self.assertEqual(second["mounted"], [])
        self.assertCountEqual(second["ok"], ["alpha-skill", "beta-override"])
        self.assertEqual(second["cleanedLegacySkillsJson"], [])

    def test_cleanup_removes_skills_json_when_only_legacy_repo_entries_existed(self) -> None:
        self.fake_agy_config.mkdir(parents=True, exist_ok=True)
        self.fake_agy_skills_json.write_text(
            json.dumps({"entries": [{"path": "~/agent-skills/skills"}]}),
            encoding="utf-8",
        )

        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(all_skills, maintainer_mode=True, only_arg=None)
        self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )
        self.assertFalse(self.fake_agy_skills_json.exists())

    def test_verify_rejects_tilde_paths_in_skills_json_no_false_positive(self) -> None:
        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(all_skills, maintainer_mode=True, only_arg=None)
        self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )

        for tilde_path in ("~/agent-skills/skills", "~\\agent-skills\\skills", "~/other-skills"):
            with self.subTest(tilde_path=tilde_path):
                self.fake_agy_skills_json.write_text(
                    json.dumps({"entries": [{"path": tilde_path}]}),
                    encoding="utf-8",
                )
                result = self.setup.run_verify(selected, agent="antigravity", user_mode=False)
                self.assertFalse(result["ok"], f"Expected ok=False for {tilde_path}")
                self.assertTrue(
                    any("does not expand '~'" in err and tilde_path in err for err in result["errors"]),
                    result["errors"],
                )

                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.setup.print_status(all_skills, as_json=True)
                status_payload = json.loads(buf.getvalue())
                self.assertTrue(status_payload["antigravity"]["legacySkillsJsonErrors"])

    def test_relative_skills_json_entry_resolves_against_antigravity_config_dir_not_cwd(self) -> None:
        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(all_skills, maintainer_mode=True, only_arg=None)
        self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )

        # Case 1: relative path relative to ~/.gemini/config/ that actually points to repo skills
        self.fake_agy_skills_json.write_text(
            json.dumps({"entries": [{"path": "../../agent-skills/skills"}]}),
            encoding="utf-8",
        )
        prev_cwd = os.getcwd()
        try:
            os.chdir(self.root)
            resolved = self.setup.resolve_antigravity_entry_path("../../agent-skills/skills")
            self.assertEqual(resolved, self.fake_skills_dir.resolve())
            result = self.setup.run_verify(selected, agent="antigravity", user_mode=False)
            self.assertTrue(result["ok"])
            self.assertTrue(any("still contains legacy repo entry" in w for w in result["warnings"]))

            # Case 2: "skills" only matches repo if resolved against CWD=fake_repo, NOT against ~/.gemini/config/
            os.chdir(self.fake_repo)
            self.fake_agy_skills_json.write_text(
                json.dumps({"entries": [{"path": "skills"}]}),
                encoding="utf-8",
            )
            resolved_from_cfg = self.setup.resolve_antigravity_entry_path("skills")
            self.assertEqual(resolved_from_cfg, (self.fake_agy_config / "skills").resolve())
            self.assertNotEqual(resolved_from_cfg, self.fake_skills_dir.resolve())
            result2 = self.setup.run_verify(selected, agent="antigravity", user_mode=False)
            self.assertTrue(result2["ok"])
            self.assertFalse(any("still contains legacy repo entry" in w for w in result2["warnings"]))
        finally:
            os.chdir(prev_cwd)

    def test_uninstall_removes_links_override_views_and_legacy_repo_entries(self) -> None:
        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(all_skills, maintainer_mode=True, only_arg=None)
        self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )

        other_dir = (self.root / "other-skills").resolve()
        self.fake_agy_skills_json.write_text(
            json.dumps(
                {
                    "entries": [
                        {"path": "~/agent-skills/skills"},
                        {"path": str(other_dir)},
                    ]
                }
            ),
            encoding="utf-8",
        )

        report = self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=True, quiet=True
        )
        self.assertCountEqual(report["pruned"], ["alpha-skill", "beta-override"])
        self.assertFalse((self.fake_agy_skills / "alpha-skill").exists())
        self.assertFalse((self.fake_local_views / "antigravity").exists())
        remaining = json.loads(self.fake_agy_skills_json.read_text(encoding="utf-8"))
        self.assertEqual(remaining["entries"], [{"path": str(other_dir)}])


if __name__ == "__main__":
    unittest.main()
