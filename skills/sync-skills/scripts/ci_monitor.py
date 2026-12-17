"""Bounded local GitHub Actions observer for one pushed SHA. No write access to GitHub."""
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
         "--workflow", "ci.yml", "--limit", "1", "--json", "status,conclusion,url,headSha"],
        check=True, capture_output=True, timeout=25,
    )
    runs = json.loads(response.stdout)
    if not runs:
        return {"status": "waiting_for_run"}
    run = runs[0]
    if run["headSha"] != sha:
        raise ValueError("Unexpected commit")
    return run


def save(path: Path, state: dict) -> None:
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps({**state, "updated": time.time()}), encoding="utf-8")
    os.replace(temp, path)


def monitor(gh: str, slug: str, sha: str, path: Path) -> None:
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Invalid SHA")
    deadline = time.monotonic() + 7200
    errors = 0
    state = {"headSha": sha}
    while time.monotonic() < deadline:
        try:
            state.update(query(gh, slug, sha))
            errors = 0
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            errors += 1
            if errors >= 4:
                state["status"] = "query_error"
                break
        save(path, state)
        if state.get("status") == "completed":
            if state.get("conclusion") == "success":
                return
            break
        time.sleep(30)
    else:
        state["status"] = "monitor_timeout"
    label = "CI did not pass" if state["status"] == "completed" else "CI status unavailable"
    save(path, state)
    state["notificationSubmitted"] = notify(sha, label)
    save(path, state)


if __name__ == "__main__":
    monitor(sys.argv[1], sys.argv[2], sys.argv[3], Path(sys.argv[4]))
