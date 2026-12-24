from __future__ import annotations

import importlib.util
import io
import json
import os
import platform
import subprocess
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
    def test_visibility_rejects_ambiguous_and_malformed_metadata(self):
        skill = self.root / "sample"
        skill.mkdir()
        md = skill / "SKILL.md"
        for value in (b"", b"[open", b"false", b"''", b"\xff", b"ok\nname: duplicate"):
            md.write_bytes(b"---\nname: sample\ndescription: " + value + b"\n---\n")
            self.assertTrue(self.setup.validate_skill_md_visibility(md), value)
        md.write_text("---\nname: sample\ndescription: >-\n  Valid text\n---\n", encoding="utf-8")
        self.assertIsNone(self.setup.validate_skill_md_visibility(md))

    def test_copy_restores_old_directory_on_failed_promotion(self):
        src, dst = self.root / "source", self.root / "installed"
        for path, value in ((src, "new"), (dst, "old")):
            path.mkdir()
            (path / "item").write_text(value, encoding="utf-8")
        with mock.patch.object(Path, "replace", side_effect=OSError("locked")), self.assertRaises(OSError):
            self.setup.sync_real_directory_copy(src, dst, skill_root=src, skill_name="demo",
                                                agent_name="codex", src_label="source", dry_run=False)
        self.assertEqual((dst / "item").read_text(encoding="utf-8"), "old")
        if os.name != "nt":
            (src / "foreign").symlink_to(dst, target_is_directory=True)
            with self.assertRaises(ValueError):
                self.setup.compute_tree_digest(src)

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

    def test_codex_web_rule_preserves_user_rules(self):
        target = self.setup.CODEX_AGENTS_MD
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("personal rule\n", encoding="utf-8")
        def refresh():
            self.setup.sync_codex_rule(False, False, quiet=True)
            return target.read_text(encoding="utf-8")

        original = refresh()
        rule = self.fake_skills_dir / "web-access/agents/codex/rules/web-access-routing.md"
        rule.parent.mkdir(parents=True)
        rule.write_text("先加载 web-access，纯离线任务不触发。", encoding="utf-8")
        updated = refresh()
        self.assertTrue(updated.startswith("personal rule\n"))
        self.assertEqual(updated.count(rule.read_text(encoding="utf-8")), 1)
        self.assertEqual(refresh(), updated)
        rule.unlink()
        self.assertEqual(refresh(), original)

    def test_codex_discovery(self):
        paths = self.setup._paths
        private = self.fake_codex / "skills"
        shared = self.fake_home / ".agents" / "skills"
        managed = set()
        def detect():
            return paths["skills_dir"](paths["codex_home"](), managed.__contains__)

        with mock.patch.dict(os.environ, {"CODEX_HOME": ""}):
            self.assertEqual(detect(), shared)
            (private / ".system").mkdir(parents=True)
            self.assertEqual(detect(), private)
            (shared / "other").mkdir(parents=True)
            (shared / "other" / "SKILL.md").touch()
            self.assertEqual(detect(), shared)
            (private / "local").mkdir()
            managed.add(private / "local")
            self.assertEqual(detect(), private)
            managed.add(shared / "other")
            self.assertEqual(detect(), shared)
        profile = self.fake_home / "custom profile"
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(profile)}):
            self.assertEqual(paths["codex_home"](), profile)
            (profile / "skills" / "local").mkdir(parents=True)
            managed.add(profile / "skills" / "local")
            self.assertEqual(detect(), profile / "skills")

    def test_codex_override_view_materializes_and_refreshes_entrypoint(self) -> None:
        skill_root = self.fake_skills_dir / "beta-override"
        override_dir = skill_root / "agents" / "codex"
        override_dir.mkdir()
        source = override_dir / "SKILL.md"
        source.write_text("---\nname: beta-override\ndescription: Codex override\n---\n", encoding="utf-8")
        skill = next(skill for skill in self.setup.discover_skills() if skill["name"] == "beta-override")

        modes = (True,) if self.setup.use_managed_copy_mode() else (False, True)
        for managed_copy in modes:
            with self.subTest(managed_copy=managed_copy), mock.patch.object(
                self.setup, "use_managed_copy_mode", return_value=managed_copy
            ):
                view = self.setup.build_agent_override_view(skill, "codex", dry_run=False)
                entrypoint = view / "SKILL.md"
                self.assertFalse(entrypoint.is_symlink())
                self.assertEqual(entrypoint.read_bytes(), source.read_bytes())

                with source.open("a", encoding="utf-8") as stream:
                    stream.write("\nUpdated entrypoint.\n")
                self.setup.build_agent_override_view(skill, "codex", dry_run=False)
                self.assertEqual(entrypoint.read_bytes(), source.read_bytes())

    def test_override_view_includes_platforms_directory(self) -> None:
        skill_root = self.fake_skills_dir / "beta-override"
        win_dir = skill_root / "platforms" / "win"
        win_dir.mkdir(parents=True)
        script_file = win_dir / "start-cdp-proxy.ps1"
        script_file.write_text("Write-Host 'ok'\n", encoding="utf-8")

        codex_override = skill_root / "agents" / "codex"
        codex_override.mkdir(exist_ok=True)
        (codex_override / "SKILL.md").write_text(
            "---\nname: beta-override\ndescription: Codex override\n---\n",
            encoding="utf-8",
        )
        skill = next(s for s in self.setup.discover_skills() if s["name"] == "beta-override")

        modes = (True,) if self.setup.use_managed_copy_mode() else (False, True)
        for agent_name in ("antigravity", "codex"):
            for managed_copy in modes:
                with self.subTest(agent=agent_name, managed_copy=managed_copy), mock.patch.object(
                    self.setup, "use_managed_copy_mode", return_value=managed_copy
                ):
                    view = self.setup.build_agent_override_view(skill, agent_name, dry_run=False)
                    mounted_script = view / "platforms" / "win" / "start-cdp-proxy.ps1"
                    self.assertTrue(mounted_script.is_file(), f"Missing {mounted_script}")
                    self.assertEqual(mounted_script.read_text(encoding="utf-8"), "Write-Host 'ok'\n")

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
        if self.setup.use_managed_copy_mode():
            # Windows: must be real directories (no Junction/symlink) so shallow UI directory scans see them
            self.assertTrue(alpha_link.is_dir())
            self.assertTrue(beta_link.is_dir())
            self.assertFalse(self.setup.is_reparse_or_symlink(alpha_link))
            self.assertFalse(self.setup.is_reparse_or_symlink(beta_link))
            self.assertTrue(self.setup.is_managed_copy_for_repo(alpha_link))
            self.assertTrue(self.setup.is_managed_copy_for_repo(beta_link))
            self.assertIn("Antigravity override", (beta_link / "SKILL.md").read_text(encoding="utf-8"))
            self.assertTrue((beta_link / "scripts" / "tool.py").is_file())
            self.assertFalse(self.setup.is_reparse_or_symlink(beta_link / "scripts"))
        else:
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

    def test_broken_windows_junction_and_extended_prefix_detected_as_repo_link(self) -> None:
        self.assertEqual(
            self.setup.strip_win_extended_prefix(r"\\?\C:\Users\alice\agent-skills"),
            r"C:\Users\alice\agent-skills",
        )
        self.assertEqual(
            self.setup.strip_win_extended_prefix(r"\\?\UNC\server\share\agent-skills"),
            r"\\server\share\agent-skills",
        )

        broken_link = self.fake_agy_skills / "deleted-skill"
        fake_stat = mock.MagicMock()
        fake_stat.st_mode = 0o040755
        fake_stat.st_file_attributes = 0x400
        extended_target = "\\\\?\\" + str(self.fake_skills_dir / "deleted-skill")
        real_lstat = os.lstat
        real_readlink = os.readlink

        def fake_lstat(p, *args, **kwargs):
            if Path(p) == broken_link:
                return fake_stat
            return real_lstat(p, *args, **kwargs)

        def fake_readlink(p, *args, **kwargs):
            if Path(p) == broken_link:
                return extended_target
            return real_readlink(p, *args, **kwargs)

        with mock.patch.object(self.setup.platform, "system", return_value="Windows"), \
             mock.patch.object(Path, "is_symlink", return_value=False), \
             mock.patch.object(Path, "exists", return_value=False), \
             mock.patch.object(self.setup.os, "lstat", side_effect=fake_lstat), \
             mock.patch.object(self.setup.os, "readlink", side_effect=fake_readlink):
            self.assertTrue(self.setup.is_reparse_or_symlink(broken_link))
            self.assertTrue(self.setup.points_into_repo(broken_link))

    def test_safe_rmtree_does_not_traverse_symlink_target(self) -> None:
        target_dir = self.root / "real-scripts"
        target_dir.mkdir(parents=True)
        sentinel = target_dir / "keep.py"
        sentinel.write_text("# must survive\n", encoding="utf-8")

        view_dir = self.fake_local_views / "antigravity" / "beta-override"
        view_dir.mkdir(parents=True)
        (view_dir / "SKILL.md").write_text("copied\n", encoding="utf-8")
        if platform.system() == "Windows":
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(view_dir / "scripts"), str(target_dir)],
                capture_output=True,
                text=True,
            )
            if res.returncode != 0:
                os.symlink(target_dir, view_dir / "scripts", target_is_directory=True)
        else:
            os.symlink(target_dir, view_dir / "scripts")

        self.setup.safe_rmtree(view_dir)
        self.assertFalse(self.setup.path_entry_exists(view_dir))
        self.assertTrue(target_dir.is_dir())
        self.assertTrue(sentinel.is_file())
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "# must survive\n")

    def test_windows_copied_rules_pruned_and_uninstalled_preserving_user_rules(self) -> None:
        skill_rule_dir = self.fake_skills_dir / "beta-override" / "agents" / "antigravity" / "rules"
        skill_rule_dir.mkdir(parents=True, exist_ok=True)
        skill_rule_src = skill_rule_dir / "beta-routing.md"
        skill_rule_src.write_text("# beta routing\n", encoding="utf-8")
        mgmt_rule_src = self.fake_rules_dir / "skills-management.md"
        mgmt_rule_src.write_text("# Personal Skill Management Rule\n", encoding="utf-8")

        self.fake_agy_rules.mkdir(parents=True, exist_ok=True)
        (self.fake_agy_rules / "skills-management.md").write_text(
            "# Personal Skill Management Rule\n", encoding="utf-8"
        )
        (self.fake_agy_rules / "beta-routing.md").write_text("# beta routing\n", encoding="utf-8")
        user_rule = self.fake_agy_rules / "custom-user-rule.md"
        user_rule.write_text("# user private rule\n", encoding="utf-8")

        all_skills = self.setup.discover_skills()
        selected, _ = self.setup.select_skills(all_skills, maintainer_mode=False, only_arg=None)

        # Switching to consumer mode prunes copied maintainer rule but keeps skill rule and user rule
        prune_report = self.setup.sync_antigravity_rules(
            selected, include_maintainer_rules=False, dry_run=False, uninstall=False, quiet=True
        )
        self.assertIn("skills-management.md", prune_report["removed"])
        self.assertFalse((self.fake_agy_rules / "skills-management.md").exists())
        self.assertTrue((self.fake_agy_rules / "beta-routing.md").exists())
        self.assertTrue(user_rule.is_file())

        # Replace beta-routing.md with a plain copy (simulating Windows fallback) and verify uninstall removes it
        (self.fake_agy_rules / "beta-routing.md").unlink()
        (self.fake_agy_rules / "beta-routing.md").write_text("# beta routing\n", encoding="utf-8")

        uninstall_report = self.setup.sync_antigravity_rules(
            selected, include_maintainer_rules=False, dry_run=False, uninstall=True, quiet=True
        )
        self.assertIn("beta-routing.md", uninstall_report["removed"])
        self.assertFalse((self.fake_agy_rules / "beta-routing.md").exists())
        self.assertTrue(user_rule.is_file())

    def test_status_json_includes_claude_code_status(self) -> None:
        all_skills = self.setup.discover_skills()

        buf1 = io.StringIO()
        with redirect_stdout(buf1):
            self.setup.print_status(all_skills, as_json=True)
        payload1 = json.loads(buf1.getvalue())
        self.assertEqual(
            payload1["claude"],
            {"installed": False, "mountedCount": 0, "mountedSkills": [], "totalSkills": 2},
        )

        self.fake_claude.mkdir(parents=True)
        self.setup.mount_link_based_agent(
            "claude",
            self.fake_claude / "skills",
            all_skills,
            dry_run=False,
            force=False,
            uninstall=False,
            quiet=True,
        )
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            self.setup.print_status(all_skills, as_json=True)
        payload2 = json.loads(buf2.getvalue())
        self.assertEqual(
            payload2["claude"],
            {"installed": True, "mountedCount": 2, "mountedSkills": ["alpha-skill", "beta-override"], "totalSkills": 2},
        )

    def test_maintainer_only_skills_excluded_by_default(self) -> None:
        for maint_name in ("sync-skills", "skill-auditor"):
            d = self.fake_skills_dir / maint_name
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(
                f"---\nname: {maint_name}\ndescription: Maintainer skill.\n---\n",
                encoding="utf-8",
            )

        all_skills = self.setup.discover_skills()
        consumer_selected, consumer_excluded = self.setup.select_skills(
            all_skills, maintainer_mode=False, only_arg=None
        )
        self.assertNotIn("sync-skills", [s["name"] for s in consumer_selected])
        self.assertNotIn("skill-auditor", [s["name"] for s in consumer_selected])
        self.assertCountEqual(consumer_excluded, ["sync-skills", "skill-auditor"])

        maint_selected, maint_excluded = self.setup.select_skills(
            all_skills, maintainer_mode=True, only_arg=None
        )
        self.assertIn("sync-skills", [s["name"] for s in maint_selected])
        self.assertIn("skill-auditor", [s["name"] for s in maint_selected])
        self.assertEqual(maint_excluded, [])

        only_selected, _ = self.setup.select_skills(
            all_skills, maintainer_mode=False, only_arg="skill-auditor"
        )
        self.assertEqual([s["name"] for s in only_selected], ["skill-auditor"])

    def test_opt_in_skill_requires_explicit_selection(self):
        optional = {"name": "blender", "manifest": {"optInOnly": True}}
        normal = {"name": "example", "manifest": {}}
        for mode in (False, True):
            skills = [normal, optional]
            selected, excluded = self.setup.select_skills(
                skills, maintainer_mode=mode, only_arg=None)
            self.assertEqual(selected, [normal])
            self.assertEqual(excluded, ["blender"])
            selected, _ = self.setup.select_skills(
                skills, maintainer_mode=mode, only_arg="blender")
            self.assertEqual(selected, [optional])

    def test_modified_copy_is_protected_on_all_paths(self):
        skills = self.setup.discover_skills()
        target = self.fake_agy_skills / "alpha-skill"
        def run(selected, dry=False, uninstall=False):
            return self.setup.mount_link_based_agent("antigravity", self.fake_agy_skills,
                selected, dry, False, uninstall, quiet=True)
        with mock.patch.object(self.setup, "use_managed_copy_mode", return_value=True):
            run(skills)
            (target / "SKILL.md").write_text("local edit", encoding="utf8")
            for dry in (True, False):
                for selected, uninstall in ((skills, False), ([], False), ([], True)):
                    self.assertIn(str(target), run(selected, dry, uninstall)["skippedConflicts"])
                    self.assertEqual((target / "SKILL.md").read_text(encoding="utf8"), "local edit")
            (target / self.setup.MANAGED_COPY_MARKER).unlink()
            for dry in (True, False):
                self.assertIn(str(target), run(skills, dry)["skippedConflicts"])

    def test_wrong_mount_and_name_fail_verification(self):
        if self.setup.use_managed_copy_mode():
            self.skipTest("POSIX symlink mode")
        skills = self.setup.discover_skills()
        self.setup.mount_link_based_agent("claude", self.fake_claude / "skills", skills, False, False, False, True)
        dest = self.fake_claude / "skills" / "alpha-skill"
        dest.unlink()
        dest.symlink_to(self.fake_skills_dir / "beta-override")
        self.assertFalse(self.setup.run_verify(skills, agent="claude", user_mode=False)["ok"])
        dest.unlink()
        dest.symlink_to(self.fake_skills_dir / "alpha-skill")
        (dest / "SKILL.md").write_text("---\nname: wrong\ndescription: demo\n---\n", encoding="utf8")
        self.assertFalse(self.setup.run_verify(skills, agent="claude", user_mode=False)["ok"])

    def test_windows_managed_copy_mode_sync_migrate_adopt_and_verify(self) -> None:
        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(all_skills, maintainer_mode=True, only_arg=None)

        with mock.patch.object(self.setup, "use_managed_copy_mode", return_value=True):
            # 1. Fresh mount creates real directory copies with .agent-skills-managed.json and zero symlinks
            r1 = self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
            )
            self.assertCountEqual(r1["mounted"], ["alpha-skill", "beta-override"])
            alpha_dst = self.fake_agy_skills / "alpha-skill"
            beta_dst = self.fake_agy_skills / "beta-override"
            self.assertFalse(self.setup.is_reparse_or_symlink(alpha_dst))
            self.assertFalse(self.setup.is_reparse_or_symlink(beta_dst))
            self.assertTrue((alpha_dst / self.setup.MANAGED_COPY_MARKER).is_file())
            self.assertIn("Antigravity override", (beta_dst / "SKILL.md").read_text(encoding="utf-8"))

            v1 = self.setup.run_verify(selected, agent="antigravity", user_mode=False)
            self.assertTrue(v1["ok"], v1)
            self.assertEqual(v1["warnings"], [])

            # 2. Idempotent rerun -> OK
            r2 = self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
            )
            self.assertEqual(r2["mounted"], [])
            self.assertEqual(r2["updated"], [])
            self.assertCountEqual(r2["ok"], ["alpha-skill", "beta-override"])

            # 3. Edit source file in repo -> verify detects outdated_copy, rerun auto-syncs
            (self.fake_skills_dir / "alpha-skill" / "SKILL.md").write_text(
                "---\nname: alpha-skill\ndescription: Alpha v2\n---\n", encoding="utf-8"
            )
            v_stale = self.setup.run_verify(selected, agent="antigravity", user_mode=False)
            self.assertTrue(any("out of sync" in w for w in v_stale["warnings"]), v_stale)
            r3 = self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
            )
            self.assertIn("alpha-skill", r3["updated"])
            self.assertIn("Alpha v2", (alpha_dst / "SKILL.md").read_text(encoding="utf-8"))

            # 4. Legacy repo symlink/junction is flagged by verify and auto-migrated without --force
            self.setup.safe_rmtree(alpha_dst)
            if platform.system() == "Windows":
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(alpha_dst), str(self.fake_skills_dir / "alpha-skill")],
                    capture_output=True,
                    text=True,
                )
            else:
                os.symlink(self.fake_skills_dir / "alpha-skill", alpha_dst)
            v_junc = self.setup.run_verify(selected, agent="antigravity", user_mode=False)
            self.assertFalse(v_junc["ok"], v_junc)
            self.assertTrue(any("Windows junction/symlink" in e for e in v_junc["errors"]), v_junc)

            r4 = self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
            )
            self.assertIn("alpha-skill", r4["updated"])
            self.assertFalse(self.setup.is_reparse_or_symlink(alpha_dst))
            self.assertTrue(self.setup.is_managed_copy_for_repo(alpha_dst))

            # 5. Unmarked identical real copy (e.g. manual Windows workaround) is adopted losslessly without --force
            (alpha_dst / self.setup.MANAGED_COPY_MARKER).unlink()
            r5 = self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
            )
            self.assertIn("alpha-skill", r5["updated"])
            self.assertTrue(self.setup.is_managed_copy_for_repo(alpha_dst))

            # 6. Unmarked folder containing a private file is NEVER adopted/overwritten without --force
            (alpha_dst / self.setup.MANAGED_COPY_MARKER).unlink()
            (alpha_dst / "products.json").write_text('{"private": true}\n', encoding="utf-8")
            r6 = self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
            )
            self.assertEqual(len(r6["skippedConflicts"]), 1)
            self.assertTrue((alpha_dst / "products.json").is_file())

            # Clean private sentinel & restore managed copy, then verify uninstall preserves unrelated folder
            (alpha_dst / "products.json").unlink()
            self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
            )
            user_custom = self.fake_agy_skills / "my-custom-skill"
            user_custom.mkdir()
            (user_custom / "SKILL.md").write_text("# custom\n", encoding="utf-8")

            r_un = self.setup.mount_antigravity_skills(
                selected, excluded, dry_run=False, force=False, uninstall=True, quiet=True
            )
            self.assertCountEqual(r_un["pruned"], ["alpha-skill", "beta-override"])
            self.assertFalse(alpha_dst.exists())
            self.assertFalse(beta_dst.exists())
            self.assertTrue((user_custom / "SKILL.md").is_file())

    def test_verify_detects_template_placeholder_vs_configured_and_skill_md_bom(self) -> None:
        # Create web-access and amazon-ads-optimizer in fake repo with localSecretsTarget
        web_dir = self.fake_skills_dir / "web-access"
        (web_dir / "templates").mkdir(parents=True)
        (web_dir / "SKILL.md").write_text("---\nname: web-access\ndescription: Web access\n---\n", encoding="utf-8")
        (web_dir / "templates" / "config.env.template").write_text(
            "WEB_ACCESS_BROWSER=\nWEB_ACCESS_BROWSER_PROFILE=\n", encoding="utf-8"
        )
        web_cfg_target = self.fake_home / ".web-access" / "config.env"
        (web_dir / "skill.manifest.json").write_text(
            json.dumps(
                {
                    "name": "web-access",
                    "localSecretsTemplate": "templates/config.env.template",
                    "localSecretsTarget": str(web_cfg_target),
                }
            ),
            encoding="utf-8",
        )

        ads_dir = self.fake_skills_dir / "amazon-ads-optimizer"
        (ads_dir / "templates").mkdir(parents=True)
        (ads_dir / "SKILL.md").write_text(
            "---\nname: amazon-ads-optimizer\ndescription: Ads optimizer\n---\n", encoding="utf-8"
        )
        (ads_dir / "templates" / "products.example.json").write_text(
            json.dumps({"products": [{"key": "example-us-widget", "asin": "B0EXAMPLE1"}]}),
            encoding="utf-8",
        )
        ads_db_target = self.fake_home / ".config" / "agent-secrets" / "amazon-ads-optimizer" / "products.json"
        (ads_dir / "skill.manifest.json").write_text(
            json.dumps(
                {
                    "name": "amazon-ads-optimizer",
                    "localSecretsTemplate": "templates/products.example.json",
                    "localSecretsTarget": str(ads_db_target),
                }
            ),
            encoding="utf-8",
        )

        all_skills = self.setup.discover_skills()
        selected, excluded = self.setup.select_skills(
            all_skills, maintainer_mode=False, only_arg="web-access,amazon-ads-optimizer"
        )
        self.setup.mount_antigravity_skills(
            selected, excluded, dry_run=False, force=False, uninstall=False, quiet=True
        )
        self.setup.init_missing_secrets(selected, dry_run=False, quiet=True)

        # Freshly initialized templates must report template_default / template_placeholder
        v_tpl = self.setup.run_verify(selected, agent="antigravity", user_mode=True)
        self.assertTrue(v_tpl["ok"], v_tpl)
        by_name = {s["skill"]: s for s in v_tpl["skills"]}
        self.assertEqual(by_name["web-access"]["secrets"]["status"], "template_default")
        self.assertEqual(by_name["amazon-ads-optimizer"]["secrets"]["status"], "template_placeholder")
        action_kinds = {(a["skill"], a["kind"]) for a in v_tpl["onboardingActions"]}
        self.assertIn(("web-access", "template_default"), action_kinds)
        self.assertIn(("amazon-ads-optimizer", "template_placeholder"), action_kinds)

        # Configure both files -> both flip to configured and disappear from config onboardingActions
        web_cfg_target.write_text("WEB_ACCESS_BROWSER=chrome\nWEB_ACCESS_BROWSER_PROFILE=Profile 2\n", encoding="utf-8")
        ads_db_target.write_text(
            json.dumps({"products": [{"key": "real-item", "asin": "B0TEST0001"}]}), encoding="utf-8"
        )
        v_cfg = self.setup.run_verify(selected, agent="antigravity", user_mode=True)
        by_name_cfg = {s["skill"]: s for s in v_cfg["skills"]}
        self.assertEqual(by_name_cfg["web-access"]["secrets"]["status"], "configured")
        self.assertEqual(by_name_cfg["amazon-ads-optimizer"]["secrets"]["status"], "configured")
        cfg_actions = [a for a in v_cfg["onboardingActions"] if a["kind"] in {"template_default", "template_placeholder"}]
        self.assertEqual(cfg_actions, [])

        # UTF-8 BOM in SKILL.md must be flagged as an error by --verify
        mounted_web_md = self.fake_agy_skills / "web-access" / "SKILL.md"
        mounted_web_md.write_bytes(b"\xef\xbb\xbf---\nname: web-access\ndescription: BOM broken\n---\n")
        v_bom = self.setup.run_verify(selected, agent="antigravity", user_mode=True)
        self.assertFalse(v_bom["ok"])
        self.assertTrue(any("UTF-8 BOM" in e for e in v_bom["errors"]), v_bom["errors"])


if __name__ == "__main__":
    unittest.main()
