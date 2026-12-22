"""Bounded local GitHub Actions observer for one pushed SHA. Retry a confirmed hosted runner failure once."""
import errno
import json
import os
import platform
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path


SUCCESS = "CI passed on macOS and Windows"
MAX_WAIT = 7200
INTERVALS = (30, 60, 120)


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
        required = {"Verify on macos-latest", "Verify on windows-latest"}
        if result == "success" and not required.issubset(state.get("verifiedChecks", [])):
            result = "checks_unverified"
    else:
        return
    inbox("record", slug, branch, sha, "ci.yml", state.get("databaseId"), state.get("attempt"), result)


def query(gh: str, slug: str, sha: str, branch=None) -> dict:
    response = subprocess.run(
        [gh, "run", "list", "--repo", slug, "--commit", sha, "--event", "push",
         "--workflow", "ci.yml", *(["--branch", branch] if branch else []),
         "--limit", "1", "--json", "status,conclusion,url,headSha,headBranch,databaseId,attempt"],
        check=True, capture_output=True, timeout=25,
    )
    runs = json.loads(response.stdout)
    if not runs:
        return {"status": "waiting_for_run"}
    run = runs[0]
    if run["headSha"] != sha or (branch and run.get("headBranch") != branch):
        raise ValueError("Unexpected commit")
    if run.get("status") == "completed" and run.get("conclusion") == "success":
        jobs = github_json(gh, f"repos/{slug}/actions/runs/{run['databaseId']}/jobs")["jobs"]
        passed = {job["name"] for job in jobs if job.get("conclusion") == "success"}
        missing = {"Verify on macos-latest", "Verify on windows-latest"} - passed
        run["verifiedChecks"] = sorted(passed)
        if missing:
            run.update(status="checks_unverified", missingChecks=sorted(missing), conclusion="")
    return run


def github_json(gh: str, endpoint: str) -> dict | list:
    response = subprocess.run([gh, "api", endpoint], check=True, capture_output=True, timeout=25)
    return json.loads(response.stdout)


def retry_runner_failure(gh: str, slug: str, run: dict, path: Path) -> str | None:
    """Requeue one macOS job using GitHub's own failure annotation."""
    run_id = run.get("databaseId")
    if run.get("attempt") != 1 or not isinstance(run_id, int):
        return None
    reservation = path.with_name(f"{path.stem}-{run_id}.retry")
    if reservation.exists():
        return None
    jobs = github_json(gh, f"repos/{slug}/actions/runs/{run_id}/attempts/1/jobs")["jobs"]
    for job in jobs:
        if (job.get("name") != "Verify on macos-latest" or job.get("steps")
                or job.get("conclusion") not in {"failure", "cancelled"}):
            continue
        job_id = job["id"]
        if not isinstance(job_id, int):
            continue
        annotations = github_json(gh, f"repos/{slug}/check-runs/{job_id}/annotations")
        if not any(a.get("annotation_level") == "failure" and
                   "job was not acquired by Runner of type hosted" in a.get("message", "")
                   for a in annotations):
            continue
        # Reserve before writing to GitHub, including when two monitors see the same failure.
        try:
            reservation.touch(exist_ok=False)
        except FileExistsError:
            return None
        try:
            subprocess.run([gh, "api", "--method", "POST",
                            f"repos/{slug}/actions/jobs/{job_id}/rerun"],
                           check=True, capture_output=True, timeout=25)
        except (OSError, subprocess.SubprocessError):
            # A timeout may hide an accepted rerun. Keep the reservation.
            return "request_unconfirmed"
        return "requested"
    return None


def save(path: Path, state: dict) -> None:
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps({**state, "updated": time.time()}), encoding="utf-8")
    os.replace(temp, path)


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


def observe(gh: str, slug: str, sha: str, path: Path, branch=None) -> None:
    deadline = time.monotonic() + MAX_WAIT
    errors = 0
    state = {"headSha": sha, "repository": slug, "status": "waiting_for_run"}
    previous_attempt_until = 0.0
    previous_phase = None
    interval = 0
    while time.monotonic() < deadline:
        try:
            current = query(gh, slug, sha, branch)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            errors += 1
            if errors >= 4:
                state["status"] = "query_error"
                break
        else:
            errors = 0
            if (previous_attempt_until and current.get("attempt") == 1
                    and current.get("status") == "completed"):
                # A delayed attempt 2 must not turn attempt 1 into a new failure.
                if time.monotonic() >= previous_attempt_until:
                    state["status"] = "retry_unconfirmed"
                    break
            else:
                state.update(current)
            if state["status"] == "checks_unverified":
                break
            if state["status"] == "completed":
                if state.get("conclusion") in ("success", "skipped", "neutral"):
                    break
                try:
                    retry = retry_runner_failure(gh, slug, state, path)
                except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                    retry = "diagnosis_unavailable"
                if retry:
                    state["retry"] = retry
                if retry == "request_unconfirmed":
                    state.update(status="retry_unconfirmed", conclusion="")
                    break
                if retry != "requested":
                    break
                previous_attempt_until = time.monotonic() + 120
                state.update(status="retry_requested", conclusion="")

        phase = (state["status"], state.get("attempt"))
        interval = min(interval + 1, len(INTERVALS) - 1) if phase == previous_phase else 0
        previous_phase = phase
        save(path, state)
        delay = 30 if state["status"] == "retry_requested" else INTERVALS[interval]
        time.sleep(max(0, min(delay, deadline - time.monotonic())))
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
