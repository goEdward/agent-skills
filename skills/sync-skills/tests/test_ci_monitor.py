"""Offline CI checks. No network, live notifications or wall-clock delays."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci_monitor.py"
SPEC = importlib.util.spec_from_file_location("ci_monitor", SCRIPT)
CI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CI)
SHA = "a" * 40
SLUG = "example/skills"


class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "state.json"
        self.now = 0
        self.delays = []
        self.query = mock.Mock()
        self.notify = mock.Mock(return_value=True)
        patches = [
            mock.patch.object(CI, "query", self.query),
            mock.patch.object(CI, "notify", self.notify),
            mock.patch.object(CI, "time", mock.Mock(monotonic=lambda: self.now, time=lambda: self.now,
                                                    sleep=self.advance)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def advance(self, seconds):
        self.now += seconds
        self.delays.append(seconds)

    def observe(self):
        CI.monitor("gh", SLUG, SHA, self.path)
        self.notify.assert_called_once()
        result = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((result["repository"], result["headSha"]), (SLUG, SHA))
        return result

    def test_backoff_resets_for_new_phase(self):
        self.query.side_effect = ([{"status": "queued"}] * 4 + [{"status": "in_progress"}] * 2 +
                                  [{"status": "completed", "conclusion": "success"}])
        self.assertEqual(self.observe()["conclusion"], "success")
        self.assertEqual(self.delays, [30, 60, 120, 120, 30, 60])

    def test_long_queue_is_bounded(self):
        self.query.return_value = {"status": "queued"}
        self.assertEqual(self.observe()["status"], "monitor_timeout")
        self.assertEqual(self.now, 7200)
        self.assertEqual(self.query.call_count, 62)

    def test_query_failure_stops_after_four_errors(self):
        self.query.side_effect = OSError("offline")
        self.assertEqual(self.observe()["status"], "query_error")
        self.assertEqual(self.query.call_count, 4)

    def test_stale_first_attempt_never_emits_false_failure(self):
        self.query.return_value = {"attempt": 1, "status": "completed", "conclusion": "failure"}
        with mock.patch.object(CI, "retry_runner_failure", return_value="requested") as retry:
            state = self.observe()
        self.assertEqual(state["status"], "retry_unconfirmed")
        self.assertEqual(self.now, 120)
        retry.assert_called_once()

    def test_duplicate_worker_cannot_query_or_notify(self):
        def compete(*args):
            if self.query.call_count == 1:
                CI.monitor("gh", SLUG, SHA, self.path)
            return {"status": "completed", "conclusion": "success"}

        self.query.side_effect = compete
        self.observe()
        self.query.assert_called_once()

    def test_unavailable_notification_preserves_verified_result(self):
        self.notify.return_value = False
        self.query.return_value = {"status": "completed", "conclusion": "success"}
        state = self.observe()
        self.assertFalse(state["notificationSubmitted"])
        self.assertEqual(state["conclusion"], "success")


class NotificationTests(unittest.TestCase):
    def test_platform_commands_and_severity(self):
        for system, tool in (("Darwin", "osascript"), ("Windows", "powershell.exe"), ("Linux", "notify-send")):
            for label, level in ((CI.SUCCESS, "Info"), ("CI did not pass", "Warning")):
                with self.subTest(system=system, level=level), mock.patch.object(CI.platform, "system", return_value=system), \
                        mock.patch.object(CI.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                    self.assertTrue(CI.notify(SHA, label))
                    self.assertEqual(run.call_args.args[0][0], tool)
                    self.assertEqual(run.call_args.kwargs["env"]["SYNC_CI_LEVEL"], level)


class CrossProjectTests(unittest.TestCase):
    def test_detached_result_survives_checkout_and_requires_both_checks(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.object(Path, "home", return_value=Path(home)):
            run = {"databaseId": 101, "attempt": 1, "headSha": SHA, "headBranch": "main",
                   "status": "completed", "conclusion": "failure"}
            with (tempfile.TemporaryDirectory() as checkout,
                  mock.patch.object(CI, "query", return_value=run),
                  mock.patch.object(CI, "retry_runner_failure", return_value=None),
                  mock.patch.object(CI, "notify", return_value=False)):
                CI.monitor("gh", SLUG, SHA, Path(checkout) / "state.json", "main")
            self.assertEqual(CI.inbox("pending")[0]["result"], "failure")
            run.update(databaseId=102, conclusion="success", verifiedChecks=["Verify on macos-latest"])
            CI.remember(SLUG, "main", SHA, run)
            self.assertEqual(CI.inbox("pending")[0]["result"], "checks_unverified")
            run.update(databaseId=103, verifiedChecks=["Verify on macos-latest", "Verify on windows-latest"])
            CI.remember(SLUG, "dev", SHA, run)
            CI.remember(SLUG, "main", "b"*40, run)
            self.assertEqual(len(CI.inbox("pending")), 1)
            CI.remember(SLUG, "main", SHA, run)
            self.assertEqual(CI.inbox("pending"), [])

    def test_wrong_branch_rejected_before_job_query(self):
        payload = [{"headSha": SHA, "headBranch": "other", "status": "completed", "conclusion": "success"}]
        with mock.patch.object(CI.subprocess, "run", return_value=mock.Mock(stdout=json.dumps(payload))) as run:
            with self.assertRaises(ValueError):
                CI.query("gh", SLUG, SHA, "main")
            run.assert_called_once()
