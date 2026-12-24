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

            # Editing one agent's README.md warns when sibling agent's README.md is untouched
            codex_readme = repo / "skills" / "demo" / "agents" / "codex" / "README.md"
            agy_readme = repo / "skills" / "demo" / "agents" / "antigravity" / "README.md"
            codex_readme.parent.mkdir(parents=True, exist_ok=True)
            agy_readme.parent.mkdir(parents=True, exist_ok=True)
            codex_readme.write_text("codex", encoding="utf-8")
            agy_readme.write_text("agy", encoding="utf-8")
            w3 = SYNC.check_cross_agent_override_drift(repo, [codex_readme])
            self.assertEqual(len(w3), 1)
            self.assertIn("[cross-agent-sync]", w3[0])
            self.assertIn("agents/antigravity/README.md", w3[0])
            self.assertEqual(SYNC.check_cross_agent_override_drift(repo, [codex_readme, agy_readme]), [])

    def test_shared_skill_agent_specific_leak_detection(self) -> None:
        w = SYNC.check_portability_warnings(
            "skills/demo/SKILL.md",
            "Run via `run_command` and read ~/.gemini/config/skills/",
        )
        self.assertEqual(len(w), 2)
        self.assertTrue(all("[cross-agent-leak]" in msg for msg in w))

        # Shared SKILL.md (even sync-skills) must not link directly into a single-agent directory
        w_link = SYNC.check_portability_warnings(
            "skills/sync-skills/SKILL.md",
            "Follow [Codex guide](agents/codex/README.md#followup).",
        )
        self.assertEqual(len(w_link), 1)
        self.assertIn("[cross-agent-leak]", w_link[0])
        self.assertIn("agents/codex/", w_link[0])

        # Shared references/*.md linking only one agent triggers warning; linking both passes cleanly
        w_ref_one = SYNC.check_portability_warnings(
            "skills/sync-skills/references/ci-followup.md",
            "See [Codex](../agents/codex/README.md).",
        )
        self.assertEqual(len(w_ref_one), 1)
        self.assertIn("[cross-agent-leak]", w_ref_one[0])
        w_ref_both = SYNC.check_portability_warnings(
            "skills/sync-skills/references/ci-followup.md",
            "See [Antigravity](../agents/antigravity/README.md) and [Codex](../agents/codex/README.md).",
        )
        self.assertEqual(w_ref_both, [])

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
        self.assertFalse(SYNC.files_need_ci_watch(["README.md"]))
        self.assertTrue(SYNC.files_need_ci_watch(["skills/demo/SKILL.md"]))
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
        self.assertIn("$LASTEXITCODE", ps1)
        self.assertIn("bootstrap.ps1", ps1)
        for script in (cmd, ps1):
            self.assertIn("rev-parse --show-toplevel", script)
            self.assertIn("--refresh-installed", script)
            self.assertIn("3.10+", script)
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

    def test_empty_target_and_misplaced_tests_are_not_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            skill = repo / "skills" / "demo"
            scripts = skill / "scripts"
            scripts.mkdir(parents=True)
            self.assertFalse(SYNC.run_skill_tests(repo, skill_names=["demo"])["ok"])
            misplaced = scripts / "test_empty.py"
            misplaced.write_text("# empty", encoding="utf8")
            self.assertFalse(SYNC.run_skill_tests(repo, run_all=True)["ok"])
            tests = skill / "tests"
            tests.mkdir()
            misplaced.rename(tests / misplaced.name)
            self.assertFalse(SYNC.run_skill_tests(repo, run_all=True)["ok"])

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

        def fake_run_git(_repo: Path, args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
            if args[:1] == ["rev-parse"] and "@{u}" in args:
                return subprocess.CompletedProcess(["git"], 1, stdout="", stderr="no upstream")
            if args[:1] == ["rev-parse"]:
                return subprocess.CompletedProcess(["git"], 0, stdout="1234567890abcdef\n", stderr="")
            if args[:1] == ["for-each-ref"]:
                return subprocess.CompletedProcess(["git"], 0, stdout="* origin\n", stderr="")
            if args[:2] == ["remote", "get-url"]:
                return subprocess.CompletedProcess(["git"], 0, stdout="https://github.com/example/repo.git\n", stderr="")
            if args[:1] == ["diff-tree"]:
                return subprocess.CompletedProcess(["git"], 0, stdout="setup.py\x00", stderr="")
            return subprocess.CompletedProcess(["git"], 1, stdout="", stderr="")

        # 1. Auth error must fail fast with exit 1 (not return ok=True after 25s)
        buf = io.StringIO()
        with (
            mock.patch.object(SYNC, "run_git", side_effect=fake_run_git),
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
            mock.patch.object(SYNC, "run_git", side_effect=fake_run_git),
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

        for head, expected in [("different", 1), (None, 1), ("1234567890abcdef", 0)]:
            final = {"headSha": head, "status": "completed", "conclusion": "success",
                     "jobs": [{"name": "Verify on " + os_name, "conclusion": "success"}
                              for os_name in ("macos-latest", "windows-latest")]}
            with (self.subTest(head=head), mock.patch.object(SYNC, "run_git", side_effect=fake_run_git),
                  mock.patch.object(SYNC, "find_gh_cli", return_value="gh"),
                  mock.patch.object(SYNC.subprocess, "run", side_effect=[
                      gh_seq[0], subprocess.CompletedProcess(["gh"], 0, stdout="", stderr=""),
                      subprocess.CompletedProcess(["gh"], 0, stdout=json.dumps(final), stderr="")]),
                  redirect_stdout(io.StringIO()) as out):
                self.assertEqual(SYNC.cmd_watch_ci(repo, None, True, True), expected)
                self.assertEqual(json.loads(out.getvalue())["ok"], expected == 0)

    def _init_git_repo_with_origin(self, root: Path) -> tuple[Path, Path, str]:
        bare = root / "origin.git"
        repo = root / "work"
        subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
        subprocess.run(["git", "clone", str(bare), str(repo)], check=True, capture_output=True)
        for cfg in (
            ["config", "user.email", "ci@example.com"],
            ["config", "user.name", "CI Tester"],
        ):
            subprocess.run(["git", "-C", str(repo), *cfg], check=True, capture_output=True)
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
        return bare, repo, branch

    @unittest.skipIf(os.name == "nt", "POSIX launcher")
    def test_bootstrap_linux_and_pull_wrapper_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            bootstrap = SCRIPT_PATH.parents[3] / "bootstrap.sh"
            uname = root / "uname"
            uname.write_text("#!/bin/sh\necho Linux\n", encoding="utf-8")
            uname.chmod(0o755)
            result = subprocess.run(["/bin/sh", str(bootstrap)], capture_output=True, text=True,
                                    env={"PATH": str(root), "HOME": str(root)})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Linux", result.stderr)
            self.assertNotIn("Homebrew", result.stderr)
            launcher = SCRIPT_PATH.parents[1] / "platforms/mac/pull-skills.command"
            env = dict(os.environ, SKILLS_REPO_DIR=str(root))
            def launch():
                return subprocess.run(["bash", str(launcher)], capture_output=True, text=True, env=env)
            self.assertIn("Git worktree", launch().stderr)
            subprocess.run(["git", "init", str(root)], capture_output=True, check=True)
            entry = root / "skills/sync-skills/scripts/sync_tool.py"
            entry.parent.mkdir(parents=True)
            entry.write_text("raise SystemExit(7)", encoding="utf-8")
            (root / "setup.py").touch()
            (root / "bootstrap.sh").write_bytes(bootstrap.read_bytes())
            result = launch()
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertIn("--refresh-installed", result.stderr)
            self.assertNotIn("Done.", result.stdout)

    def test_legacy_cleanup_reports_broken_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "skills.json"
            path.write_bytes(b"{")
            cleanup = __import__("runpy").run_path(str(SCRIPT_PATH.parents[3] / "setup.py"))[
                "cleanup_legacy_antigravity_skills_json"]
            with mock.patch.dict(cleanup.__globals__, {"ANTIGRAVITY_SKILLS_JSON": path}), \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertEqual(cleanup(False, True), [])
                self.assertIn(path.name, err.getvalue())
                self.assertEqual(path.read_bytes(), b"{")

    def test_deleted_files_links_and_utf32_are_audited(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            (repo / "README.md").unlink()
            snap = SYNC.gate_snapshot(repo)
            self.assertTrue(snap)
            marker = "private-marker"
            env = {"CUSTOM_REDACT_TERMS": marker}
            doc = repo / "draft.md"
            doc.write_bytes(marker.encode("utf-32"))
            self.assertNotEqual(snap, SYNC.gate_snapshot(repo))
            self.assertFalse(SYNC.run_audit(repo, env)["ok"])
            doc.unlink()
            if os.name != "nt":
                doc.symlink_to(marker)
                self.assertFalse(SYNC.run_audit(repo, env)["ok"])
                doc.unlink()
            SYNC.run_git(repo, ["commit", "--allow-empty", "-m", marker], check=True)
            self.assertFalse(SYNC.run_audit(repo, env, scan_all=True)["ok"])

    def test_history_failure_and_conflicting_push_destination_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, branch = self._init_git_repo_with_origin(Path(tmp).resolve())
            git = SYNC.run_git
            def fail_rev_list(repo, args, **kwargs):
                if args[0] == "rev-list":
                    return subprocess.CompletedProcess(args, 1, "", "failed")
                return git(repo, args, **kwargs)
            with mock.patch.object(SYNC, "run_git", side_effect=fail_rev_list):
                self.assertFalse(SYNC.get_status_info(repo, {})["ok"])
                self.assertFalse(SYNC.run_audit(repo, {})["ok"])
            git(repo, ["config", f"branch.{branch}.pushRemote", "other"], check=True)
            git(repo, ["commit", "--allow-empty", "-m", "sample"], check=True)
            with mock.patch.object(SYNC, "run_git_network") as net:
                self.assertNotEqual(SYNC.cmd_commit_push(repo, {}, "sample", False, True), 0)
                net.assert_not_called()

    @unittest.skipIf(os.name == "nt", "POSIX hook")
    def test_hook_tree_change_stays_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            (repo / "README.md").write_text("edited", encoding="utf-8")
            hook = repo / ".git/hooks/pre-commit"
            hook.parent.mkdir(exist_ok=True)
            hook.write_text("#!/bin/sh\necho generated > extra.md\ngit add extra.md\n", encoding="utf-8")
            hook.chmod(0o700)
            with mock.patch.object(SYNC, "run_git_network") as net:
                self.assertNotEqual(SYNC.cmd_commit_push(repo, {}, "sample", True, True), 0)
                net.assert_not_called()
            self.assertEqual(SYNC.run_git(repo, ["show", "HEAD:extra.md"]).stdout.strip(), "generated")

    def test_no_upstream_deletion_and_gate_reuse(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CI": ""}):
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            SYNC.run_git(repo, ["checkout", "-b", "local-only"], check=True)
            SYNC.run_git(repo, ["rm", "README.md"], check=True)
            SYNC.run_git(repo, ["commit", "-m", "delete"], check=True)
            self.assertIn("README.md", SYNC.list_unpushed_changed_rels(repo))
            snapshot = SYNC.gate_snapshot(repo)
            self.assertTrue(snapshot)
            SYNC.record_gate(repo, snapshot)
            self.assertTrue(SYNC.consume_gate(repo, SYNC.gate_snapshot(repo)))

    def test_partial_pull_and_missing_ci_are_not_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertNotEqual(SYNC.cmd_pull(repo, True, False), 0)
                self.assertIn("Git pull succeeded", err.getvalue())
            with mock.patch.object(SYNC, "find_gh_cli", return_value=None), redirect_stdout(io.StringIO()) as buf:
                self.assertNotEqual(SYNC.cmd_watch_ci(repo, None, True, True), 0)
                self.assertFalse(json.loads(buf.getvalue())["ok"])

    def test_background_ci_requires_both_platforms(self):
        query = __import__("runpy").run_path(str(SCRIPT_PATH.with_name("ci_monitor.py")))["query"]
        sha = "a" * 40
        run = {"status":"completed", "conclusion":"success", "databaseId":42, "attempt":1, "headSha":sha}
        mac = {"name":"Verify on macos-latest", "conclusion":"success"}
        win = {"name":"Verify on windows-latest", "conclusion":"skipped"}
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout=json.dumps([run]))), \
                mock.patch.dict(query.__globals__, {"github_json": lambda *_: {"jobs":[mac, win]}}):
            self.assertEqual(query("gh", "a/b", sha)["status"], "checks_unverified")
            win["conclusion"] = "success"
            self.assertEqual(query("gh", "a/b", sha)["conclusion"], "success")

    def test_ci_notification_distinguishes_skipped_and_unknown_retry(self):
        monitor = __import__("runpy").run_path(str(SCRIPT_PATH.with_name("ci_monitor.py")))["monitor"]
        for conclusion, status, label in [("skipped", "completed", "skipped"),
                                           ("failure", "retry_unconfirmed", "unconfirmed")]:
            notify = mock.Mock(return_value=True)
            query = mock.Mock(return_value={"status": "completed", "conclusion": conclusion})
            retry = mock.Mock(return_value="request_unconfirmed")
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                    monitor.__globals__, {"query": query, "retry_runner_failure": retry, "notify": notify}):
                path = Path(tmp) / "state.json"
                monitor("gh", "a/b", "a" * 40, path)
                self.assertEqual(json.loads(path.read_text())["status"], status)
                self.assertIn(label, notify.call_args.args[1])

    def test_unreadable_codex_candidate(self):
        choose = __import__("runpy").run_path(str(SCRIPT_PATH.with_name("codex_paths.py")))["skills_dir"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(Path, "home", return_value=Path(tmp)):
            home = Path(tmp) / "profile"
            private = home / "skills"
            private.mkdir(parents=True)
            shared = Path(tmp) / ".agents" / "skills"
            shared.mkdir(parents=True)
            def entries(path):
                if path == shared:
                    raise PermissionError("denied")
                return iter([])
            with mock.patch.object(Path, "iterdir", entries), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertEqual(choose(home, lambda p: False), private)
                self.assertIn("denied", err.getvalue())

    def test_broken_preferences_preserved_with_json_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(home / ".codex"))
            def run(*args):
                return subprocess.run([sys.executable, str(SCRIPT_PATH.parents[3] / "setup.py"),
                                       "--json", "--agent", "codex", *args], env=env,
                                      text=True, encoding="utf-8", capture_output=True)
            (home / ".codex").mkdir()
            first = run("--only", "web-access", "--no-rules")
            self.assertEqual(first.returncode, 0, first.stderr)
            prefs = home / ".codex" / ".agent-skills-install.json"
            prefs.write_text("{", encoding="utf-8")
            preview = run("--refresh-installed", "--dry-run", "--no-rules")
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertIn(prefs.name, json.loads(preview.stdout)["warnings"][0])
            strict = run("--refresh-installed", "--dry-run")
            self.assertNotEqual(strict.returncode, 0)
            self.assertIn(prefs.name, json.loads(strict.stdout)["error"])
            self.assertEqual(prefs.read_bytes(), b"{")

    def test_version_only_manifest_uses_targeted_plan_local_and_ci(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            manifest = repo / "skills/web-access/skill.manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text('{"version":"1","agents":["codex"]}', encoding="utf-8")
            self.assertTrue(SYNC.test_plan(repo)[0])
            SYNC.run_git(repo, ["add", "-A"], check=True)
            SYNC.run_git(repo, ["commit", "-m", "base"], check=True)
            SYNC.run_git(repo, ["push"], check=True)
            base = SYNC.run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()
            manifest.write_text('{"agents":["codex"], "version":"2"}', encoding="utf-8")
            plan = SYNC.test_plan(repo)
            self.assertEqual(plan[:2], (False, ["web-access"]))
            SYNC.run_git(repo, ["commit", "-am", "version"], check=True)
            self.assertEqual(plan, SYNC.test_plan(repo, base))
            manifest.write_text('{"version":"3","agents":[]}', encoding="utf-8")
            self.assertTrue(SYNC.test_plan(repo)[0])

    def test_local_gate_rechecks_privacy_and_invalidates_on_change(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CI": ""}):
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            doc = repo / "README.md"
            doc.write_text("update", encoding="utf-8")
            with mock.patch.object(SYNC, "run_skill_tests", wraps=SYNC.run_skill_tests) as tests, \
                    mock.patch.object(SYNC, "run_audit", wraps=SYNC.run_audit) as audits:
                (repo / "skills").mkdir()
                self.assertEqual(SYNC.cmd_audit(repo, {}, False, True, False), 0)
                self.assertEqual(SYNC.cmd_commit_push(repo, {}, "update", False, False), 0)
                self.assertEqual(tests.call_count, 1)
                self.assertEqual(audits.call_count, 2)
                self.assertEqual(SYNC.cmd_audit(repo, {}, False, True, False), 0)
                doc.write_text("changed again", encoding="utf-8")
                self.assertEqual(SYNC.cmd_commit_push(repo, {}, "update", True, False), 0)
                self.assertEqual(tests.call_count, 3)
            snapshot = SYNC.gate_snapshot(repo)
            self.assertTrue(snapshot)
            SYNC.record_gate(repo, snapshot)
            with mock.patch.object(SYNC.time, "time", return_value=SYNC.time.time()+601):
                self.assertFalse(SYNC.consume_gate(repo, snapshot))
            SYNC.record_gate(repo, snapshot)
            (repo / "new-file").touch()
            self.assertFalse(SYNC.consume_gate(repo, SYNC.gate_snapshot(repo)))

    def test_full_audit_receipt_reused_by_background_push_with_fresh_privacy_scan(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CI": ""}):
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            (repo / "skills").mkdir()
            (repo / "setup.py").write_text("# change\n", encoding="utf-8")
            with (mock.patch.object(SYNC, "run_skill_tests", return_value={"ok": True, "results": []}) as tests,
                  mock.patch.object(SYNC, "run_audit", wraps=SYNC.run_audit) as audits,
                  mock.patch.object(SYNC, "ci_helpers", return_value={"inbox": mock.Mock()}) as helpers,
                  mock.patch.object(SYNC, "start_ci_monitor", return_value=True) as background,
                  mock.patch.object(SYNC, "cmd_watch_ci") as foreground):
                self.assertEqual(SYNC.cmd_audit(repo, {}, True, True, False), 0)
                snapshot = SYNC.gate_snapshot(repo)
                self.assertTrue(snapshot)
                self.assertEqual(SYNC.cmd_commit_push(repo, {}, "update", False, False), 0)
                tests.assert_called_once_with(repo, run_all=True, base=None)
                self.assertEqual(audits.call_count, 2)
                self.assertFalse(SYNC.consume_gate(repo, snapshot))
                helpers.return_value["inbox"].assert_called_once_with("remind")
                background.assert_called_once()
                foreground.assert_not_called()
                self.assertEqual(background.call_args.args[2], SYNC.run_git(repo, ["rev-parse", "@{u}"]).stdout.strip())

    def test_partial_or_failed_tests_do_not_issue_push_receipt(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CI": ""}):
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            (repo / "skills").mkdir()
            with mock.patch.object(SYNC, "run_skill_tests") as tests:
                tests.return_value = {"ok": True, "results": []}
                self.assertEqual(SYNC.cmd_audit(repo, {}, True, True, False, test_base="a"*40), 0)
                self.assertFalse(SYNC.consume_gate(repo, SYNC.gate_snapshot(repo)))
                self.assertEqual(SYNC.cmd_audit(repo, {}, True, True, False), 0)
                tests.return_value = {"ok": False, "results": []}
                self.assertEqual(SYNC.cmd_audit(repo, {}, True, True, False), 1)
                self.assertFalse(SYNC.consume_gate(repo, SYNC.gate_snapshot(repo)))

    def test_ci_observer_notifies_once_on_success_or_failure(self):
        spec = importlib.util.spec_from_file_location("ci_monitor", SCRIPT_PATH.with_name("ci_monitor.py"))
        monitor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(monitor)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            for result in ("failure", "success"):
                states = [{"status":"queued"}, {"status":"completed", "conclusion":result}]
                with mock.patch.object(monitor, "query", side_effect=states), \
                        mock.patch.object(monitor.time, "sleep"), \
                        mock.patch.object(monitor, "notify", return_value=True) as notify:
                    monitor.monitor("gh", "a/b", "a"*40, path)
                    notify.assert_called_once_with("a"*40, monitor.SUCCESS if result == "success" else "CI did not pass")
                    self.assertEqual(json.loads(path.read_text())["conclusion"], result)

    def test_ci_retries_only_confirmed_runner_failure_once_per_attempt(self):
        worker = __import__("runpy").run_path(str(SCRIPT_PATH.with_name("ci_monitor.py")))
        retry = worker["retry_runner_failure"]
        job = {"id": 42, "name": "Verify on macos-latest", "conclusion": "cancelled", "steps": []}
        infra = {"annotation_level": "failure",
                 "message": "The job was not acquired by Runner of type hosted even after multiple attempts"}
        run = {"attempt": 1, "databaseId": 27, "status": "completed", "conclusion": "cancelled",
               "headSha": "a"*40, "headBranch": "main"}
        fresh = {"id": 27, "run_attempt": 1, "event": "push", "status": "completed",
                 "head_sha": run["headSha"], "head_branch": "main", "conclusion": "cancelled"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch("subprocess.run") as post, \
                mock.patch("time.sleep") as sleep, mock.patch("time.monotonic", return_value=0):
            path = Path(tmp) / "state.json"
            with mock.patch.dict(retry.__globals__, {"github_json": mock.Mock(side_effect=[
                {"jobs": [job]}, [{"annotation_level": "failure", "message": "Unknown reason"}],
                {"jobs": [{**job, "steps": [{"name": "Run tests"}]}]},
                {"jobs": [job]}, [infra], fresh, {"jobs": [job]}, [infra],
            ])}):
                self.assertIsNone(retry("gh", "a/b", run, path, worker["Budget"](7200)))
                self.assertIsNone(retry("gh", "a/b", run, path, worker["Budget"](7200)))
                post.assert_not_called()
                self.assertEqual(retry("gh", "a/b", run, path, worker["Budget"](7200)), "requested")
                self.assertEqual(retry("gh", "a/b", run, path, worker["Budget"](7200)), "request_unconfirmed")
                self.assertEqual(retry("gh", "a/b", dict(run, attempt=4), path, worker["Budget"](7200)), "exhausted")
                sleep.assert_called_once_with(60)
                post.assert_called_once()
                self.assertEqual(post.call_args.args[0][-1], "repos/a/b/actions/jobs/42/rerun")

    def test_ci_monitor_waits_for_retried_attempt_without_reporting_stale_failure(self):
        worker = __import__("runpy").run_path(str(SCRIPT_PATH.with_name("ci_monitor.py")))
        monitor = worker["monitor"]
        failed = {"attempt": 1, "status": "completed", "conclusion": "failure"}
        retry = mock.Mock(return_value="requested")
        notify = mock.Mock(return_value=True)
        states = [failed, failed, {"attempt": 2, "status": "in_progress", "conclusion": ""},
                  {"attempt": 2, "status": "completed", "conclusion": "success"}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch("time.sleep"), \
                mock.patch.dict(monitor.__globals__, {"query": mock.Mock(side_effect=states),
                                                       "retry_runner_failure": retry, "notify": notify}):
            path = Path(tmp) / "state.json"
            monitor("gh", "a/b", "a" * 40, path)
            state = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(state["conclusion"], "success")
            self.assertEqual(state["attempt"], 2)
            retry.assert_called_once()
            notify.assert_called_once_with("a"*40, worker["SUCCESS"])

    def test_plan_and_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            bare, repo, branch = self._init_git_repo_with_origin(Path(tmp).resolve())
            self.assertEqual(SYNC.preflight(repo), 0)
            base = SYNC.run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()
            (repo / "README.md").write_text("docs", encoding="utf-8")
            self.assertEqual(SYNC.test_plan(repo), (False, [], []))
            self.assertNotEqual(SYNC.preflight(repo), 0)
            self.assertNotEqual(SYNC.cmd_pull(repo, False, False), 0)
            entry = repo / "skills/listing-generation/SKILL.md"
            entry.parent.mkdir(parents=True)
            entry.write_text("demo", encoding="utf-8")
            plan = SYNC.test_plan(repo)
            self.assertFalse(plan[0])
            self.assertIn("test_listing_regression", plan[2])
            SYNC.run_git(repo, ["add", "-A"], check=True)
            SYNC.run_git(repo, ["commit", "-m", "entry"], check=True)
            self.assertEqual(SYNC.test_plan(repo, base), plan)
            self.assertTrue(SYNC.test_plan(repo, "0" * 40)[0])
            (repo / "setup.py").touch()
            self.assertTrue(SYNC.test_plan(repo)[0])
            (repo / "setup.py").unlink()
            other = Path(tmp) / "other"
            subprocess.run(["git", "clone", str(bare), str(other)], check=True, capture_output=True)
            (other / "README.md").write_text("second device", encoding="utf-8")
            SYNC.run_git(other, ["-c", "user.name=CI", "-c", "user.email=ci@example.com",
                                 "commit", "-am", "other"], check=True)
            SYNC.run_git(other, ["push", "origin", branch], check=True)
            self.assertNotEqual(SYNC.preflight(repo), 0)
            self.assertNotEqual(SYNC.cmd_pull(repo, False, False), 0)
            self.assertEqual(entry.read_text(encoding="utf-8"), "demo")

    def test_new_branch_without_upstream_is_audited_and_tested(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            subprocess.run(["git", "-C", str(repo), "checkout", "-b", "feat/no-upstream"], check=True, capture_output=True)

            script_file = repo / "skills" / "demo" / "scripts" / "leak.py"
            script_file.parent.mkdir(parents=True)
            fake_token = "ghp_" + "A" * 24
            script_file.write_text(f'TOKEN = "{fake_token}"\n', encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "add leak"], check=True, capture_output=True)

            self.assertEqual(SYNC.detect_changed_skills_with_code(repo), ["demo"])
            audit = SYNC.run_audit(repo, {}, scan_all=False)
            self.assertFalse(audit["ok"], audit)
            self.assertTrue(any("[secret]" in e for e in audit["errors"]), audit["errors"])

    def test_unpushed_commit_history_catches_reverted_or_deleted_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            secret_file = repo / "notes.txt"
            fake_token = "ghp_" + "B" * 24
            secret_file.write_text(f"token={fake_token}\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "accidental leak"], check=True, capture_output=True)

            # Second unpushed commit deletes the leaked file completely
            secret_file.unlink()
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "delete leaked file"], check=True, capture_output=True)

            audit = SYNC.run_audit(repo, {}, scan_all=False)
            self.assertFalse(audit["ok"], audit)
            self.assertTrue(any("[secret]" in e and "commit " in e for e in audit["errors"]), audit["errors"])

    def test_utf16_text_scanned_while_true_binary_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            fake_token = "ghp_" + "C" * 24
            utf16_bom = repo / "ps_out.txt"
            utf16_bom.write_bytes(f"API={fake_token}\r\n".encode("utf-16"))
            utf16_nobom = repo / "nobom.txt"
            utf16_nobom.write_bytes(f"API={fake_token}\n".encode("utf-16-le"))
            binary_file = repo / "img.bin"
            binary_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + fake_token.encode("ascii"))

            self.assertFalse(SYNC.is_binary_bytes(utf16_bom.read_bytes()))
            self.assertFalse(SYNC.is_binary_bytes(utf16_nobom.read_bytes()))
            self.assertTrue(SYNC.is_binary_bytes(binary_file.read_bytes()))

            audit = SYNC.run_audit(repo, {}, scan_all=False)
            self.assertFalse(audit["ok"], audit)
            self.assertTrue(any("ps_out.txt" in e and "[secret]" in e for e in audit["errors"]), audit["errors"])
            self.assertTrue(any("nobom.txt" in e and "[secret]" in e for e in audit["errors"]), audit["errors"])
            self.assertFalse(any("img.bin" in e for e in audit["errors"]), audit["errors"])

    def test_audit_and_test_reject_invalid_repo_and_unknown_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            non_repo = Path(tmp).resolve()
            audit = SYNC.run_audit(non_repo, {}, scan_all=False)
            self.assertFalse(audit["ok"])
            self.assertTrue(any("Not a git repository" in e for e in audit["errors"]), audit["errors"])

            test_all = SYNC.run_skill_tests(non_repo, run_all=True)
            self.assertFalse(test_all["ok"])

            (non_repo / "skills").mkdir()
            test_missing = SYNC.run_skill_tests(non_repo, skill_names=["does-not-exist"])
            self.assertFalse(test_missing["ok"])
            self.assertTrue(any("not found" in r["summary"] for r in test_missing["results"]))

    def test_test_gate_triggers_for_platforms_policy_json_rules_and_keeps_stdout_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            ps1 = repo / "skills" / "demo-a" / "platforms" / "win" / "run.ps1"
            ps1.parent.mkdir(parents=True)
            ps1.write_text("Write-Host ok\n", encoding="utf-8")

            policy = repo / "skills" / "demo-b" / "references" / "decision_policy.json"
            policy.parent.mkdir(parents=True)
            policy.write_text("{}\n", encoding="utf-8")

            rule = repo / "rules" / "skills-management.md"
            rule.parent.mkdir(parents=True)
            rule.write_text("# rule\n", encoding="utf-8")

            self.assertEqual(SYNC.detect_changed_skills_with_code(repo), ["demo-a", "demo-b"])
            self.assertTrue(SYNC.detect_changed_root_tests(repo))

            # selftest.py prints assertion failure to stdout while stderr has only a warning/blank line
            selftest = repo / "skills" / "demo-a" / "scripts" / "selftest.py"
            selftest.parent.mkdir(parents=True)
            selftest.write_text(
                "import sys\n"
                "print('STDOUT_FAILURE_MARKER')\n"
                "sys.stderr.write('\\n')\n"
                "sys.exit(1)\n",
                encoding="utf-8",
            )
            res = SYNC.run_skill_tests(repo, skill_names=["demo-a"])
            self.assertFalse(res["ok"])
            self.assertIn("STDOUT_FAILURE_MARKER", res["results"][0]["details"])

    def test_porcelain_z_handles_spaces_quotes_renames_and_arrows(self) -> None:
        # 1. Unit-test porcelain -z parser on all OSes (including characters forbidden on Windows NTFS)
        porcelain_payload = (
            '?? skills/demo/scripts/a -> "b".py\x00'
            "R  skills/demo/scripts/new name.py\x00skills/demo/scripts/old name.py\x00"
            " M skills/demo/SKILL.md\x00"
        )
        with mock.patch.object(
            SYNC,
            "run_git",
            return_value=subprocess.CompletedProcess(["git"], 0, stdout=porcelain_payload, stderr=""),
        ):
            ok, entries = SYNC.parse_porcelain_z(Path("."))
        self.assertTrue(ok)
        self.assertEqual(
            entries,
            [
                ("??", 'skills/demo/scripts/a -> "b".py'),
                ("R ", "skills/demo/scripts/new name.py"),
                (" M", "skills/demo/SKILL.md"),
            ],
        )

        # 2. Real git repo test with spaces (and arrow on POSIX)
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, _ = self._init_git_repo_with_origin(Path(tmp).resolve())
            fname = "a -- b.py" if os.name == "nt" else "a -> b.py"
            weird = repo / "skills" / "demo" / "scripts" / fname
            weird.parent.mkdir(parents=True)
            fake_token = "ghp_" + "D" * 24
            weird.write_text(f'K = "{fake_token}"\n', encoding="utf-8")

            files = SYNC.list_files_for_audit(repo, scan_all=False)
            self.assertIn(weird, files)
            audit = SYNC.run_audit(repo, {}, scan_all=False)
            self.assertFalse(audit["ok"])
            self.assertTrue(any(fname in e and "[secret]" in e for e in audit["errors"]), audit["errors"])

    def test_watch_ci_multi_commit_push_includes_earlier_code_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, repo, branch = self._init_git_repo_with_origin(Path(tmp).resolve())
            # Commit 1: code change
            (repo / "setup.py").write_text("# code change\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "code"], check=True, capture_output=True)
            # Commit 2: docs-only change on top
            (repo / "README.md").write_text("# updated docs\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "docs"], check=True, capture_output=True)
            # Push both commits at once -> origin/<branch>@{1} points to pre-push commit
            subprocess.run(["git", "-C", str(repo), "push", "origin", branch], check=True, capture_output=True)

            sha = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            changed = SYNC.list_ci_watch_changed_files(repo, sha, commit_ref=None)
            self.assertIn("setup.py", changed)
            self.assertIn("README.md", changed)
            self.assertTrue(SYNC.files_need_ci_watch(changed))

    def test_bom_frontmatter_and_extended_privacy_patterns_and_posix_tilde_backslash(self) -> None:
        bom_md = "\ufeff---\nname: demo\ndescription: ok\n---\n# Body\n"
        fm = SYNC.parse_frontmatter(bom_md)
        self.assertIsNotNone(fm)
        assert fm is not None
        self.assertEqual(fm["name"], "demo")
        self.assertEqual(SYNC.strip_frontmatter(bom_md), "# Body")

        sample = "\n".join(
            [
                "/home/" + "realdev" + "/work",
                "C:\\Users\\" + "John Doe" + "\\Desktop\\file.txt",
                "asin=" + "b09k" + "x8m2qr",
            ]
        )
        errs = SYNC.scan_text_for_privacy("demo.md", sample, set(), [])
        self.assertTrue(any("hardcoded Linux user path" in e for e in errs), errs)
        self.assertTrue(any("hardcoded Windows user path" in e for e in errs), errs)
        self.assertTrue(any("Amazon ASIN" in e for e in errs), errs)

        # Backslash tilde target outside repo must not falsely fail on POSIX when cwd is inside repo
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve() / "repo"
            sdir = repo / "skills" / "demo"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text("---\nname: demo\ndescription: ok\n---\n", encoding="utf-8")
            (sdir / "skill.manifest.json").write_text(
                json.dumps(
                    {
                        "name": "demo",
                        "repository": "https://github.com/example/repo",
                        "localSecretsTarget": "~\\.config\\agent-secrets\\demo.env",
                    }
                ),
                encoding="utf-8",
            )
            prev_cwd = os.getcwd()
            try:
                os.chdir(repo)
                struct_errs = SYNC.audit_skills_structure(repo)
            finally:
                os.chdir(prev_cwd)
            self.assertEqual(struct_errs, [])


if __name__ == "__main__":
    unittest.main()
