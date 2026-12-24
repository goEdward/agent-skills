"""Observe only one confirmed GitHub push. Never push, edit repositories or rerun jobs."""
import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import time

HERE = Path(__file__).resolve()
INBOX = runpy.run_path(str(HERE.with_name("ci_inbox.py")))
FIELDS = "databaseId,workflowDatabaseId,attempt,headSha,headBranch,event,status,conclusion"
INTERVALS = (30, 60, 120)


def query(gh, repo, branch, sha):
    res = subprocess.run(
        [gh, "run", "list", "--repo", "github.com/" + repo, "--branch", branch,
         "--commit", sha, "--event", "push", "--json", FIELDS, "--limit", "100"],
        capture_output=True, check=True, timeout=25)
    runs = json.loads(res.stdout)
    if not isinstance(runs, list):
        raise ValueError("Invalid response")
    latest = {}
    for run in runs:
        if (not isinstance(run, dict) or run.get("headSha") != sha
                or run.get("headBranch") != branch or run.get("event") != "push"
                or run.get("status") not in ("completed", "queued", "requested", "waiting", "pending", "in_progress")
                or any(type(run.get(k)) is not int or run[k] < 1
                    for k in ("databaseId", "attempt", "workflowDatabaseId"))):
            raise ValueError("Unverified push run")
        if run["status"] == "completed" and run.get("conclusion") not in (
                "success", "failure", "timed_out", "action_required", "startup_failure",
                "skipped", "cancelled", "neutral", "stale"):
            raise ValueError("Unknown terminal conclusion")
        key = run["workflowDatabaseId"]
        if key not in latest or run["databaseId"] > latest[key]["databaseId"]:
            latest[key] = run
    return latest


def observe(gh, repo, branch, sha):
    started = time.monotonic()
    deadline = started + 7200
    previous = None
    errors = interval = 0
    seen = set()
    while time.monotonic() < deadline:
        try:
            runs = query(gh, repo, branch, sha)
        except (OSError, ValueError, subprocess.SubprocessError):
            errors += 1
            if errors >= 4:
                return "query_error"
            phase = None
        else:
            errors = 0
            seen.update(runs)
            phase = sorted((k, r["databaseId"], r["attempt"], r["status"]) for k, r in runs.items())
            for key, run in runs.items():
                if run["status"] == "completed":
                    INBOX["record"](repo, branch, sha, key, run["databaseId"],
                                    run["attempt"], run.get("conclusion"))
            if (runs and seen == runs.keys() and time.monotonic() >= started + 90
                    and phase == previous and all(r["status"] == "completed" for r in runs.values())):
                return "completed"
            if not seen and time.monotonic() >= started + 90:
                return "no_run"
        interval = min(interval + 1, 2) if phase == previous else 0
        previous = phase
        time.sleep(max(0, min(INTERVALS[interval], deadline - time.monotonic())))
    return "timeout"


def start(gh, repo, branch, sha):
    INBOX["validate"](repo, branch, sha)
    options = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == "nt" else {"start_new_session": True})
    owner = INBOX["claim"](repo, branch, sha)
    if not owner:
        print("This push is already being monitored.")
        return
    try:
        subprocess.Popen([sys.executable, str(HERE), "worker", "--owner", str(owner), repo, branch, sha, gh],
                         cwd=HERE.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **options)
    except OSError:
        INBOX["release"](repo, branch, sha, owner=owner)
        raise
    print(f"Local CI observer started for {repo} {sha[:8]}. Results pending.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    commands.add_parser("list", help="List local reminders without a network request")
    for name in ("start", "worker"):
        cmd = commands.add_parser(name)
        for arg in ("repo", "branch", "sha"):
            cmd.add_argument(arg)
        if name == "worker":
            cmd.add_argument("gh")
            cmd.add_argument("--owner", type=int)
    args = parser.parse_args()
    if args.cmd == "list":
        print(json.dumps(INBOX["pending"](), ensure_ascii=True))
        return 0
    target = args.repo, args.branch, args.sha
    INBOX["validate"](*target)
    if args.cmd == "start":
        INBOX["remind"]()
        gh = shutil.which("gh") or next((str(p) for p in
             (Path("/opt/homebrew/bin/gh"), Path("/usr/local/bin/gh")) if p.is_file()), None)
        if not gh:
            raise OSError("gh unavailable")
        start(gh, *target)
    else:
        status = "query_error"
        try:
            status = observe(args.gh, *target)
        finally:
            INBOX["release"](*target, status, owner=args.owner)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"CI observer unavailable ({type(exc).__name__}). Check Actions separately.", file=sys.stderr)
        sys.exit(2)
