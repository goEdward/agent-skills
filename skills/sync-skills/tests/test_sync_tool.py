import importlib.util
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
