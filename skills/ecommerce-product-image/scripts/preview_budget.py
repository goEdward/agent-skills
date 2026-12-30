"""Count only previews issued by this skill. No access to host history or settings."""

import os
from contextlib import contextmanager
from pathlib import Path

from project import digest, read, require, save
from providers.task import task_lock, task_root

WARN = 20_000_000
LIMIT = 30_000_000


def location(root):
    session = os.environ.get("CODEX_THREAD_ID") or os.environ.get(
        "IMAGE_PREVIEW_SESSION"
    )
    if session:
        folder = (
            Path.home()
            / ".cache"
            / "ecommerce-product-image"
            / "previews"
            / digest(session)
        )
        return folder, "session"
    root = root.resolve()
    if root.name == ".intake" and task_root(root.parent) != root.parent:
        # Before init, child versions already share their parent task's budget.
        root = root.parent
    return task_root(root) / "reports" / "preview", "task"


def summary(scope, used):
    return {
        "scope": scope,
        "encoded_bytes": used,
        "remaining": LIMIT - used,
        "warning": used >= WARN,
        "limit": LIMIT,
    }


def usage(root):
    folder, scope = location(root)
    path = folder / "budget.json"
    return summary(scope, read(path)["used"] if path.exists() else 0)


@contextmanager
def reserve(root):
    folder, scope = location(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "budget.json"
    with task_lock(folder):
        state = read(path) if path.exists() else {"used": 0, "seen": {}}
        require(0 <= state["used"] <= LIMIT, "invalid preview budget")
        yield state, scope
        save(path, state)


def issue(root, candidates, repeat):
    rows = []
    with reserve(root) as (state, scope):
        for item in candidates:
            key = item["sha256"]
            reference = {"input": item["input"], "source": item["source"]}
            if key in state["seen"] and not repeat:
                rows.append(dict(reference, already_issued=True))
                continue
            cost = 4 * ((item["bytes"] + 2) // 3)
            if state["used"] + cost > LIMIT:
                rows.append(
                    dict(
                        reference,
                        blocked=True,
                        needed=cost,
                        action="preview budget: use a smaller crop or continue in a fresh session",
                    )
                )
                continue
            state["used"] += cost
            state["seen"][key] = state["seen"].get(key, 0) + 1
            rows.append(dict(item, encoded_bytes=cost, issued=state["seen"][key]))
        budget = summary(scope, state["used"])
    return {
        "previews": rows,
        "bytes": sum(x.get("bytes", 0) for x in rows),
        "budget": budget,
    }
