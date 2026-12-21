"""Bounded local GitHub Actions observer for one pushed SHA. Retry a confirmed hosted runner failure once."""
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path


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
$icon.Icon = [System.Drawing.SystemIcons]::Warning
$icon.Visible = $true
$icon.ShowBalloonTip(8000, 'sync-skills', $env:SYNC_CI_MESSAGE, 'Warning')
Start-Sleep -Seconds 9
$icon.Dispose()
"""
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
    else:
        cmd = ["notify-send", "sync-skills", message]
    try:
        result = subprocess.run(cmd, env={**os.environ, "SYNC_CI_MESSAGE": message}, timeout=20)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def query(gh: str, slug: str, sha: str) -> dict:
    response = subprocess.run(
        [gh, "run", "list", "--repo", slug, "--commit", sha, "--event", "push",
         "--workflow", "ci.yml", "--limit", "1", "--json", "status,conclusion,url,headSha,databaseId,attempt"],
        check=True, capture_output=True, timeout=25,
    )
    runs = json.loads(response.stdout)
    if not runs:
        return {"status": "waiting_for_run"}
    run = runs[0]
    if run["headSha"] != sha:
        raise ValueError("Unexpected commit")
    if run.get("status") == "completed" and run.get("conclusion") == "success":
        jobs = github_json(gh, f"repos/{slug}/actions/runs/{run['databaseId']}/jobs")["jobs"]
        passed = {job["name"] for job in jobs if job.get("conclusion") == "success"}
        missing = {"Verify on macos-latest", "Verify on windows-latest"} - passed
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


def monitor(gh: str, slug: str, sha: str, path: Path) -> None:
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Invalid SHA")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", slug):
        raise ValueError("Invalid GitHub repository")
    deadline = time.monotonic() + 7200
    errors = 0
    state = {"headSha": sha}
    previous_attempt_until = 0.0
    while time.monotonic() < deadline:
        try:
            current = query(gh, slug, sha)
            if (previous_attempt_until > time.monotonic() and
                    current.get("attempt") == 1 and current.get("status") == "completed"):
                time.sleep(30)
                continue
            state.update(current)
            errors = 0
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            errors += 1
            if errors >= 4:
                state["status"] = "query_error"
                break
        if state.get("status") == "checks_unverified":
            break
        if state.get("status") == "completed":
            if state.get("conclusion") == "success":
                save(path, state)
                return
            if state.get("conclusion") in ("skipped", "neutral"):
                break
            try:
                retry = retry_runner_failure(gh, slug, state, path)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                retry = "diagnosis_unavailable"
            if retry:
                state["retry"] = retry
            if retry == "request_unconfirmed":
                state["status"] = "retry_unconfirmed"
                state["conclusion"] = ""
                break
            if retry == "requested":
                previous_attempt_until = time.monotonic() + 120
                state["status"] = "retry_requested"
                state["conclusion"] = ""
                save(path, state)
                time.sleep(30)
                continue
            break
        save(path, state)
        time.sleep(30)
    else:
        state["status"] = "monitor_timeout"
    labels = {"checks_unverified": "CI platform checks missing or skipped",
              "retry_unconfirmed": "CI rerun unconfirmed, check Actions before retrying",
              "monitor_timeout": "CI monitor timed out", "query_error": "CI query failed"}
    if state["status"] == "completed":
        label = {"skipped": "CI skipped", "neutral": "CI neutral", "cancelled": "CI cancelled"}.get(
            state.get("conclusion"), "CI did not pass")
    else:
        label = labels.get(state["status"], "CI status unavailable")
    save(path, state)
    state["notificationSubmitted"] = notify(sha, label)
    save(path, state)


if __name__ == "__main__":
    monitor(sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4]))
