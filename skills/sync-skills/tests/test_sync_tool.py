import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "sync_tool.py"
SPEC = importlib.util.spec_from_file_location("sync_tool", SCRIPT_PATH)
assert SPEC and SPEC.loader
SYNC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SYNC)


class SyncToolPortabilityAndPrivacyTests(unittest.TestCase):
    def test_cross_agent_override_drift_warns_when_counterpart_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shared_ref = repo / "skills" / "demo" / "references" / "cdp-api.md"
            agy_ref = repo / "skills" / "demo" / "agents" / "antigravity" / "references" / "cdp-api.md"
            shared_ref.parent.mkdir(parents=True)
            agy_ref.parent.mkdir(parents=True)
            shared_ref.write_text("base", encoding="utf-8")
            agy_ref.write_text("override", encoding="utf-8")

            # Editing only shared warns about Antigravity counterpart
            w1 = SYNC.check_cross_agent_override_drift(repo, [shared_ref])
            self.assertEqual(len(w1), 1)
            self.assertIn("[cross-agent-sync]", w1[0])
            self.assertIn("agents/antigravity/references/cdp-api.md", w1[0])

            # Editing both produces zero drift warnings
            w2 = SYNC.check_cross_agent_override_drift(repo, [shared_ref, agy_ref])
            self.assertEqual(w2, [])

    def test_shared_skill_agent_specific_leak_detection(self) -> None:
        w = SYNC.check_portability_warnings(
            "skills/demo/SKILL.md",
            "Run via `run_command` and read ~/.gemini/config/skills/",
        )
        self.assertEqual(len(w), 2)
        self.assertTrue(all("[cross-agent-leak]" in msg for msg in w))

        # Agent-specific override directory is allowed to reference agent-specific tools
        w_override = SYNC.check_portability_warnings(
            "skills/demo/agents/antigravity/SKILL.md",
            "Run via `run_command` and `browsermcp`.",
        )
        self.assertEqual(w_override, [])

    def test_cross_os_script_detection_respects_platform_guard(self) -> None:
        unguarded = SYNC.check_portability_warnings(
            "skills/demo/scripts/tool.py",
            'import subprocess\nsubprocess.run(["open", "-a", "Chrome"])\np = "/tmp/a.txt"\n',
        )
        self.assertTrue(any("[cross-os]" in msg and "/tmp/" in msg for msg in unguarded))

        guarded = SYNC.check_portability_warnings(
            "skills/demo/scripts/tool.py",
            'import platform\nif platform.system() == "Darwin":\n    cmd = "open -a Chrome"\n',
        )
        self.assertEqual(guarded, [])

    def test_synthetic_vs_real_asin_detection(self) -> None:
        self.assertTrue(SYNC.is_synthetic_asin("B0EXAMPLE1"))
        self.assertTrue(SYNC.is_synthetic_asin("B0XXXXXXXX"))
        self.assertFalse(SYNC.is_synthetic_asin("B09K" + "X8M2QR"))

    def test_ci_watch_skip_for_docs_only_and_trigger_for_code(self) -> None:
        self.assertFalse(SYNC.files_need_ci_watch(["README.md", "skills/demo/SKILL.md"]))
        self.assertTrue(SYNC.files_need_ci_watch(["README.md", "setup.py"]))
        self.assertTrue(SYNC.files_need_ci_watch([".github/workflows/ci.yml"]))
        self.assertTrue(SYNC.files_need_ci_watch(["skills/web-access/scripts/find-url.mjs"]))

    def test_remote_to_actions_url(self) -> None:
        self.assertEqual(
            SYNC.remote_to_actions_url("https://github.com/goEdward/agent-skills.git"),
            "https://github.com/goEdward/agent-skills/actions",
        )
        self.assertEqual(
            SYNC.remote_to_actions_url("git@github.com:goEdward/agent-skills.git"),
            "https://github.com/goEdward/agent-skills/actions",
        )

    def test_parse_frontmatter_ignores_nested_keys_and_handles_blank_lines(self) -> None:
        md = (
            "---\n"
            "name: demo-skill\n"
            "description: >-\n"
            "  First line.\n"
            "\n"
            "  Second line.\n"
            "metadata:\n"
            "  name: should-not-overwrite\n"
            "  description: should-not-overwrite-desc\n"
            "---\n"
            "# Body\n"
        )
        fm = SYNC.parse_frontmatter(md)
        self.assertIsNotNone(fm)
        assert fm is not None
        self.assertEqual(fm["name"], "demo-skill")
        self.assertEqual(fm["description"], "First line. Second line.")

    def test_find_python_for_tests_prefers_current_python_310_plus(self) -> None:
        if sys.version_info >= (3, 10):
            self.assertEqual(SYNC.find_python_for_tests(), sys.executable)

    def test_manifest_rejects_relative_local_secrets_target_regardless_of_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = root / "repo"
            outside = root / "outside"
            outside.mkdir()
            sdir = repo / "skills" / "demo"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text("---\nname: demo\ndescription: ok\n---\n", encoding="utf-8")
            (sdir / "skill.manifest.json").write_text(
                json.dumps(
                    {
                        "name": "demo",
                        "repository": "https://github.com/example/repo",
                        "localSecretsTarget": "skills/demo/secrets.env",
                    }
                ),
                encoding="utf-8",
            )
            prev_cwd = os.getcwd()
            try:
                os.chdir(outside)
                errors = SYNC.audit_skills_structure(repo)
            finally:
                os.chdir(prev_cwd)
            self.assertTrue(
                any("localSecretsTarget" in e and "OUTSIDE the Git repo" in e for e in errors),
                errors,
            )

    def test_cli_accepts_repo_before_and_after_subcommand_and_pull_scripts_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for argv in (
                [sys.executable, str(SCRIPT_PATH), "--repo", tmp, "status", "--json"],
                [sys.executable, str(SCRIPT_PATH), "status", "--repo", tmp, "--json"],
            ):
                proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8")
                # tmp is not a git repo (exit 1), but argparse must NOT fail with exit 2
                self.assertEqual(proc.returncode, 1, proc.stderr)
                payload = json.loads(proc.stdout)
                self.assertFalse(payload["ok"])

        skill_root = SCRIPT_PATH.parents[1]
        ps1 = (skill_root / "platforms" / "win" / "pull-skills.ps1").read_text(encoding="utf-8")
        cmd = (skill_root / "platforms" / "mac" / "pull-skills.command").read_text(encoding="utf-8")
        self.assertIn('--repo "$RepoDir" pull --refresh-setup', ps1)
        self.assertIn('--repo "$REPO_DIR" pull --refresh-setup', cmd)
        self.assertIn("pwd -P", cmd)

    def test_unpushed_commits_included_in_incremental_audit_and_code_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            bare = root / "origin.git"
            repo = root / "work"
            subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(bare), str(repo)], check=True, capture_output=True)
            for cfg in (
                ["config", "user.email", "ci@example.com"],
                ["config", "user.name", "CI Tester"],
            ):
                subprocess.run(["git", "-C", str(repo), *cfg], check=True, capture_output=True)

            # Base commit pushed to origin
            (repo / "README.md").write_text("# demo\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)
            branch = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            subprocess.run(
                ["git", "-C", str(repo), "push", "-u", "origin", branch],
                check=True,
                capture_output=True,
            )

            # Local commit NOT pushed yet -> working tree is clean, ahead=1
            script_file = repo / "skills" / "demo" / "scripts" / "tool.py"
            script_file.parent.mkdir(parents=True)
            script_file.write_text("print('ok')\n", encoding="utf-8")
            (repo / "setup.py").write_text("# setup\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "local"], check=True, capture_output=True)

            audited = {p.relative_to(repo).as_posix() for p in SYNC.list_files_for_audit(repo, scan_all=False)}
            self.assertIn("skills/demo/scripts/tool.py", audited)
            self.assertIn("setup.py", audited)
            self.assertEqual(SYNC.detect_changed_skills_with_code(repo), ["demo"])
            self.assertTrue(SYNC.detect_changed_root_tests(repo))

    def test_root_unittest_sets_pythonutf8_and_collects_failure_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            (repo / "skills").mkdir()
            (repo / "tests").mkdir()
            (repo / "tests" / "test_sample_fail.py").write_text(
                "import os, unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_utf8_and_fail(self):\n"
                "        assert os.environ.get('PYTHONUTF8') == '1'\n"
                "        self.fail('boom-marker')\n",
                encoding="utf-8",
            )
            res = SYNC.run_skill_tests(repo, run_all=True)
            self.assertFalse(res["ok"])
            self.assertEqual(len(res["results"]), 1)
            item = res["results"][0]
            self.assertEqual(item["skill"], "repo-root")
            self.assertIn("boom-marker", item.get("details", ""))

    def test_doctor_reports_setup_verify_crash_and_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            (repo / "setup.py").write_text("# stub\n", encoding="utf-8")

            with (
                mock.patch.object(SYNC, "is_skill_mounted_to_repo", return_value=True),
                mock.patch.object(SYNC, "inspect_antigravity_skills_json", return_value=([], [])),
                mock.patch.object(SYNC, "ANTIGRAVITY_RULE_FILE", repo / "missing_rule"),
                mock.patch.object(SYNC, "CODEX_DIR", repo / "no_codex"),
                mock.patch.object(SYNC, "CLAUDE_DIR", repo / "no_claude"),
                mock.patch.object(SYNC, "DEFAULT_SECRETS_FILE", repo / "no_secrets"),
                mock.patch.object(
                    SYNC.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess(["python"], 1, stdout="", stderr="Traceback: boom\n"),
                ),
            ):
                res = SYNC.run_doctor(repo, {})
            self.assertFalse(res["ok"])
            self.assertTrue(any("setup.py --verify failed" in i for i in res["issues"]), res["issues"])

            with (
                mock.patch.object(SYNC, "is_skill_mounted_to_repo", return_value=True),
                mock.patch.object(SYNC, "inspect_antigravity_skills_json", return_value=([], [])),
                mock.patch.object(SYNC, "ANTIGRAVITY_RULE_FILE", repo / "missing_rule"),
                mock.patch.object(SYNC, "CODEX_DIR", repo / "no_codex"),
                mock.patch.object(SYNC, "CLAUDE_DIR", repo / "no_claude"),
                mock.patch.object(SYNC, "DEFAULT_SECRETS_FILE", repo / "no_secrets"),
                mock.patch.object(
                    SYNC.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess(["python"], 0, stdout="{broken json", stderr=""),
                ),
            ):
                res2 = SYNC.run_doctor(repo, {})
            self.assertFalse(res2["ok"])
            self.assertTrue(any("invalid JSON" in i for i in res2["issues"]), res2["issues"])

    def test_watch_ci_fails_fast_on_gh_auth_error_and_handles_in_progress(self) -> None:
        repo = Path(".")
        git_outputs = [
            subprocess.CompletedProcess(["git"], 0, stdout="1234567890abcdef\n", stderr=""),
            subprocess.CompletedProcess(["git"], 0, stdout="https://github.com/example/repo.git\n", stderr=""),
            subprocess.CompletedProcess(["git"], 0, stdout="setup.py\n", stderr=""),
        ]

        # 1. Auth error must fail fast with exit 1 (not return ok=True after 25s)
        buf = io.StringIO()
        with (
            mock.patch.object(SYNC, "run_git", side_effect=git_outputs),
            mock.patch.object(SYNC, "find_gh_cli", return_value="gh"),
            mock.patch.object(SYNC.time, "sleep"),
            mock.patch.object(
                SYNC.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(
                    ["gh"], 4, stdout="", stderr="To get started with GitHub CLI, please run:  gh auth login\n"
                ),
            ),
            redirect_stdout(buf),
        ):
            rc = SYNC.cmd_watch_ci(repo, commit_ref=None, force=False, as_json=True)
        self.assertEqual(rc, 1)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["status"], "gh_error")
        self.assertFalse(payload["ok"])

        # 2. Still in_progress after watch drops must report interrupted, not CI FAILED (None)
        buf2 = io.StringIO()
        gh_seq = [
            subprocess.CompletedProcess(
                ["gh"],
                0,
                stdout=json.dumps([{"databaseId": 99, "url": "https://github.com/example/repo/actions/runs/99"}]),
                stderr="",
            ),
            subprocess.CompletedProcess(["gh"], 1, stdout="", stderr="connection reset"),
            subprocess.CompletedProcess(
                ["gh"], 0, stdout=json.dumps({"status": "in_progress", "conclusion": None, "jobs": []}), stderr=""
            ),
            subprocess.CompletedProcess(["gh"], 1, stdout="", stderr="connection reset"),
            subprocess.CompletedProcess(
                ["gh"], 0, stdout=json.dumps({"status": "in_progress", "conclusion": None, "jobs": []}), stderr=""
            ),
            subprocess.CompletedProcess(
                ["gh"],
                0,
                stdout=json.dumps({"status": "in_progress", "conclusion": None, "url": "https://example.com/99", "jobs": []}),
                stderr="",
            ),
        ]
        with (
            mock.patch.object(SYNC, "run_git", side_effect=git_outputs),
            mock.patch.object(SYNC, "find_gh_cli", return_value="gh"),
            mock.patch.object(SYNC.time, "sleep"),
            mock.patch.object(SYNC.subprocess, "run", side_effect=gh_seq),
            redirect_stdout(buf2),
        ):
            rc2 = SYNC.cmd_watch_ci(repo, commit_ref=None, force=False, as_json=True)
        self.assertEqual(rc2, 1)
        payload2 = json.loads(buf2.getvalue())
        self.assertEqual(payload2["status"], "in_progress")
        self.assertFalse(payload2["ok"])
        self.assertIn("interrupted", payload2.get("note", ""))


if __name__ == "__main__":
    unittest.main()
