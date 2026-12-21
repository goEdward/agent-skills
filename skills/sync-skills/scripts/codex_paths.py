"""Local Codex discovery shared by setup and the standalone doctor."""
import os
import sys
from pathlib import Path


def codex_home():
    configured = os.environ.get("CODEX_HOME", "").strip()
    return Path(configured).expanduser().absolute() if configured else Path.home() / ".codex"


def skills_dir(home, managed):
    private = home / "skills"
    shared = Path.home() / ".agents" / "skills"
    # Explicit profiles prefer their own store on ties. Ignore bundled .system.
    roots = (private, shared) if os.environ.get("CODEX_HOME", "").strip() else (shared, private)

    def rank(root):
        if not root.is_dir():
            return 0
        entries = [p for p in root.iterdir() if not p.name.startswith(".") and p.is_dir()]
        if any(managed(p) for p in entries):
            return 3
        if any((p / "SKILL.md").is_file() for p in entries):
            return 2
        return 1

    available = {}
    for root in roots:
        try:
            available[root] = rank(root)
        except OSError as exc:
            print(f"Skipping unreadable Codex skills directory {root}: {exc}", file=sys.stderr)
    if not available:
        raise OSError("No accessible Codex skills directory")
    return max(available, key=available.get)


def with_web_rule(body: str, skills_root: Path) -> str:
    """Keep Codex setup and doctor aligned without copying agent-specific instructions."""
    rule = skills_root / "web-access" / "agents" / "codex" / "rules" / "web-access-routing.md"
    if rule.is_file():
        return body + "\n\n" + rule.read_text(encoding="utf-8").strip()
    return body
