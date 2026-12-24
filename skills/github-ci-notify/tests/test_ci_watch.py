"""Offline integration checks, using a temporary home and synthetic push runs."""
import io
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
import runpy
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci_watch.py"
WATCH = runpy.run_path(str(SCRIPT))
BOX = WATCH["INBOX"]
SHA = "a" * 40
A = ("example/first", "main", SHA)
B = ("example/second", "main", SHA)


def run(key, number, conclusion="failure", **kwargs):
    return dict({"headSha": SHA, "headBranch": "main", "event": "push", "workflowDatabaseId": key,
                 "attempt": 1, "databaseId": number, "status": "completed", "conclusion": conclusion}, **kwargs)


def response(*runs):
    return mock.Mock(stdout=json.dumps(runs))


class WatchTests(unittest.TestCase):
    def test_expired_owner_and_empty_query_cannot_clear_alert(self):
        with mock.patch("time.time_ns", side_effect=[1, 8000 * 10**9]):
            expired = BOX["claim"](*A)
            current = BOX["claim"](*A)
        self.assertFalse(BOX["release"](*A, "completed", expired))
        BOX["release"](*A, "query_error", current)
        BOX["release"](*A, "no_run", BOX["claim"](*A))
        self.assertEqual(BOX["pending"]()[0]["result"], "query_error")
        BOX["record"](*A, "ci.yml", 101, 1, "failure")
        BOX["record"](*A, 10, 101, 2, "success")
        self.assertEqual(BOX["pending"](), [])

    def test_completed_requires_known_conclusion(self):
        for value in (None, "unexpected"):
            with mock.patch("subprocess.run", return_value=response(run(1, 101, value))):
                with self.assertRaises(ValueError):
                    WATCH["query"]("gh", *A)

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.object(Path, "home", return_value=Path(home.name))
        patch.start()
        self.addCleanup(patch.stop)

    def test_local_list_needs_no_network_or_existing_database(self):
        with mock.patch("subprocess.run") as gh, mock.patch("subprocess.Popen") as spawn:
            self.assertEqual(BOX["pending"](), [])
            self.assertFalse(BOX["location"]().exists())
            BOX["record"](*A, 1, 101, 1, "failure")
            with mock.patch("sys.argv", ["ci_watch.py", "list"]), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(WATCH["main"](), 0)
            self.assertEqual(json.loads(out.getvalue())[0]["url"],
                             "https://github.com/example/first/actions/runs/101")
            gh.assert_not_called()
            spawn.assert_not_called()

    def test_starting_b_reports_a_without_querying_or_blocking(self):
        BOX["record"](*A, 1, 101, 1, "failure")
        with (mock.patch("sys.argv", ["ci_watch.py", "start", *B]),
              mock.patch("shutil.which", return_value="gh"), mock.patch("subprocess.run") as gh,
              mock.patch("subprocess.Popen") as spawn, redirect_stdout(io.StringIO()) as out):
            self.assertEqual(WATCH["main"](), 0)
            self.assertEqual(WATCH["main"](), 0)
            gh.assert_not_called()
            spawn.assert_called_once()
            self.assertEqual(spawn.call_args.args[0][-4:-1], list(B))
            self.assertIn("example/first", out.getvalue())
        now = [0]
        with (mock.patch("subprocess.run", return_value=response(run(1, 102, "success"))) as gh,
              mock.patch("time.monotonic", side_effect=lambda: now[0]),
              mock.patch("time.sleep", side_effect=lambda n: now.__setitem__(0, now[0]+n))):
            self.assertEqual(WATCH["observe"]("gh", *B), "completed")
            self.assertEqual(gh.call_count, 3)
            self.assertIn("github.com/example/second", gh.call_args.args[0])
            self.assertNotIn("github.com/example/first", gh.call_args.args[0])
        self.assertEqual([r["repo"] for r in BOX["pending"]()], [A[0]])

    def test_only_later_matching_success_clears_failure(self):
        record = BOX["record"]
        record(*A, 1, 10, 1, "failure")
        record(*A, 2, 11, 1, "success")
        record(A[0], "dev", SHA, 1, 12, 1, "success")
        for result in ("skipped", "cancelled", "neutral", "unknown"):
            self.assertFalse(record(*A, 1, 14, 1, result))
        self.assertFalse(record(*A, 1, 9, 3, "success"))
        self.assertEqual(len(BOX["pending"]()), 1)
        self.assertTrue(record(A[0].upper(), "main", SHA, 1, 10, 2, "success"))
        self.assertFalse(record(*A, 1, 10, 1, "failure"))
        record(*A, 1, 11, 1, "timed_out")
        record(A[0], "main", "b"*40, 1, 12, 1, "success")
        self.assertFalse(record(*A, 1, 11, 4, "failure"))
        self.assertEqual(BOX["pending"](), [])

    def test_confirmation_only_promotes_same_unverified_attempt(self):
        record = BOX["record"]
        self.assertTrue(record(*A, 1, 12, 2, "checks_unverified"))
        self.assertFalse(record(*A[:2], "b"*40, 1, 12, 2, "success"))
        self.assertTrue(record(*A, 1, 12, 2, "success"))
        self.assertFalse(record(*A, 1, 12, 2, "checks_unverified"))
        self.assertEqual(BOX["pending"](), [])

    def test_late_workflow(self):
        now = [0]
        good, late = run(1, 12, "success"), run(2, 13)
        with (mock.patch("subprocess.run", side_effect=lambda *a, **kw:
                         response(good) if now[0] < 60 else response(good, late)),
              mock.patch("time.monotonic", side_effect=lambda: now[0]),
              mock.patch("time.sleep", side_effect=lambda n: now.__setitem__(0, now[0]+n))):
            self.assertEqual(WATCH["observe"]("gh", *A), "completed")
        self.assertGreaterEqual(now[0], 90)
        self.assertEqual([r["run"] for r in BOX["pending"]()], [13])

    def test_multiple_workflows_with_mixed_results_and_real_backoff(self):
        fail = run(1, 12)
        waiting = run(2, 13, "", status="in_progress")
        done = run(2, 13, "success")
        now = [0]
        with (mock.patch("subprocess.run", side_effect=[response(fail, waiting), response(fail, waiting),
                                                      response(fail, done), response(fail, done)]),
              mock.patch("time.monotonic", side_effect=lambda: now[0]),
              mock.patch("time.sleep", side_effect=lambda n: now.__setitem__(0, now[0]+n)) as sleep):
            self.assertEqual(WATCH["observe"]("gh", *A), "completed")
            self.assertEqual(sleep.call_args_list, [mock.call(30), mock.call(60), mock.call(30)])
        self.assertEqual([r["run"] for r in BOX["pending"]()], [12])

    def test_unverified_or_foreign_runs_cannot_clear(self):
        for change in (dict(headSha="b"*40), dict(headBranch="dev"), dict(event="pull_request"),
                       dict(workflowDatabaseId=None)):
            with mock.patch("subprocess.run", return_value=response(run(2, 13, "success", **change))):
                with self.assertRaises(ValueError):
                    WATCH["query"]("gh", *A)
        for invalid in (("https://example.org", "main", SHA), ("a/b", "-x", SHA), ("a/b", "main", "abc")):
            with self.assertRaises(ValueError):
                WATCH["start"]("gh", *invalid)

    def test_parallel_writers_and_repeat_results(self):
        def write(i):
            return BOX["record"]("example/project" + str(i), "main", SHA, 2, 3, 1, "failure")
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertTrue(all(pool.map(write, range(16))))
            self.assertFalse(any(pool.map(write, range(16))))
        self.assertEqual(len(BOX["pending"]()), 16)

    def test_unavailable_history_does_not_change_push(self):
        with mock.patch("sqlite3.connect", side_effect=sqlite3.OperationalError("busy")):
            BOX["location"]().parent.mkdir(parents=True)
            BOX["location"]().touch()
            with redirect_stdout(io.StringIO()) as out:
                BOX["remind"]()
            self.assertIn("unavailable", out.getvalue())

    def test_query_problem_and_expired_worker_leave_failure_intact(self):
        BOX["record"](*A, 1, 1, 1, "failure")
        self.assertTrue(BOX["claim"](*A))
        with (mock.patch("sys.argv", ["ci_watch.py", "worker", *A, "gh"]),
              mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("gh", 25)) as gh,
              mock.patch("time.sleep")):
            WATCH["main"]()
            self.assertEqual(gh.call_count, 4)
        self.assertEqual({r["result"] for r in BOX["pending"]()}, {"failure", "query_error"})
        with mock.patch("time.time_ns", return_value=1):
            self.assertTrue(BOX["claim"](*A))
        self.assertTrue(BOX["claim"](*A))
        BOX["release"](*A, "completed")
        self.assertEqual([r["result"] for r in BOX["pending"]()], ["failure"])

    def test_no_run_is_bounded_and_no_fake_success(self):
        BOX["record"](*A, 1, 1, 1, "failure")
        now = [0]
        with (mock.patch("subprocess.run", return_value=response()) as gh,
              mock.patch("time.monotonic", side_effect=lambda: now[0]),
              mock.patch("time.sleep", side_effect=lambda n: now.__setitem__(0, now[0]+n))):
            self.assertEqual(WATCH["observe"]("gh", *A), "no_run")
            self.assertEqual(gh.call_count, 3)
        self.assertEqual(len(BOX["pending"]()), 1)
