"""Bounded local GitHub Actions observer for one pushed SHA. Retry confirmed runner allocation failures."""
import errno
import json
import math
import os
import platform
import re
import runpy
import subprocess
import sys
import tempfile
import time
from pathlib import Path


SUCCESS = "CI passed on macOS and Windows"
MAX_WAIT = 7200
INTERVALS = (30, 60, 120)
RETRY_DELAYS = (60, 300, 900)
PLATFORMS = {"Verify on macos-latest", "Verify on windows-latest"}


def notify(sha: str, label: str) -> bool:
    # Only a validated SHA and fixed local labels are used by desktop commands.
    message = f"GitHub Actions {sha[:8]}: {label}"
    system = platform.system()
    if system == "Darwin":
        cmd = ["osascript", "-e", 'display notification "' + message + '" with title "sync-skills"']
    elif system == "Windows":
        script = """
Add-Type -AssemblyName System.Windows.Forms
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Icon = if ($env:SYNC_CI_LEVEL -eq 'Info') {
    [System.Drawing.SystemIcons]::Information
} else {
    [System.Drawing.SystemIcons]::Warning
}
$icon.Visible = $true
$icon.ShowBalloonTip(8000, 'sync-skills', $env:SYNC_CI_MESSAGE, $env:SYNC_CI_LEVEL)
Start-Sleep -Seconds 9
$icon.Dispose()
"""
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
    else:
        cmd = ["notify-send", "sync-skills", message]
    try:
        env = {**os.environ, "SYNC_CI_MESSAGE": message,
               "SYNC_CI_LEVEL": "Info" if label == SUCCESS else "Warning"}
        result = subprocess.run(cmd, env=env, timeout=20)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def inbox(action: str, *args):
    """Optional local integration. Never treat a storage error as a failed push."""
    script = Path(__file__).resolve().parents[2] / "github-ci-notify" / "scripts" / "ci_inbox.py"
    try:
        if script.is_file():
            return runpy.run_path(str(script))[action](*args)
    except Exception:
        print("Local CI reminders unavailable. Push unaffected.", file=sys.stderr)
    return None


def remember(slug, branch, sha, state):
    if not branch or state.get("headSha") != sha or state.get("headBranch") != branch:
        return
    if state["status"] == "checks_unverified":
        result = "checks_unverified"
    elif state["status"] == "completed":
        result = state.get("conclusion")
        if result == "cancelled" and state.get("retry") in ("exhausted", "deadline_reached"):
            result = "checks_unverified"
        if result == "success" and not PLATFORMS.issubset(state.get("verifiedChecks", [])):
            result = "checks_unverified"
    else:
        return
    inbox("record", slug, branch, sha, state.get("workflowDatabaseId") or "ci.yml", state.get("databaseId"), state.get("attempt"), result)


class Budget:
    """Count suspended laptop time even if the monotonic clock pauses."""
    def __init__(self, seconds):
        self.end = time.monotonic() + seconds
        self.wall_end = time.time() + seconds

    def remaining(self):
        return min(self.end - time.monotonic(), self.wall_end - time.time())


def api_timeout(deadline):
    if deadline is None:
        return 25
    remaining = deadline.remaining()
    if remaining <= 0:
        raise TimeoutError("CI monitor deadline reached")
    return min(25, remaining)


def query(gh: str, slug: str, sha: str, branch=None, deadline=None) -> dict:
    response = subprocess.run(
        [gh, "run", "list", "--repo", slug, "--commit", sha, "--event", "push",
         "--workflow", "ci.yml", *(["--branch", branch] if branch else []),
         "--limit", "1", "--json", "status,conclusion,url,headSha,headBranch,databaseId,attempt,workflowDatabaseId"],
        check=True, capture_output=True, timeout=api_timeout(deadline),
    )
    runs = json.loads(response.stdout)
    if not isinstance(runs, list):
        raise ValueError("Invalid CI query result")
    if not runs:
        return {"status": "waiting_for_run"}
    run = runs[0]
    if (not isinstance(run, dict) or not isinstance(run.get("status"), str)
            or run.get("status") not in {"completed", "queued", "requested", "waiting", "pending", "in_progress"}
            or any(type(run.get(k)) is not int or run[k] <= 0 for k in ("databaseId", "attempt"))
            or (run.get("status") == "completed" and run.get("conclusion") not in
                ("success", "failure", "neutral", "skipped", "cancelled", "timed_out", "startup_failure", "action_required", "stale"))):
        raise ValueError("Invalid CI run")
    if run.get("headSha") != sha or (branch and run.get("headBranch") != branch):
        raise ValueError("Unexpected commit")
    if run.get("status") == "completed" and run.get("conclusion") == "success":
        jobs = github_json(gh, f"repos/{slug}/actions/runs/{run['databaseId']}/jobs", deadline)["jobs"]
        passed = {job["name"] for job in jobs if job.get("conclusion") == "success"}
        missing = PLATFORMS - passed
        run["verifiedChecks"] = sorted(passed)
        if missing:
            run.update(status="checks_unverified", missingChecks=sorted(missing), conclusion="")
    return run


def github_json(gh: str, endpoint: str, deadline=None) -> dict | list:
    response = subprocess.run([gh, "api", endpoint], check=True, capture_output=True, timeout=api_timeout(deadline))
    return json.loads(response.stdout)


def retry_target(gh, slug, run_id, attempt, deadline):
    """Never target a job that executed steps or lacks the hosted-runner annotation."""
    root = f"repos/{slug}/actions/runs/{run_id}"
    page = github_json(gh, f"{root}/attempts/{attempt}/jobs", deadline)
    jobs = page["jobs"]
    candidates = {}
    for job in jobs:
        name = job.get("name")
        job_id = job.get("id")
        if (name not in PLATFORMS or job.get("steps") != []
                or job.get("conclusion") not in {"failure", "cancelled"}
                or job.get("run_attempt", attempt) != attempt
                or not isinstance(job_id, int) or job_id <= 0):
            continue
        # The check run and Actions job can have different IDs.
        check = re.search(r"/check-runs/([0-9]+)$", job.get("check_run_url") or "")
        if job.get("check_run_url") and not check:
            continue
        check_id = check[1] if check else job_id
        annotations = github_json(gh, f"repos/{slug}/check-runs/{check_id}/annotations", deadline)
        if any(a.get("annotation_level") == "failure" and
               "job was not acquired by runner of type hosted" in (a.get("message") or "").lower()
               for a in annotations):
            candidates[name] = job_id
    if len(candidates) == 1:
        return f"repos/{slug}/actions/jobs/{next(iter(candidates.values()))}/rerun"
    # Only use the batch endpoint for the complete, independently verified matrix.
    if (candidates.keys() == PLATFORMS and len(jobs) == len(PLATFORMS)
            and page.get("total_count", len(jobs)) == len(jobs)):
        return f"{root}/rerun-failed-jobs"
    return None


def retry_runner_failure(gh, slug, run, path, deadline):
    run_id, attempt = run.get("databaseId"), run.get("attempt")
    if (not isinstance(run_id, int) or run_id <= 0 or not isinstance(attempt, int)
            or attempt < 1 or run.get("conclusion") not in ("failure", "cancelled")
            or run.get("status") != "completed"):
        return None
    # Keep the original first-attempt marker across upgrades.
    suffix = "" if attempt == 1 else f"-{attempt}"
    reservation = path.with_name(f"{path.stem}-{run_id}{suffix}.retry")
    if reservation.exists():
        return "request_unconfirmed"
    endpoint = retry_target(gh, slug, run_id, attempt, deadline)
    if not endpoint:
        return None
    if attempt > len(RETRY_DELAYS):
        return "exhausted"
    now = time.time()
    delay = max(0, run.get("retryAt", now + RETRY_DELAYS[attempt - 1]) - now)
    if deadline.remaining() <= delay:
        return "deadline_reached"
    save(path, dict(run, status="retry_wait", retryAt=now + delay,
                    retryNumber=attempt, conclusion=""))
    time.sleep(delay)
    if deadline.remaining() <= 0:
        return "deadline_reached"

    # Someone may have rerun it manually while we were waiting.
    fresh = github_json(gh, f"repos/{slug}/actions/runs/{run_id}", deadline)
    if (fresh.get("id") != run_id or fresh.get("event") != "push"
            or fresh.get("head_sha") != run["headSha"]
            or fresh.get("head_branch") != run.get("headBranch")):
        return "diagnosis_unavailable"
    if (fresh.get("status") != "completed" or fresh.get("run_attempt") != attempt
            or fresh.get("conclusion") != run["conclusion"]):
        return "superseded"
    if deadline.remaining() <= 0:
        return "deadline_reached"
    try:
        reservation.touch(exist_ok=False)
    except FileExistsError:
        return "request_unconfirmed"
    # Persist the confirmation window before the network call. A crash here
    # can leave an ambiguous reservation, which is only safe to observe.
    run["confirmUntil"] = time.time() + 120
    save(path, dict(run, status="retry_requested", conclusion=""))
    try:
        subprocess.run([gh, "api", "--method", "POST", endpoint],
                       check=True, capture_output=True, timeout=api_timeout(deadline))
    except (OSError, subprocess.SubprocessError):
        # The server may have accepted the POST. Do not send it again.
        return "request_unconfirmed"
    return "requested"


def save(path: Path, state: dict) -> None:
    data = json.dumps({**state, "updated": time.time()}).encode()
    fd, name = tempfile.mkstemp(dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def monitor(gh: str, slug: str, sha: str, path: Path, branch=None) -> None:
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Invalid SHA")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", slug):
        raise ValueError("Invalid GitHub repository")
    # A sibling file keeps the lock stable while save() replaces the JSON.
    # Closing the descriptor releases it even if a previous worker crashed.
    with path.with_suffix(".lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return
            raise
        observe(gh, slug, sha, path, branch)


def resume_state(path, slug, sha, branch):
    now = time.time()
    initial = dict(headSha=sha, repository=slug, headBranch=branch, status="waiting_for_run",
                   started=now, deadline=now + MAX_WAIT)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return initial
    if (not isinstance(saved, dict) or saved.get("headSha") != sha or saved.get("repository") != slug
            or (branch and saved.get("headBranch") != branch)
            or saved.get("status") not in ("waiting_for_run", "queued", "pending", "waiting",
                                          "requested", "in_progress", "retry_wait", "retry_requested")):
        return initial
    if any(not isinstance(saved[k], (int, float)) or not math.isfinite(saved[k])
           for k in ("started", "deadline", "retryAt", "confirmUntil", "updated") if k in saved):
        return initial
    if saved["status"] in ("retry_wait", "retry_requested") and any(
            not isinstance(saved.get(k), int) or saved[k] <= 0 for k in ("databaseId", "attempt")):
        return initial
    started = saved.setdefault("started", saved.get("updated", now))
    saved["deadline"] = min(saved.get("deadline", started + MAX_WAIT), started + MAX_WAIT, now + MAX_WAIT)
    if saved["status"] == "retry_requested":
        saved.setdefault("confirmUntil", saved.get("updated", now) + 120)
    return saved


def observe(gh: str, slug: str, sha: str, path: Path, branch=None) -> None:
    state = resume_state(path, slug, sha, branch)
    deadline = Budget(state["deadline"] - time.time())
    errors = 0
    confirmation = None
    if state["status"] == "retry_requested":
        confirmation = Budget(min(120, state["confirmUntil"] - time.time()))
    previous_phase = None
    interval = 0
    while deadline.remaining() > 0:
        try:
            current = query(gh, slug, sha, branch, deadline)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError):
            errors += 1
            if errors >= 4:
                state["status"] = "query_error"
                break
        else:
            errors = 0
            if confirmation and (
                    current.get("databaseId") != state.get("databaseId")
                    or current.get("attempt", 0) <= state["attempt"]):
                # GitHub can keep returning the previous attempt after accepting a POST.
                if confirmation.remaining() <= 0:
                    state["status"] = "retry_unconfirmed"
                    break
            elif not (state["status"] == "retry_wait" and current["status"] == "waiting_for_run"):
                confirmation = None
                if (current.get("databaseId"), current.get("attempt")) != (state.get("databaseId"), state.get("attempt")):
                    for key in ("retry", "retryAt", "retryNumber", "confirmUntil"):
                        state.pop(key, None)
                state.update(current)
            if state["status"] == "checks_unverified":
                break
            if state["status"] == "completed":
                if state.get("conclusion") in ("success", "skipped", "neutral"):
                    break
                try:
                    retry = retry_runner_failure(gh, slug, state, path, deadline)
                except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError):
                    retry = "diagnosis_unavailable"
                if retry:
                    state["retry"] = retry
                if retry == "requested":
                    state["retriesRequested"] = state.get("retriesRequested", 0) + 1
                if retry == "request_unconfirmed" and "confirmUntil" in state:
                    retry = "requested_pending"
                if retry == "request_unconfirmed":
                    state.update(status="retry_unconfirmed", conclusion="")
                    break
                if retry not in ("requested", "requested_pending", "superseded"):
                    break
                state.setdefault("confirmUntil", time.time() + 120)
                confirmation = Budget(state["confirmUntil"] - time.time())
                state.update(status="retry_requested", conclusion="")

        phase = (state["status"], state.get("attempt"))
        interval = min(interval + 1, len(INTERVALS) - 1) if phase == previous_phase else 0
        previous_phase = phase
        save(path, state)
        delay = 30 if state["status"] == "retry_requested" else INTERVALS[interval]
        if confirmation:
            delay = min(delay, confirmation.remaining())
        time.sleep(max(0, min(delay, deadline.remaining())))
    else:
        state["status"] = "monitor_timeout"
    labels = {"checks_unverified": "CI platform checks missing or skipped",
              "retry_unconfirmed": "CI rerun unconfirmed, check Actions before retrying",
              "monitor_timeout": "CI monitor timed out", "query_error": "CI query failed"}
    if state["status"] == "completed":
        outcomes = {"success": SUCCESS, "skipped": "CI skipped",
                    "neutral": "CI neutral", "cancelled": "CI cancelled"}
        label = outcomes.get(state.get("conclusion"), "CI did not pass")
    else:
        label = labels.get(state["status"], "CI status unavailable")
    save(path, state)
    remember(slug, branch, sha, state)
    state["notificationSubmitted"] = notify(sha, label)
    save(path, state)


if __name__ == "__main__":
    monitor(sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4]), *sys.argv[5:])
