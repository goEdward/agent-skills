"""Local-only GitHub Actions results, shared by detached observers."""
import re
import sqlite3
import time
from contextlib import contextmanager, closing
from pathlib import Path


def location():
    return Path.home() / ".local" / "state" / "github-ci-notify" / "results.sqlite3"


def validate(repo, branch, sha):
    if (not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+", repo)
            or repo.split("/")[1] in (".", "..")
            or not re.fullmatch(r"[0-9a-f]{40}", sha)
            or not branch or branch.startswith("-") or not branch.isprintable()
            or any(c.isspace() for c in branch)):
        raise ValueError("Expected GitHub owner/repository, branch and full commit SHA")


@contextmanager
def writer():
    path = location()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS results (
            repo TEXT, branch TEXT, workflow TEXT, run INTEGER, attempt INTEGER,
            sha TEXT, result TEXT, updated INTEGER,
            PRIMARY KEY(repo, branch, workflow))""")
        db.execute("""CREATE TABLE IF NOT EXISTS workers (
            repo TEXT, branch TEXT, sha TEXT, started INTEGER,
            PRIMARY KEY(repo, branch, sha))""")
        db.execute("""CREATE TABLE IF NOT EXISTS observations (
            repo TEXT, branch TEXT, sha TEXT, started INTEGER, status TEXT,
            PRIMARY KEY(repo, branch))""")
        yield db


def claim(repo, branch, sha):
    validate(repo, branch, sha)
    now = time.time_ns()
    with writer() as db:
        db.execute("DELETE FROM workers WHERE started < ?", (now - 7500 * 10**9,))
        inserted = db.execute("INSERT OR IGNORE INTO workers VALUES(?,?,?,?)",
                              (repo.lower(), branch, sha, now)).rowcount
        return now if inserted else None


def release(repo, branch, sha, status=None, owner=None):
    key = repo.lower(), branch, sha
    with writer() as db:
        row = db.execute("SELECT started FROM workers WHERE repo=? AND branch=? AND sha=?", key).fetchone()
        if not row or (owner is not None and row[0] != owner):
            return False
        if status and status != "no_run":
            db.execute("""INSERT INTO observations VALUES(?,?,?,?,?)
                ON CONFLICT(repo, branch) DO UPDATE SET sha=excluded.sha,
                    started=excluded.started, status=excluded.status
                WHERE excluded.started >= observations.started""", (*key, row[0], status))
        db.execute("DELETE FROM workers WHERE repo=? AND branch=? AND sha=?", key)


def record(repo, branch, sha, workflow, run, attempt, result):
    """Keep the last decisive result, including success as an ordering barrier."""
    validate(repo, branch, sha)
    if result not in {"failure", "timed_out", "startup_failure", "action_required",
                      "checks_unverified", "success"}:
        return False
    if not (isinstance(run, int) and run > 0 and isinstance(attempt, int) and attempt > 0):
        raise ValueError("Missing workflow run ID or attempt")
    with writer() as db:
        # Migrate the legacy workflow name only for the exact same GitHub run.
        if str(workflow).isdigit():
            db.execute("""UPDATE OR IGNORE results SET workflow=? WHERE repo=? AND branch=?
                        AND workflow='ci.yml' AND run=? AND sha=?""",
                       (str(workflow), repo.lower(), branch, run, sha))
        if result == "success":
            db.execute("DELETE FROM observations WHERE repo=? AND branch=? AND sha=?",
                       (repo.lower(), branch, sha))
        changed = db.execute("""INSERT INTO results VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(repo, branch, workflow) DO UPDATE SET
              run=excluded.run, attempt=excluded.attempt, sha=excluded.sha,
              result=excluded.result, updated=excluded.updated
            WHERE (excluded.run, excluded.attempt) > (results.run, results.attempt)
               OR (excluded.run = results.run AND excluded.attempt = results.attempt
                   AND excluded.sha = results.sha AND results.result = 'checks_unverified'
                   AND excluded.result = 'success')""",
                             (repo.lower(), branch, str(workflow), run, attempt,
                              sha, result, time.time_ns()))
        return changed.rowcount == 1


def pending():
    """Read without creating a database, contacting GitHub or waiting on a writer."""
    path = location()
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT repo, branch, workflow, run, attempt, sha, result
                             FROM results WHERE result != 'success' ORDER BY updated DESC""")
        alerts = [dict(row, url=f"https://github.com/{row['repo']}/actions/runs/{row['run']}")
                  for row in rows]
        gaps = db.execute("""SELECT repo, branch, sha, status AS result FROM observations
                             WHERE status IN ('query_error', 'timeout') ORDER BY started DESC""")
        alerts.extend(dict(row, url=f"https://github.com/{row['repo']}/actions") for row in gaps)
        return alerts


def remind(limit=3):
    try:
        rows = pending()
    except (OSError, sqlite3.Error):
        print("Local CI history unavailable. Push unaffected.")
        return
    if rows:
        print(f"Local CI reminders ({len(rows)}, last observed, no network check):")
        for r in rows[:limit]:
            print(f"  {r['repo']} {r['branch']} {r['sha'][:8]} {r['result']} {r['url']}")
        if len(rows) > limit:
            print(f"  {len(rows)-limit} more. Run ci_watch.py list for all.")
