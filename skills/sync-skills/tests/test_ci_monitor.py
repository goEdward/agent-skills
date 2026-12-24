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

    def test_post_timeout_observes_next_attempt_without_resubmission(self):
        self.query.side_effect = [self.failed(1), self.failed(1), dict(self.failed(2), conclusion="success")]
        def ambiguous(gh, slug, state, path, deadline):
            state["confirmUntil"] = self.now + 120
            return "request_unconfirmed"
        with mock.patch.object(CI, "retry_runner_failure", side_effect=ambiguous) as retry:
            result = self.observe()
        self.assertEqual((result["attempt"], result["conclusion"]), (2, "success"))
        retry.assert_called_once()

    def test_invalid_response_shapes_end_in_query_error(self):
        self.query.side_effect = [TypeError(), AttributeError(), KeyError(), IndexError()]
        self.assertEqual(self.observe()["status"], "query_error")

    def test_stale_first_attempt_never_emits_false_failure(self):
        self.query.return_value = {"attempt": 1, "status": "completed", "conclusion": "failure"}
        with mock.patch.object(CI, "retry_runner_failure", return_value="requested") as retry:
            state = self.observe()
        self.assertEqual(state["status"], "retry_unconfirmed")
        self.assertEqual(self.now, 120)
        retry.assert_called_once()

    @staticmethod
    def failed(attempt):
        return {"attempt": attempt, "databaseId": 27, "status": "completed",
                "conclusion": "failure", "headSha": SHA, "headBranch": "main"}

    @staticmethod
    def evidence(attempt, platforms=("windows",), **changes):
        jobs = [{"id": 100*attempt+i, "run_attempt": attempt, "name": f"Verify on {os}-latest",
                 "steps": [], "conclusion": "failure", "check_run_url": f"https://api.github.com/check-runs/{i+400}"}
                for i, os in enumerate(platforms)]
        annotation = [{"annotation_level": "failure",
                       "message": "The job was not acquired by Runner of type hosted even after multiple attempts"}]
        fresh = dict({"id": 27, "run_attempt": attempt, "event": "push", "status": "completed",
                      "conclusion": "failure", "head_sha": SHA, "head_branch": "main"}, **changes)
        return [{"jobs": jobs}, *[annotation for _ in jobs], fresh]

    def test_resume_confirmation_and_backoff(self):
        for phase in ("retry_requested", "retry_wait"):
            with self.subTest(phase=phase):
                self.now = 800
                self.notify.reset_mock()
                self.delays.clear()
                CI.save(self.path, dict(self.failed(3), repository=SLUG, status=phase, conclusion="",
                                        deadline=1100, retryAt=900, confirmUntil=850))
                self.query.side_effect = [self.failed(3), dict(self.failed(4), conclusion="success")]
                with (mock.patch.object(CI, "github_json", side_effect=self.evidence(3)),
                      mock.patch.object(CI.subprocess, "run") as post):
                    state = self.observe()
                self.assertEqual(state["conclusion"], "success")
                self.assertEqual(state["deadline"], 1100)
                self.assertEqual(post.call_count, int(phase == "retry_wait"))
                self.assertEqual(self.delays, [30] if phase == "retry_requested" else [100, 30])

    def test_legacy_confirmation_marker_survives_missing_run_and_restart(self):
        CI.save(self.path, dict(self.failed(1), repository=SLUG, status="retry_requested", conclusion=""))
        self.path.with_name("state-27.retry").touch()
        self.now = 70
        self.query.side_effect = [{"status": "waiting_for_run"}, self.failed(1),
                                  dict(self.failed(2), conclusion="success")]
        with mock.patch.object(CI.subprocess, "run") as post:
            self.assertEqual(self.observe()["conclusion"], "success")
            post.assert_not_called()
        self.assertEqual(self.delays, [30, 20])

    def test_restart_never_extends_confirmation_or_total_deadline(self):
        CI.save(self.path, dict(self.failed(1), repository=SLUG, status="retry_requested",
                                conclusion="", deadline=300, confirmUntil=12))
        self.query.return_value = self.failed(1)
        with mock.patch.object(CI, "github_json", side_effect=AssertionError("must only poll")):
            self.assertEqual(self.observe()["status"], "retry_unconfirmed")
        self.assertEqual(self.now, 12)
        self.notify.reset_mock()
        CI.save(self.path, dict(self.failed(2), repository=SLUG, status="queued", deadline=10))
        self.assertEqual(self.observe()["status"], "monitor_timeout")

    def test_fourth_cancellation_requires_positive_runner_diagnosis(self):
        self.query.return_value = dict(self.failed(4), conclusion="cancelled")
        with mock.patch.object(CI, "github_json", return_value={"jobs": []}) as api:
            state = self.observe()
        api.assert_called_once()
        self.assertNotIn("retry", state)

    def test_both_platforms_use_three_delays_then_record_once(self):
        # Stale responses after *every* POST must never trigger a duplicate.
        self.query.side_effect = [self.failed(i) for i in (1, 1, 2, 2, 3, 3, 4)]
        data = self.evidence(1, ("macos",)) + self.evidence(2) + self.evidence(3, ("macos", "windows"))
        data += self.evidence(4)[:-1]
        with (mock.patch.object(CI, "github_json", side_effect=data) as api,
              mock.patch.object(CI.subprocess, "run") as post, mock.patch.object(CI, "inbox") as inbox):
            CI.monitor("gh", SLUG, SHA, self.path, "main")
        state = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(state["retriesRequested"], 3)
        self.assertEqual(state["retry"], "exhausted")
        self.assertEqual(self.delays, [60, 30, 30, 300, 30, 30, 900, 30, 30])
        self.assertEqual([c.args[0][-1] for c in post.call_args_list], [
            f"repos/{SLUG}/actions/jobs/100/rerun", f"repos/{SLUG}/actions/jobs/200/rerun",
            f"repos/{SLUG}/actions/runs/27/rerun-failed-jobs"])
        self.assertTrue(all(c.args[0][1:4] == ["api", "--method", "POST"] for c in post.call_args_list))
        self.assertIn("/check-runs/400/annotations", api.call_args_list[1].args[1])
        self.assertIn("/attempts/2/jobs", api.call_args_list[3].args[1])
        inbox.assert_called_once_with("record", SLUG, "main", SHA, "ci.yml", 27, 4, "failure")
        self.notify.assert_called_once()

    def test_mixed_failure_only_retries_eligible_job(self):
        data = self.evidence(1)
        data[0]["jobs"].append({"id": 88, "name": "Verify on macos-latest", "conclusion": "failure",
                                "steps": [{"name": "Unit tests", "conclusion": "failure"}]})
        self.query.side_effect = [self.failed(1), dict(self.failed(2), conclusion="success")]
        with (mock.patch.object(CI, "github_json", side_effect=data),
              mock.patch.object(CI.subprocess, "run") as post):
            self.assertEqual(self.observe()["conclusion"], "success")
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0][-1], f"repos/{SLUG}/actions/jobs/100/rerun")

    def test_retry_wait_rechecks_manual_rerun(self):
        self.query.side_effect = [self.failed(2), dict(self.failed(3), conclusion="success")]
        def check_wait(gh, endpoint, deadline):
            waiting = json.loads(self.path.read_text(encoding="utf-8"))
            self.assertEqual(waiting["status"], "retry_wait")
            self.assertEqual(waiting["retryAt"], self.now)
            self.assertEqual(waiting["retryNumber"], 2)
            return self.evidence(2, run_attempt=3)[-1]
        data = self.evidence(2)
        def api(*args):
            return data.pop(0) if len(data) > 1 else check_wait(*args)
        with mock.patch.object(CI, "github_json", side_effect=api), mock.patch.object(CI.subprocess, "run") as post:
            self.assertEqual(self.observe()["conclusion"], "success")
            post.assert_not_called()

    def test_no_retry_when_remaining_time_too_short(self):
        self.query.return_value = self.failed(3)
        with (mock.patch.object(CI, "MAX_WAIT", 899),
              mock.patch.object(CI, "github_json", side_effect=self.evidence(3)),
              mock.patch.object(CI.subprocess, "run") as post):
            state = self.observe()
            self.assertEqual(state["retry"], "deadline_reached")
            self.assertEqual(state["conclusion"], "failure")
            self.assertEqual(self.now, 0)
            post.assert_not_called()

    def test_laptop_sleep_counts_towards_two_hour_limit(self):
        self.query.return_value = self.failed(1)
        def suspend(seconds):
            self.advance(seconds)
            CI.time.time = lambda: 7300
        CI.time.sleep = suspend
        with (mock.patch.object(CI, "github_json", side_effect=self.evidence(1)),
              mock.patch.object(CI.subprocess, "run") as post):
            state = self.observe()
            self.assertEqual(state["retry"], "deadline_reached")
            post.assert_not_called()

    def test_no_batch_rerun_if_matrix_is_incomplete(self):
        data = self.evidence(1, ("macos", "windows"))
        data[0]["total_count"] = 3
        self.query.return_value = self.failed(1)
        with (mock.patch.object(CI, "github_json", side_effect=data),
              mock.patch.object(CI.subprocess, "run") as post):
            self.assertEqual(self.observe()["conclusion"], "failure")
            self.assertFalse(self.delays)
            post.assert_not_called()

    def test_ambiguous_post_is_never_repeated(self):
        self.query.return_value = self.failed(2)
        with (mock.patch.object(CI, "github_json", side_effect=self.evidence(2)),
              mock.patch.object(CI.subprocess, "run", side_effect=TimeoutError) as post):
            self.assertEqual(self.observe()["status"], "retry_unconfirmed")
            self.notify.reset_mock()
            self.assertEqual(self.observe()["status"], "retry_unconfirmed")
            post.assert_called_once()

    def test_unrelated_or_changed_run_cannot_be_retried(self):
        for change in ({"id": 28}, {"head_sha": "b"*40}, {"event": "pull_request"}, {"head_branch": "dev"}):
            with (self.subTest(change=change), mock.patch.object(CI, "github_json", side_effect=self.evidence(1, **change)),
                  mock.patch.object(CI.subprocess, "run") as post):
                self.assertEqual(CI.retry_runner_failure("gh", SLUG, self.failed(1), self.path, CI.Budget(7200)),
                                 "diagnosis_unavailable")
                post.assert_not_called()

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
