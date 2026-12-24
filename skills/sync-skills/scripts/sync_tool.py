#!/usr/bin/env python3
"""Cross-platform skill repository doctor, test gate, privacy audit & GitHub sync tool.

Pure Python 3 standard library implementation for macOS, Windows, and Linux.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import tempfile
import hashlib
import json
import os
import runpy
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_SECRETS_FILE = Path.home() / ".config" / "agent-secrets" / "sync-skills.env"
ANTIGRAVITY_CONFIG_DIR = Path.home() / ".gemini" / "config"
ANTIGRAVITY_SKILLS_DIR = ANTIGRAVITY_CONFIG_DIR / "skills"
ANTIGRAVITY_SKILLS_JSON = ANTIGRAVITY_CONFIG_DIR / "skills.json"
ANTIGRAVITY_RULE_FILE = ANTIGRAVITY_CONFIG_DIR / "rules" / "skills-management.md"
_paths = runpy.run_path(str(Path(__file__).resolve().with_name("codex_paths.py")))
CODEX_DIR = _paths["codex_home"]()
CODEX_AGENTS_MD = CODEX_DIR / "AGENTS.md"
CLAUDE_DIR = Path.home() / ".claude"
CLAUDE_SKILLS_DIR = CLAUDE_DIR / "skills"
MANAGED_BLOCK_START = "<!-- agent-skills:start -->"
MANAGED_BLOCK_END = "<!-- agent-skills:end -->"
MANAGED_COPY_MARKER = ".agent-skills-managed.json"

FORBIDDEN_FILENAME_PATTERNS = [
    re.compile(r"(^|/)\.env(\.[^/]+)?$", re.IGNORECASE),
    re.compile(r"\.local\.[^/]+$", re.IGNORECASE),
    re.compile(r"\.secret\.[^/]+$", re.IGNORECASE),
    re.compile(r"\.(pem|key|p12|pfx)$", re.IGNORECASE),
    re.compile(r"(^|/)\.DS_Store$"),
    re.compile(r"(^|/)Thumbs\.db$", re.IGNORECASE),
]

ALLOWED_FILENAME_EXCEPTIONS = [
    re.compile(r"(^|/)\.env\.example$", re.IGNORECASE),
    re.compile(r"\.example\.env$", re.IGNORECASE),
    re.compile(r"\.env\.template$", re.IGNORECASE),
    re.compile(r"(^|/)config\.example\.[^/]+$", re.IGNORECASE),
]

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI/Anthropic API key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("GitHub personal access token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("AWS access key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    (
        "Private key block",
        re.compile(r"-----BEGIN " + r"(?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
]

MAC_USER_PATH_RE = re.compile(r"/Users/([A-Za-z0-9._-]+)/")
LINUX_USER_PATH_RE = re.compile(r"/home/([A-Za-z0-9._-]+)/")
WIN_USER_PATH_RE = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+([A-Za-z0-9._-]+(?: [A-Za-z0-9._-]+)?)[\\/]")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
ASIN_RE = re.compile(r"\b(B0[A-Z0-9]{8})\b", re.IGNORECASE)

PLACEHOLDER_USERS = {
    "user",
    "username",
    "your-username",
    "your_username",
    "yourname",
    "example",
    "alice",
    "bob",
    "name",
    "me",
    "test",
}

SAFE_EMAIL_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "users.noreply.github.com",
    "localhost",
}

SYNTHETIC_ASIN_PATTERNS = [
    re.compile(r"^B0X{8}$"),
    re.compile(r"^B0Y{8}$"),
    re.compile(r"^B0EXAMPLE\d*$"),
    re.compile(r"^B0TEST[A-Z0-9]*$"),
    re.compile(r"^B0000000\d{2}$"),
    re.compile(r"^B012345678$"),
    re.compile(r"^B087654321$"),
    re.compile(r"^B076543210$"),
]

CRLF_ALLOWED_SUFFIXES = {".ps1", ".bat", ".cmd"}

# Cross-agent & cross-OS portability heuristics (emit warnings, never false-block valid guarded code)
SHARED_SKILL_AGENT_SPECIFIC_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Antigravity-only tool 'run_command'", re.compile(r"`run_command`")),
    ("Antigravity-only tool 'browsermcp'", re.compile(r"`browsermcp`")),
    ("Antigravity-only config path '~/.gemini/'", re.compile(r"~/\.gemini/")),
    ("Codex-only config path '~/.codex/'", re.compile(r"~/\.codex/")),
]

SHARED_SINGLE_AGENT_LINK_RE = re.compile(r"\]\([^)]*agents/(antigravity|codex|claude)/")

SINGLE_OS_SCRIPT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("macOS-only command 'open -a'", re.compile(r"\bopen\s+-a\b")),
    ("macOS-only command 'pbcopy'/'pbpaste'", re.compile(r"\bpb(?:copy|paste)\b")),
    ("macOS-only command 'osascript'", re.compile(r"\bosascript\b")),
    ("Windows-only command 'powershell.exe'", re.compile(r"\bpowershell\.exe\b", re.IGNORECASE)),
    ("Windows-only command 'cmd /c'", re.compile(r"""['"]cmd['"],\s*['"]/c['"]|\bcmd\s+/c\b""", re.IGNORECASE)),
    ("POSIX-only '/tmp/' path literal", re.compile(r"""['"]/tmp/""")),
]

OS_BRANCH_GUARD_RE = re.compile(
    r"\b(?:process\.platform|os\.platform|platform\.system|sys\.platform|os\.name)\b"
)

HTTP1_FALLBACK_TRIGGERS = (
    "ssl_error_syscall",
    "http/2",
    "rpc failed",
    "libressl",
    "connection reset",
    "unexpected eof",
)


def configure_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def load_local_env(env_path: Path = DEFAULT_SECRETS_FILE) -> dict[str, str]:
    data: dict[str, str] = {}
    if not env_path.is_file():
        return data
    for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        data[key] = value
    return data


def read_managed_copy_repo_root(skill_dir: Path) -> Path | None:
    """Read repoRoot from .agent-skills-managed.json inside a Windows managed real-directory copy."""
    marker = skill_dir / MANAGED_COPY_MARKER
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("managedBy") == "agent-skills":
            raw = data.get("repoRoot")
            if isinstance(raw, str) and raw.strip():
                return Path(raw.strip()).expanduser().resolve()
    except (OSError, json.JSONDecodeError):
        pass
    return None


def resolve_repo_dir(cli_repo: str | None, local_env: dict[str, str]) -> Path:
    if cli_repo:
        return Path(cli_repo).expanduser().resolve()
    env_repo = local_env.get("SKILLS_REPO_DIR", "").strip()
    if env_repo:
        return Path(env_repo).expanduser().resolve()

    cur = Path(__file__).resolve().parent
    for parent in [cur, *cur.parents]:
        if (parent / ".git").exists():
            return parent
    # When invoked from a Windows managed real-directory copy, read .agent-skills-managed.json
    skill_root = Path(__file__).resolve().parent.parent
    managed_repo = read_managed_copy_repo_root(skill_root)
    if managed_repo is not None and (managed_repo / ".git").exists():
        return managed_repo
    return (Path.home() / "agent-skills").resolve()


def run_git(repo: Path, args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
    cmd = ["git", "-C", str(repo), "-c", "core.quotepath=false", *args]
    if "-z" in args:
        result = run_git_bytes(repo, args)
        try:
            output = result.stdout.decode("utf-8")
        except UnicodeDecodeError:
            return subprocess.CompletedProcess(cmd, 1, "", "Invalid UTF-8 Git path")
        return subprocess.CompletedProcess(cmd, result.returncode, output, result.stderr.decode("utf-8", "replace"))
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def run_git_network(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run network git command (pull/push) with automatic HTTP/1.1 fallback on SSL/HTTP2 errors."""
    res = run_git(repo, args)
    if res.returncode == 0:
        return res
    combined = (res.stdout + "\n" + res.stderr).lower()
    if any(trigger in combined for trigger in HTTP1_FALLBACK_TRIGGERS):
        print("Notice: GitHub TLS/HTTP2 glitch detected; retrying with HTTP/1.1 ...")
        return run_git(repo, ["-c", "http.version=HTTP/1.1", *args])
    return res


def run_git_bytes(repo: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    cmd = ["git", "-C", str(repo), "-c", "core.quotepath=false", *args]
    return subprocess.run(cmd, capture_output=True)


def parse_porcelain_z(repo: Path) -> tuple[bool, list[tuple[str, str]]]:
    """Parse `git status --porcelain=v1 -z -uall` safely for all filenames (spaces, quotes, arrows)."""
    res = run_git(repo, ["status", "--porcelain=v1", "-z", "-uall"])
    if res.returncode != 0:
        return False, []
    entries: list[tuple[str, str]] = []
    tokens = res.stdout.split("\x00")
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if not token:
            i += 1
            continue
        if len(token) < 4:
            i += 1
            continue
        xy = token[:2]
        rel = token[3:]
        entries.append((xy, rel))
        # In porcelain -z mode, rename/copy entries are followed by an extra NUL-terminated source path
        if xy[0] in ("R", "C"):
            i += 2
        else:
            i += 1
    return True, entries


def strip_frontmatter(md_text: str) -> str:
    lines = md_text.lstrip("\ufeff").splitlines()
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                return "\n".join(lines[idx + 1 :]).strip()
    return md_text.lstrip("\ufeff").strip()


def parse_frontmatter(md_text: str) -> dict[str, str] | None:
    lines = md_text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return None

    result: dict[str, str] = {}
    current_key: str | None = None
    multiline_buf: list[str] = []

    def flush() -> None:
        nonlocal current_key, multiline_buf
        if current_key is not None and multiline_buf:
            result[current_key] = " ".join(x.strip() for x in multiline_buf if x.strip())
        current_key = None
        multiline_buf = []

    for line in lines[1:end_idx]:
        if current_key is not None:
            if line.startswith(" ") or line.startswith("\t"):
                multiline_buf.append(line)
                continue
            if not line.strip():
                continue
            flush()
        if not line.strip() or line.strip().startswith("#"):
            continue
        if line.startswith(" ") or line.startswith("\t"):
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            k = k.strip()
            v = v.strip()
            if v in (">", ">-", "|", "|-"):
                current_key = k
                result[k] = ""
            else:
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                    v = v[1:-1]
                result[k] = v
    flush()
    return result


def decode_text_bytes(raw: bytes) -> str | None:
    """Decode text including UTF-16 and BOM-marked UTF-32. Skip binary files."""
    if not raw:
        return ""
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return raw.decode("utf-32", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16", errors="replace").lstrip("\ufeff")
        except UnicodeError:
            return None
    sample = raw[:8192]
    if b"\x00" in sample:
        even_len = len(sample) - (len(sample) % 2)
        if even_len >= 4:
            evens = sample[0:even_len:2]
            odds = sample[1:even_len:2]
            half = even_len // 2
            if odds.count(0) >= half * 0.6 and evens.count(0) == 0:
                return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
            if evens.count(0) >= half * 0.6 and odds.count(0) == 0:
                return raw.decode("utf-16-be", errors="replace").lstrip("\ufeff")
        return None
    return raw.decode("utf-8", errors="replace").lstrip("\ufeff")


def is_binary_bytes(raw: bytes) -> bool:
    return decode_text_bytes(raw) is None


def is_synthetic_asin(asin: str) -> bool:
    upper = asin.upper()
    return any(p.fullmatch(upper) for p in SYNTHETIC_ASIN_PATTERNS)


def find_python_for_tests() -> str:
    """Prefer current Python when 3.10+, otherwise search for Python 3.10+."""
    if sys.version_info >= (3, 10):
        return sys.executable
    candidates = ["python3.13", "python3.12", "python3.11", "python3.10"]
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    for extra in (
        Path.home() / ".local" / "bin" / "python3.12",
        Path("/opt/homebrew/bin/python3"),
    ):
        if extra.is_file():
            return str(extra)
    return sys.executable


def find_node_for_tests() -> str | None:
    found = shutil.which("node")
    if found:
        return found
    for extra in (Path("/opt/homebrew/bin/node"), Path("/usr/local/bin/node")):
        if extra.is_file():
            return str(extra)
    return None


def find_gh_cli() -> str | None:
    found = shutil.which("gh")
    if found:
        return found
    for extra in (Path("/opt/homebrew/bin/gh"), Path("/usr/local/bin/gh")):
        if extra.is_file():
            return str(extra)
    return None


def files_need_ci_watch(file_paths: list[str]) -> bool:
    """Only the root README is exempt from waiting for the matrix."""
    return any(rel != "README.md" for rel in file_paths)


def remote_to_actions_url(remote_url: str) -> str:
    url = remote_url.strip()
    if url.startswith("git@github.com:"):
        slug = url[len("git@github.com:") :].removesuffix(".git")
        return f"https://github.com/{slug}/actions"
    if "github.com/" in url:
        clean = url.removesuffix(".git").rstrip("/")
        return f"{clean}/actions"
    return ""


def list_unpushed_commits(repo: Path) -> list[str]:
    """Return unpushed commit SHAs (oldest-first), covering both tracked branches and new branches without upstream."""
    if run_git(repo, ["rev-parse", "--verify", "HEAD"]).returncode:
        branch = run_git(repo, ["symbolic-ref", "--quiet", "HEAD"])
        if not branch.returncode and run_git(repo, ["show-ref", "--verify", "--quiet", branch.stdout.strip()]).returncode == 1:
            return []
        raise RuntimeError("Cannot resolve HEAD")
    upstream_res = run_git(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
    if upstream_res.returncode == 0 and upstream_res.stdout.strip():
        rev_res = run_git(repo, ["rev-list", "--reverse", "@{u}..HEAD"])
    else:
        rev_res = run_git(repo, ["rev-list", "--reverse", "HEAD", "--not", "--remotes=origin"])
    if rev_res.returncode != 0:
        raise RuntimeError("Cannot enumerate local commit history")
    return [ln.strip() for ln in rev_res.stdout.splitlines() if ln.strip()]


def list_commit_changed_entries(repo: Path, sha: str) -> list[tuple[str, str]]:
    """Return (status, repo-relative path) pairs for files touched in a single commit."""
    res = run_git(repo, ["diff-tree", "--no-commit-id", "--name-status", "-r", "--root", "-m", "-z", sha])
    if res.returncode:
        raise RuntimeError("Cannot enumerate commit paths")
    tokens = [t for t in res.stdout.split("\x00") if t != ""]
    entries: list[tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        status = tokens[i]
        if status and status[0] in ("R", "C"):
            if i + 2 < len(tokens):
                entries.append((status, tokens[i + 2]))
            i += 3
        else:
            if i + 1 < len(tokens):
                entries.append((status, tokens[i + 1]))
            i += 2
    return entries


def list_unpushed_changed_rels(repo: Path) -> list[str]:
    """Return repo-relative paths changed in unpushed commits (tracked upstream or new unpushed branch)."""
    upstream_res = run_git(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
    if upstream_res.returncode == 0 and upstream_res.stdout.strip():
        diff_res = run_git(repo, ["diff", "--name-only", "-z", "@{u}..HEAD"])
        if diff_res.returncode != 0:
            raise RuntimeError("Cannot inspect upstream diff")
        return [p for p in diff_res.stdout.split("\x00") if p]

    rels: list[str] = []
    seen: set[str] = set()
    for sha in list_unpushed_commits(repo):
        for status, rel in list_commit_changed_entries(repo, sha):
            if rel not in seen:
                seen.add(rel)
                rels.append(rel)
    return rels


def detect_changed_skills_with_code(repo: Path) -> list[str]:
    """Return skill names whose tested code, platform scripts, manifests, or structured configs changed."""
    ok, entries = parse_porcelain_z(repo)
    rels: list[str] = [rel for _, rel in entries] if ok else []
    rels.extend(list_unpushed_changed_rels(repo))

    touched: set[str] = set()
    for rel in rels:
        parts = Path(rel).parts
        if len(parts) < 3 or parts[0] != "skills":
            continue
        if parts[2] in {"scripts", "tests", "platforms", "templates"} or parts[2] == "skill.manifest.json":
            touched.add(parts[1])
        elif parts[2] == "references" and Path(rel).suffix.lower() in {".json", ".yml", ".yaml"}:
            touched.add(parts[1])
    return sorted(touched)


def detect_changed_root_tests(repo: Path) -> bool:
    """Return True if setup.py, rules/, or repo-root tests/ changed in working tree or unpushed commits."""
    ok, entries = parse_porcelain_z(repo)
    rels: list[str] = [rel for _, rel in entries] if ok else []
    rels.extend(list_unpushed_changed_rels(repo))

    for rel in rels:
        parts = Path(rel).parts
        if rel == "setup.py" or (parts and parts[0] in {"tests", "rules"}):
            return True
    return False


def _combine_process_output(proc: subprocess.CompletedProcess[str]) -> list[str]:
    parts = [p.strip() for p in (proc.stdout, proc.stderr) if p and p.strip()]
    return "\n".join(parts).splitlines()


def version_only(repo: Path, rel: str, base: str | None) -> bool:
    """Compare complete manifests. Additions, deletions and unknown bases stay conservative."""
    previous = run_git(repo, ["show", f"{base or '@{u}'}:{rel}"])
    if previous.returncode:
        return False
    try:
        old = json.loads(previous.stdout)
        new = json.loads(run_git(repo, ["show", f"HEAD:{rel}"]).stdout if base else
                         (repo / rel).read_text(encoding="utf-8"))
        if not isinstance(old, dict) or not isinstance(new, dict):
            return False
        versions = [obj.pop("version", None) for obj in (old, new)]
        return (all(isinstance(v, str) and v for v in versions) and versions[0] != versions[1]
                and json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True))
    except (OSError, ValueError):
        return False


def test_plan(repo: Path, base: str | None = None) -> tuple[bool, list[str], list[str]]:
    """Return full-suite flag, skill targets and root unittest filters."""
    if base is not None:
        if not re.fullmatch(r"[0-9a-f]{40}", base):
            return True, [], []
        diff = run_git(repo, ["diff", "--no-renames", "--name-only", "-z", base, "HEAD"])
        if diff.returncode:
            return True, [], []
        paths = set(diff.stdout.split("\x00")) - {""}
    else:
        ok, entries = parse_porcelain_z(repo)
        if not ok:
            return True, [], []
        if any("R" in status for status, _ in entries):
            return True, [], []
        paths = {rel for _, rel in entries}
        for sha in list_unpushed_commits(repo):
            paths.update(rel for _, rel in list_commit_changed_entries(repo, sha))

    targets, suites = set(), set()
    for rel in paths:
        if rel == "README.md":
            continue
        path = Path(rel)
        parts = path.parts
        if len(parts) < 3 or parts[0] != "skills":
            return True, [], []
        name = parts[1]
        if name in {"sync-skills", "skill-auditor"} or "rules" in parts:
            return True, [], []
        if path.name == "skill.manifest.json" and not version_only(repo, rel, base):
            return True, [], []
        suites.add("test_entry_contract")
        if path.name == "SKILL.md" or name == "web-access":
            suites.add("test_install_modes")
        if name in {"listing-generation", "web-access"}:
            suites.add("test_runtime")
        if name == "listing-generation":
            suites.add("test_listing_regression")
        if path.suffix.lower() != ".md" or parts[2] in {"scripts", "tests", "templates", "platforms"}:
            targets.add(name)
    return False, sorted(targets), sorted(suites)


def run_skill_tests(repo: Path, skill_names: list[str] | None = None,
                    run_all: bool = False, base: str | None = None) -> dict[str, Any]:
    """Run bundled tests (selftest.py, unittest, node --test) for selected or changed skills."""
    skills_root = repo / "skills"
    suites = []
    if skill_names is None and not run_all:
        run_all, targets, suites = test_plan(repo, base)
    if base is not None and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"full={str(run_all).lower()}", file=output)
    if skill_names is not None:
        targets = skill_names
    elif run_all:
        if not skills_root.is_dir():
            return {
                "ok": False,
                "targets": [],
                "results": [
                    {
                        "skill": "repo-root",
                        "runner": "lookup",
                        "ok": False,
                        "summary": f"skills directory not found: {skills_root}",
                        "details": "",
                    }
                ],
            }
        targets = sorted(
            p.name for p in skills_root.iterdir() if p.is_dir() and not p.name.startswith(".")
        )

    py_bin = find_python_for_tests()
    node_bin = find_node_for_tests()
    py_env = {**os.environ, "PYTHONUTF8": "1"}
    results: list[dict[str, Any]] = []

    def run_group(name: str | None) -> list[dict[str, Any]]:
        results = []
        if name is None:
            root_tests_dir = repo / "tests"
            if (
                skill_names is None
                and root_tests_dir.is_dir()
                and list(root_tests_dir.glob("test_*.py"))
                and (run_all or suites)
            ):
                proc = subprocess.run(
                    [py_bin, "-m", "unittest", "discover", "-s", "tests",
                     *(f"-k{suite}" for suite in suites)],
                    cwd=str(repo),
                    env=py_env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                ok = proc.returncode == 0
                tail = _combine_process_output(proc)
                if ok and re.search(r"(?m)^Ran 0 tests? in ", proc.stderr):
                    ok = False
                    tail.append("No root unittest cases collected")
                results.append(
                    {
                        "skill": "repo-root",
                        "runner": "unittest",
                        "ok": ok,
                        "summary": tail[-1] if tail else f"exit {proc.returncode}",
                        "details": "\n".join(tail[-40:]) if not ok else "",
                    }
                )

            return results

        sdir = skills_root / name
        if not sdir.is_dir():
            if skill_names is not None:
                results.append(
                    {
                        "skill": name,
                        "runner": "lookup",
                        "ok": False,
                        "summary": f"skill directory not found: skills/{name}",
                        "details": "",
                    }
                )
            return results

        # 1. scripts/selftest.py
        selftest = sdir / "scripts" / "selftest.py"
        if selftest.is_file():
            proc = subprocess.run(
                [py_bin, str(selftest)],
                cwd=str(sdir),
                env=py_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            ok = proc.returncode == 0
            tail_lines = _combine_process_output(proc)
            results.append(
                {
                    "skill": name,
                    "runner": "selftest.py",
                    "ok": ok,
                    "summary": tail_lines[-1] if tail_lines else f"exit {proc.returncode}",
                    "details": "\n".join(tail_lines[-40:]) if not ok else "",
                }
            )

        # 2. tests/test_*.py
        tests_dir = sdir / "tests"
        if tests_dir.is_dir() and list(tests_dir.glob("test_*.py")):
            proc = subprocess.run(
                [py_bin, "-m", "unittest", "discover", "-s", "tests"],
                cwd=str(sdir),
                env=py_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            ok = proc.returncode == 0
            tail = _combine_process_output(proc)
            if ok and re.search(r"(?m)^Ran 0 tests? in ", proc.stderr):
                ok = False
                tail.append("No unittest cases collected")
            results.append(
                {
                    "skill": name,
                    "runner": "unittest",
                    "ok": ok,
                    "summary": tail[-1] if tail else f"exit {proc.returncode}",
                    "details": "\n".join(tail[-40:]) if not ok else "",
                }
            )

        # 3. scripts/*.test.mjs
        mjs_tests = sorted((sdir / "scripts").glob("*.test.mjs")) if (sdir / "scripts").is_dir() else []
        if mjs_tests:
            if not node_bin:
                results.append(
                    {
                        "skill": name,
                        "runner": "node --test",
                        "ok": False,
                        "summary": "node not found on PATH",
                        "details": "",
                    }
                )
            else:
                proc = subprocess.run(
                    [node_bin, "--test", "--test-reporter=spec", *[str(p) for p in mjs_tests]],
                    cwd=str(sdir),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                ok = proc.returncode == 0
                lines = [ln for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()]
                pass_line = next((ln for ln in reversed(lines) if "pass " in ln or "fail " in ln), "")
                if ok and re.search(r"(?m)^(?:ℹ|#)\s+tests 0\s*$", proc.stdout):
                    ok = False
                    pass_line = "No Node tests collected"
                fail_idx = next((i for i, ln in enumerate(lines) if "failing tests" in ln.lower()), None)
                detail_lines = lines[fail_idx:] if fail_idx is not None else lines[-60:]
                results.append(
                    {
                        "skill": name,
                        "runner": "node --test",
                        "ok": ok,
                        "summary": pass_line or f"exit {proc.returncode}",
                        "details": "\n".join(detail_lines[:80]) if not ok else "",
                    }
                )

        misplaced = any((sdir / "scripts").glob("test_*.py"))
        if misplaced or (not results and (skill_names is not None or not run_all or any((sdir / "scripts").glob("*.*")))):
            results.append({
                "skill": name, "runner": "discovery", "ok": False,
                "summary": ("Uncollected scripts/test_*.py" if misplaced else "No test suite collected"),
                "details": "Use tests/test_*.py, scripts/selftest.py or scripts/*.test.mjs.",
            })
        return results

    def timed_group(name: str | None) -> list[dict[str, Any]]:
        start = time.monotonic()
        rows = run_group(name)
        if rows:
            rows[-1]["groupSeconds"] = round(time.monotonic() - start, 3)
        return rows

    # Each suite runs in its own subprocess. Keep output in deterministic plan order.
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for rows in pool.map(timed_group, [None, *targets]):
            results.extend(rows)
    all_ok = all(row["ok"] for row in results)
    return {"ok": all_ok, "targets": targets, "results": results}


def is_tilde_path(raw_path: str) -> bool:
    """Return True if raw_path uses a leading '~' segment (which Antigravity does not expand)."""
    stripped = raw_path.strip()
    return stripped == "~" or stripped.startswith("~/") or stripped.startswith("~\\")


def resolve_antigravity_entry_path(raw_path: str, *, expand_tilde: bool = False) -> Path | None:
    """Resolve an entry path from ~/.gemini/config/skills.json using Antigravity's actual rules.

    - When expand_tilde=False, '~' paths are NOT expanded (returns None).
    - Relative paths resolve against ANTIGRAVITY_CONFIG_DIR (~/.gemini/config/), not process CWD.
    """
    stripped = raw_path.strip()
    if not stripped:
        return None
    if is_tilde_path(stripped):
        if not expand_tilde:
            return None
        if stripped == "~":
            return Path.home().resolve()
        rel_part = stripped[2:].replace("\\", "/")
        return (Path.home() / Path(rel_part)).resolve()
    candidate = Path(stripped)
    if candidate.is_absolute():
        return candidate.resolve()
    return (ANTIGRAVITY_CONFIG_DIR / candidate).resolve()


def inspect_antigravity_skills_json(repo: Path) -> tuple[list[str], list[str]]:
    """Inspect ~/.gemini/config/skills.json without letting expanduser() pass '~' paths."""
    errors: list[str] = []
    warnings: list[str] = []
    if not ANTIGRAVITY_SKILLS_JSON.is_file():
        return errors, warnings
    try:
        raw_text = ANTIGRAVITY_SKILLS_JSON.read_text(encoding="utf-8")
        config = json.loads(raw_text) if raw_text.strip() else {"entries": []}
        if not isinstance(config, dict):
            raise ValueError(f"Expected JSON object in {ANTIGRAVITY_SKILLS_JSON}")
    except Exception as exc:
        errors.append(f"[antigravity] Failed to parse {ANTIGRAVITY_SKILLS_JSON}: {exc}")
        return errors, warnings

    repo_targets = {
        (repo / "skills").resolve(),
        (repo / ".local-views" / "antigravity").resolve(),
    }
    for entry in config.get("entries", []):
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        raw = entry["path"]
        if is_tilde_path(raw):
            expanded = resolve_antigravity_entry_path(raw, expand_tilde=True)
            if expanded is not None and expanded in repo_targets:
                errors.append(
                    f"[antigravity] {ANTIGRAVITY_SKILLS_JSON} contains legacy tilde repo path '{raw}' "
                    f"(Antigravity does not expand '~'; re-run setup.py to clean legacy skills.json "
                    f"and use direct mounts in {ANTIGRAVITY_SKILLS_DIR})"
                )
            else:
                errors.append(
                    f"[antigravity] {ANTIGRAVITY_SKILLS_JSON} contains unsupported tilde path '{raw}' "
                    f"(Antigravity does not expand '~'; replace it with an absolute path or remove it)"
                )
            continue
        resolved = resolve_antigravity_entry_path(raw, expand_tilde=False)
        if resolved is not None and resolved in repo_targets:
            warnings.append(
                f"[antigravity] {ANTIGRAVITY_SKILLS_JSON} still contains legacy repo entry '{raw}' "
                f"(re-run setup.py to clean it and avoid duplicate loading with {ANTIGRAVITY_SKILLS_DIR})"
            )
    return errors, warnings


def strip_win_extended_prefix(raw: str) -> str:
    if raw.startswith("\\\\?\\UNC\\"):
        return "\\\\" + raw[8:]
    if raw.startswith("\\\\?\\"):
        return raw[4:]
    return raw


def normalize_path_for_compare(path: Path) -> str:
    try:
        resolved = str(path.resolve())
    except OSError:
        resolved = str(path)
    return os.path.normcase(os.path.normpath(strip_win_extended_prefix(resolved)))


def is_reparse_or_symlink(path: Path) -> bool:
    if path.is_symlink():
        return True
    if platform.system() == "Windows":
        try:
            st = os.lstat(path)
            return bool(getattr(st, "st_file_attributes", 0) & 0x400)
        except OSError:
            return False
    return False


def is_skill_mounted_to_repo(mount_path: Path, repo: Path) -> bool:
    """Return True if mount_path is properly mounted from repo and contains SKILL.md.

    - On Windows: requires a managed real directory copy (.agent-skills-managed.json) and rejects
      Junctions/symlinks because shallow directory scanners (Antigravity UI) skip reparse points.
    - On macOS/Linux: accepts symlinks/directories resolving inside repo.
    """
    if not (mount_path.exists() or mount_path.is_symlink()):
        return False
    if platform.system() == "Windows":
        if is_reparse_or_symlink(mount_path) or not mount_path.is_dir():
            return False
        managed_repo = read_managed_copy_repo_root(mount_path)
        if managed_repo is None:
            return False
        return (
            normalize_path_for_compare(managed_repo) == normalize_path_for_compare(repo)
            and (mount_path / "SKILL.md").is_file()
        )
    try:
        mount_path.resolve().relative_to(repo.resolve())
        return (mount_path / "SKILL.md").is_file()
    except (OSError, ValueError):
        return False


def run_doctor(repo: Path, local_env: dict[str, str]) -> dict[str, Any]:
    """Check global rules, agent mounts, setup.py --verify, and local secrets config."""
    rule_src = repo / "rules" / "skills-management.md"
    issues: list[str] = []
    notices: list[str] = []

    agy_sync_link = ANTIGRAVITY_SKILLS_DIR / "sync-skills"
    agy_skills_ok = is_skill_mounted_to_repo(agy_sync_link, repo)
    if not agy_skills_ok:
        issues.append(f"Antigravity skill mount ({agy_sync_link}) is missing or does not point into {repo}")

    agy_legacy_errors, agy_legacy_warnings = inspect_antigravity_skills_json(repo)
    issues.extend(agy_legacy_errors)
    notices.extend(agy_legacy_warnings)

    agy_rule_status = "missing"
    if ANTIGRAVITY_RULE_FILE.is_symlink():
        try:
            resolved_rule = ANTIGRAVITY_RULE_FILE.resolve(strict=True)
            expected_rule = rule_src.resolve(strict=True)
            agy_rule_status = (
                "ok"
                if normalize_path_for_compare(resolved_rule) == normalize_path_for_compare(expected_rule)
                else "outdated"
            )
        except (OSError, RuntimeError):
            agy_rule_status = "broken"
    elif ANTIGRAVITY_RULE_FILE.is_file():
        if rule_src.is_file() and ANTIGRAVITY_RULE_FILE.read_text(
            encoding="utf-8", errors="replace"
        ) == rule_src.read_text(encoding="utf-8", errors="replace"):
            agy_rule_status = "ok"
        else:
            agy_rule_status = "outdated"
    if agy_rule_status != "ok":
        issues.append(
            f"Antigravity global rule (~/.gemini/config/rules/skills-management.md) is {agy_rule_status}"
        )

    skills_root = _paths["skills_dir"](CODEX_DIR, lambda p: is_skill_mounted_to_repo(p, repo))
    codex_dir_exists = CODEX_DIR.exists() or skills_root.exists()
    codex_rule_status = "not_installed"
    codex_sync_mounted = False
    if codex_dir_exists:
        sync_link = skills_root / "sync-skills"
        codex_sync_mounted = is_skill_mounted_to_repo(sync_link, repo)
        if not codex_sync_mounted:
            issues.append(f"Codex skill mount ({sync_link}) is missing or points elsewhere")

        if CODEX_AGENTS_MD.is_file():
            content = CODEX_AGENTS_MD.read_text(encoding="utf-8", errors="replace")
            if MANAGED_BLOCK_START in content and MANAGED_BLOCK_END in content:
                rules_dir = repo / "rules"
                rule_files = sorted(p for p in rules_dir.glob("*.md") if p.is_file()) if rules_dir.is_dir() else []
                if rule_files:
                    parts = []
                    for md in rule_files:
                        text = strip_frontmatter(md.read_text(encoding="utf-8", errors="replace")).strip()
                        if text:
                            parts.append(text)
                    expected_body = _paths["with_web_rule"]("\n\n".join(parts), repo / "skills")
                    m = re.search(
                        re.escape(MANAGED_BLOCK_START) + r"\s*(.*?)\s*" + re.escape(MANAGED_BLOCK_END),
                        content,
                        re.DOTALL,
                    )
                    codex_rule_status = (
                        "ok" if (m and m.group(1).strip() == expected_body.strip()) else "outdated"
                    )
                else:
                    codex_rule_status = "ok"
            else:
                codex_rule_status = "missing"
        else:
            codex_rule_status = "missing"
        if codex_rule_status != "ok":
            issues.append(f"Codex global rule block in {CODEX_AGENTS_MD} is {codex_rule_status}")

    claude_dir_exists = CLAUDE_DIR.exists()
    claude_sync_mounted = False
    if claude_dir_exists:
        claude_sync_link = CLAUDE_SKILLS_DIR / "sync-skills"
        claude_sync_mounted = is_skill_mounted_to_repo(claude_sync_link, repo)
        if not claude_sync_mounted:
            issues.append("Claude Code skill mount (~/.claude/skills/sync-skills) is missing or points elsewhere")

    # Integrate setup.py --maintainer --verify --json if available
    setup_verify: dict[str, Any] | None = None
    setup_script = repo / "setup.py"
    setup_reported_missing_secrets = False
    if setup_script.is_file():
        vproc = subprocess.run(
            [sys.executable, str(setup_script), "--maintainer", "--verify", "--json"],
            env={**os.environ, "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if vproc.stdout.strip():
            try:
                setup_verify = json.loads(vproc.stdout)
                for err in setup_verify.get("errors", []):
                    if err in agy_legacy_errors:
                        continue
                    if err not in issues and f"setup.py verify: {err}" not in issues:
                        issues.append(f"setup.py verify: {err}")
                for warn in setup_verify.get("warnings", []):
                    if "[secrets] sync-skills local config not found" in warn:
                        setup_reported_missing_secrets = True
                    if warn not in notices:
                        notices.append(warn)
                if vproc.returncode != 0 and not setup_verify.get("errors"):
                    issues.append(f"setup.py --verify exited with code {vproc.returncode}")
            except json.JSONDecodeError as exc:
                err_tail = (vproc.stderr or vproc.stdout).strip().splitlines()
                detail = err_tail[-1] if err_tail else str(exc)
                issues.append(f"setup.py --verify returned invalid JSON: {detail}")
        elif vproc.returncode != 0:
            err_tail = vproc.stderr.strip().splitlines()
            detail = err_tail[-1] if err_tail else f"exit code {vproc.returncode}"
            issues.append(f"setup.py --verify failed ({vproc.returncode}): {detail}")

    custom_terms = [
        t.strip() for t in local_env.get("CUSTOM_REDACT_TERMS", "").split(",") if len(t.strip()) >= 2
    ]
    if not DEFAULT_SECRETS_FILE.is_file():
        if not setup_reported_missing_secrets:
            notices.append(
                f"Optional local secrets file not created yet: {DEFAULT_SECRETS_FILE} "
                "(copy from templates/config.example.env to enable custom redaction terms)"
            )
    elif not custom_terms:
        notices.append(
            f"CUSTOM_REDACT_TERMS is empty in {DEFAULT_SECRETS_FILE} "
            "(consider adding personal/brand terms for extra public-repo safety)"
        )

    return {
        "ok": len(issues) == 0,
        "repo": str(repo),
        "platform": platform.system(),
        "antigravity": {
            "skillsMounted": agy_skills_ok,
            "globalRule": agy_rule_status,
            "legacySkillsJsonErrors": agy_legacy_errors,
            "legacySkillsJsonWarnings": agy_legacy_warnings,
        },
        "codex": {
            "installed": codex_dir_exists,
            "syncSkillMounted": codex_sync_mounted,
            "globalRule": codex_rule_status,
        },
        "claude": {
            "installed": claude_dir_exists,
            "syncSkillMounted": claude_sync_mounted,
        },
        "localSecrets": {
            "exists": DEFAULT_SECRETS_FILE.is_file(),
            "customRedactTermCount": len(custom_terms),
        },
        "setupVerifyOk": setup_verify.get("ok") if setup_verify else None,
        "issues": issues,
        "notices": notices,
        "fixCommand": (
            f'python3 "{repo / "setup.py"}" --maintainer'
            if platform.system() != "Windows"
            else f'python "{repo / "setup.py"}" --maintainer'
        ),
    }


def tracked_remote(repo: Path) -> str:
    remote = run_git(repo, ["for-each-ref", "--points-at", "HEAD", "refs/heads",
                            "--format=%(HEAD) %(upstream:remotename)"])
    if remote.returncode:
        raise RuntimeError("Cannot determine tracking remote")
    return next((line[2:] for line in remote.stdout.splitlines() if line.startswith("* ") and line[2:]), "origin")


def get_status_info(repo: Path, local_env: dict[str, str]) -> dict[str, Any]:
    if not (repo / ".git").exists():
        return {"ok": False, "error": f"Not a git repository: {repo}"}

    branch_res = run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = branch_res.stdout.strip() if branch_res.returncode == 0 else "(unborn)"

    try:
        remote = tracked_remote(repo) if branch != "(unborn)" else "origin"
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}
    remote_res = run_git(repo, ["remote", "get-url", "--push", remote])
    remote_url = remote_res.stdout.strip() if remote_res.returncode == 0 else ""

    ok_status, porcelain_entries = parse_porcelain_z(repo)
    if not ok_status:
        return {"ok": False, "error": f"Failed to read git status in {repo}"}
    staged: list[str] = []
    modified: list[str] = []
    untracked: list[str] = []

    for xy, rel in porcelain_entries:
        if xy == "??":
            untracked.append(rel)
        else:
            if xy[0] != " ":
                staged.append(rel)
            if xy[1] != " ":
                modified.append(rel)

    ahead = 0
    behind = 0
    upstream_res = run_git(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
    upstream = upstream_res.stdout.strip() if upstream_res.returncode == 0 else ""
    if upstream:
        ab = run_git(repo, ["rev-list", "--left-right", "--count", f"HEAD...{upstream}"])
        if ab.returncode or not re.fullmatch(r"\d+\s+\d+", ab.stdout.strip()):
            return {"ok": False, "error": "Cannot verify upstream commit counts"}
        if ab.returncode == 0:
            parts = ab.stdout.strip().split()
            if len(parts) == 2:
                ahead, behind = int(parts[0]), int(parts[1])

    custom_terms = [
        t.strip() for t in local_env.get("CUSTOM_REDACT_TERMS", "").split(",") if len(t.strip()) >= 2
    ]

    return {
        "ok": True,
        "repo": str(repo),
        "platform": platform.system(),
        "branch": branch,
        "remote": remote_url or "(none)",
        "upstream": upstream or "(none)",
        "ahead": ahead,
        "behind": behind,
        "staged": sorted(set(staged)),
        "modified": sorted(set(modified)),
        "untracked": sorted(set(untracked)),
        "hasChanges": bool(staged or modified or untracked),
        "changedCodeSkills": detect_changed_skills_with_code(repo),
        "localSecretsLoaded": DEFAULT_SECRETS_FILE.is_file(),
        "customRedactTermCount": len(custom_terms),
    }


def list_files_for_audit(repo: Path, scan_all: bool) -> list[Path]:
    if scan_all:
        res = run_git(repo, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"])
        if res.returncode != 0:
            raise RuntimeError(f"git ls-files failed in {repo}: {(res.stderr or '').strip()}")
        rels = [p for p in res.stdout.split("\x00") if p]
    else:
        ok, entries = parse_porcelain_z(repo)
        if not ok:
            raise RuntimeError(f"git status failed in {repo}")
        rels = []
        for xy, rel in entries:
            if "D" in xy and xy != "??":
                continue
            rels.append(rel)
        rels.extend(list_unpushed_changed_rels(repo))
    paths: list[Path] = []
    for rel in sorted(set(rels)):
        full = repo / rel
        if full.is_symlink() or full.is_file():
            paths.append(full)
    return paths


def check_filename_allowed(rel_posix: str) -> bool:
    for allow in ALLOWED_FILENAME_EXCEPTIONS:
        if allow.search(rel_posix):
            return True
    for forbid in FORBIDDEN_FILENAME_PATTERNS:
        if forbid.search(rel_posix):
            return False
    return True


def audit_skills_structure(repo: Path) -> list[str]:
    """Validate SKILL.md frontmatter and skill.manifest.json integrity across skills/*."""
    errors: list[str] = []
    skills_root = repo / "skills"
    if not skills_root.is_dir():
        return errors

    for skill_dir in sorted(skills_root.iterdir()):
        if not skill_dir.is_dir() or skill_dir.name.startswith("."):
            continue
        expected_name = skill_dir.name
        main_md = skill_dir / "SKILL.md"
        if not main_md.is_file():
            errors.append(f"[frontmatter] skills/{expected_name}/ is missing SKILL.md")
            continue

        # Validate SKILL.md and any agent overrides
        candidates = [main_md]
        agents_dir = skill_dir / "agents"
        if agents_dir.is_dir():
            for agent_sub in sorted(agents_dir.iterdir()):
                override_md = agent_sub / "SKILL.md"
                if override_md.is_file():
                    candidates.append(override_md)

        for md_path in candidates:
            rel = md_path.relative_to(repo).as_posix()
            fm = parse_frontmatter(md_path.read_text(encoding="utf-8", errors="replace"))
            if fm is None:
                errors.append(f"[frontmatter] {rel}: missing valid YAML frontmatter (--- ... ---)")
                continue
            fm_name = fm.get("name", "").strip()
            fm_desc = fm.get("description", "").strip()
            if fm_name != expected_name:
                errors.append(
                    f"[frontmatter] {rel}: frontmatter name '{fm_name}' must match folder '{expected_name}'"
                )
            if not fm_desc:
                errors.append(f"[frontmatter] {rel}: frontmatter description must be non-empty")

        # Validate skill.manifest.json
        manifest_path = skill_dir / "skill.manifest.json"
        if not manifest_path.is_file():
            errors.append(f"[manifest] skills/{expected_name}/skill.manifest.json is missing")
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"[manifest] skills/{expected_name}/skill.manifest.json invalid JSON: {exc}")
            continue

        if manifest.get("name") != expected_name:
            errors.append(
                f"[manifest] skills/{expected_name}/skill.manifest.json: name must match '{expected_name}'"
            )
        if not str(manifest.get("repository", "")).startswith("https://"):
            errors.append(
                f"[manifest] skills/{expected_name}/skill.manifest.json: missing https repository URL"
            )
        tpl = manifest.get("localSecretsTemplate")
        tgt = manifest.get("localSecretsTarget")
        if tpl and not (skill_dir / tpl).is_file():
            errors.append(
                f"[manifest] skills/{expected_name}/skill.manifest.json: localSecretsTemplate '{tpl}' not found"
            )
        if tgt:
            tgt_str = str(tgt).strip()
            tgt_path = Path(tgt_str)
            if not is_tilde_path(tgt_str) and not tgt_path.is_absolute():
                errors.append(
                    f"[manifest] skills/{expected_name}: localSecretsTarget '{tgt}' must be an absolute or '~/' path OUTSIDE the Git repo"
                )
            else:
                if is_tilde_path(tgt_str):
                    if tgt_str == "~":
                        resolved_tgt = Path.home().resolve()
                    else:
                        resolved_tgt = (Path.home() / Path(tgt_str[2:].replace("\\", "/"))).resolve()
                else:
                    resolved_tgt = tgt_path.resolve()
                try:
                    resolved_tgt.relative_to(repo.resolve())
                    errors.append(
                        f"[manifest] skills/{expected_name}: localSecretsTarget '{tgt}' must live OUTSIDE the Git repo"
                    )
                except ValueError:
                    pass

    return errors


def check_cross_agent_override_drift(repo: Path, changed_files: list[Path]) -> list[str]:
    """Warn when editing a shared SKILL.md/reference or one agent override without touching its counterpart."""
    warnings: list[str] = []
    changed_rels = {p.relative_to(repo).as_posix() for p in changed_files}

    for rel in sorted(changed_rels):
        parts = Path(rel).parts
        if len(parts) < 3 or parts[0] != "skills":
            continue
        skill_name = parts[1]
        skill_dir = repo / "skills" / skill_name
        agents_dir = skill_dir / "agents"
        if not agents_dir.is_dir():
            continue

        # Case 1: Edited shared skills/<skill>/SKILL.md or skills/<skill>/references/<sub...>
        if parts[2] == "SKILL.md" or parts[2] == "references":
            sub_rel = Path(*parts[2:]).as_posix()
            for agent_sub in sorted(agents_dir.iterdir()):
                if not agent_sub.is_dir():
                    continue
                counterpart = agent_sub / sub_rel
                if counterpart.is_file():
                    cp_rel = counterpart.relative_to(repo).as_posix()
                    if cp_rel not in changed_rels:
                        warnings.append(
                            f"[cross-agent-sync] {rel} changed, but counterpart override {cp_rel} was not modified — verify if both agents need this fix"
                        )

        # Case 2: Edited skills/<skill>/agents/<agent>/(SKILL.md|references/...|README.md)
        elif parts[2] == "agents" and len(parts) >= 5 and parts[4] in ("SKILL.md", "references", "README.md"):
            edited_agent = parts[3]
            sub_rel = Path(*parts[4:]).as_posix()
            # Check shared base (skip README.md because skill root README serves a broader overview role)
            if parts[4] != "README.md":
                shared_counterpart = skill_dir / sub_rel
                if shared_counterpart.is_file():
                    shared_rel = shared_counterpart.relative_to(repo).as_posix()
                    if shared_rel not in changed_rels:
                        warnings.append(
                            f"[cross-agent-sync] {rel} changed, but shared counterpart {shared_rel} was not modified — verify if other agents need this fix"
                        )
            # Check sibling agent overrides
            for agent_sub in sorted(agents_dir.iterdir()):
                if not agent_sub.is_dir() or agent_sub.name == edited_agent:
                    continue
                sibling = agent_sub / sub_rel
                if sibling.is_file():
                    sib_rel = sibling.relative_to(repo).as_posix()
                    if sib_rel not in changed_rels:
                        warnings.append(
                            f"[cross-agent-sync] {rel} changed, but sibling override {sib_rel} was not modified — verify if both agents need this fix"
                        )
    return sorted(set(warnings))


def check_portability_warnings(rel: str, text: str) -> list[str]:
    """Check shared SKILL.md for single-agent leaks and shared scripts for unguarded single-OS calls."""
    warnings: list[str] = []
    parts = Path(rel).parts
    if len(parts) < 3 or parts[0] != "skills":
        return warnings
    skill_name = parts[1]

    # 1. Shared SKILL.md (not inside agents/<agent>/) should avoid single-agent-only tool/path hardcoding
    # and must never directly link into a single-client agents/<agent>/ directory.
    if parts[2] == "SKILL.md":
        for line_no, line in enumerate(text.splitlines(), start=1):
            if "audit:ignore" in line:
                continue
            m = SHARED_SINGLE_AGENT_LINK_RE.search(line)
            if m:
                warnings.append(
                    f"[cross-agent-leak] {rel}:{line_no}: shared SKILL.md links directly to single-agent dir 'agents/{m.group(1)}/' (extract shared contract to references/ instead)"
                )
            if skill_name != "sync-skills":
                for label, pat in SHARED_SKILL_AGENT_SPECIFIC_PATTERNS:
                    if pat.search(line):
                        warnings.append(
                            f"[cross-agent-leak] {rel}:{line_no}: shared SKILL.md mentions {label} (move agent-specific wording into agents/<agent>/ or generalize)"
                        )

    # 1b. Shared references/*.md linking into agents/<client>/ should cover both primary clients symmetrically.
    if parts[2] == "references" and Path(rel).suffix.lower() == ".md":
        linked_agents: set[str] = set()
        first_link_line = 0
        for line_no, line in enumerate(text.splitlines(), start=1):
            if "audit:ignore" in line:
                continue
            for m in SHARED_SINGLE_AGENT_LINK_RE.finditer(line):
                linked_agents.add(m.group(1))
                if not first_link_line:
                    first_link_line = line_no
        if linked_agents and not {"antigravity", "codex"}.issubset(linked_agents):
            missing = sorted({"antigravity", "codex"} - linked_agents)
            warnings.append(
                f"[cross-agent-leak] {rel}:{first_link_line}: shared reference links only to agents/{', '.join(sorted(linked_agents))}/ without counterpart agents/{', '.join(missing)}/"
            )

    # 2. Shared production scripts (exclude tests) should guard single-OS commands with platform checks
    if (
        parts[2] == "scripts"
        and len(parts) >= 4
        and Path(rel).suffix.lower() in {".py", ".mjs", ".js"}
        and ".test." not in Path(rel).name
        and not Path(rel).name.startswith("test_")
        and Path(rel).name != "selftest.py"
    ):
        has_os_guard = bool(OS_BRANCH_GUARD_RE.search(text))
        if not has_os_guard:
            for line_no, line in enumerate(text.splitlines(), start=1):
                if "audit:ignore" in line or line.lstrip().startswith(("#", "//")):
                    continue
                for label, pat in SINGLE_OS_SCRIPT_PATTERNS:
                    if pat.search(line):
                        warnings.append(
                            f"[cross-os] {rel}:{line_no}: {label} used without OS platform check (guard with process.platform / platform.system() for Win+Mac)"
                        )
    return warnings


def scan_text_for_privacy(
    display_loc: str,
    text: str,
    allowed_emails: set[str],
    custom_terms: list[str],
) -> list[str]:
    """Scan decoded text lines for secrets, hardcoded local paths, personal emails, real ASINs, and custom terms."""
    errors: list[str] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if "audit:ignore" in line:
            continue

        for label, pat in SECRET_PATTERNS:
            if pat.search(line):
                errors.append(f"[secret] {display_loc}:{line_no}: matched {label}")

        for m in MAC_USER_PATH_RE.finditer(line):
            user = m.group(1).lower()
            if user not in PLACEHOLDER_USERS:
                errors.append(
                    f"[local-path] {display_loc}:{line_no}: hardcoded macOS user path (/Users/{m.group(1)}/)"
                )

        for m in LINUX_USER_PATH_RE.finditer(line):
            user = m.group(1).lower()
            if user not in PLACEHOLDER_USERS:
                errors.append(
                    f"[local-path] {display_loc}:{line_no}: hardcoded Linux user path (/home/{m.group(1)}/)"
                )

        for m in WIN_USER_PATH_RE.finditer(line):
            user = m.group(1).lower()
            if user not in PLACEHOLDER_USERS:
                errors.append(
                    f"[local-path] {display_loc}:{line_no}: hardcoded Windows user path (Users\\{m.group(1)})"
                )

        for m in EMAIL_RE.finditer(line):
            email = m.group(0).lower()
            domain = m.group(1).lower()
            if email.startswith("git@"):
                continue
            if domain not in SAFE_EMAIL_DOMAINS and email not in allowed_emails:
                errors.append(f"[email] {display_loc}:{line_no}: possible personal email detected")

        for m in ASIN_RE.finditer(line):
            asin = m.group(1)
            if not is_synthetic_asin(asin):
                errors.append(
                    f"[business-data] {display_loc}:{line_no}: possible real Amazon ASIN detected (use synthetic placeholder like B0EXAMPLE1)"
                )

        lower_line = line.lower()
        for term in custom_terms:
            if term.lower() in lower_line:
                errors.append(
                    f"[custom-redact] {display_loc}:{line_no}: matched a custom redacted term from local config"
                )
    return errors


def audit_unpushed_commit_history(
    repo: Path,
    allowed_emails: set[str],
    custom_terms: list[str],
    scanned_blobs: set[tuple[str, bytes]],
) -> list[str]:
    """Scan blobs introduced in unpushed commits that differ from or were deleted in the working tree."""
    errors: list[str] = []
    for sha in list_unpushed_commits(repo):
        short_sha = sha[:7]
        msg = run_git(repo, ["show", "-s", "--format=%B", sha])
        if msg.returncode:
            raise RuntimeError("Cannot inspect commit message")
        errors.extend(scan_text_for_privacy(f"commit {short_sha} message", msg.stdout, allowed_emails, custom_terms))
        for status, rel in list_commit_changed_entries(repo, sha):
            if status.startswith("D"):
                continue
            rel_posix = Path(rel).as_posix()
            if not check_filename_allowed(rel_posix):
                if (rel_posix, b"__forbidden__") not in scanned_blobs:
                    errors.append(
                        f"[forbidden-file] commit {short_sha} {rel_posix}: file pattern is blocked for public repo (rewrite unpushed history)"
                    )
                continue
            blob_res = run_git_bytes(repo, ["show", f"{sha}:{rel_posix}"])
            if blob_res.returncode != 0:
                raise RuntimeError(f"Cannot read {short_sha} blob")
            raw = blob_res.stdout
            digest = hashlib.sha256(raw).digest()
            if (rel_posix, digest) in scanned_blobs:
                continue
            scanned_blobs.add((rel_posix, digest))
            text = decode_text_bytes(raw)
            if text is None:
                continue
            errors.extend(
                scan_text_for_privacy(f"commit {short_sha} {rel_posix}", text, allowed_emails, custom_terms)
            )
    return errors


def run_audit(repo: Path, local_env: dict[str, str], scan_all: bool = False) -> dict[str, Any]:
    if not (repo / ".git").exists():
        return {
            "ok": False,
            "scannedFiles": 0,
            "scope": "all" if scan_all else "changed",
            "errors": [f"[repo] Not a git repository: {repo}"],
            "warnings": [],
        }

    errors: list[str] = []
    warnings: list[str] = []

    errors.extend(audit_skills_structure(repo))

    try:
        files = list_files_for_audit(repo, scan_all=scan_all)
    except RuntimeError as exc:
        return {
            "ok": False,
            "scannedFiles": 0,
            "scope": "all" if scan_all else "changed",
            "errors": [f"[repo] {exc}"],
            "warnings": [],
        }

    if not scan_all:
        warnings.extend(check_cross_agent_override_drift(repo, files))
    allowed_emails = {
        e.strip().lower() for e in local_env.get("ALLOWED_EMAILS", "").split(",") if e.strip()
    }
    custom_terms = [
        t.strip()
        for t in local_env.get("CUSTOM_REDACT_TERMS", "").split(",")
        if len(t.strip()) >= 2
    ]

    scanned_blobs: set[tuple[str, bytes]] = set()
    for file_path in files:
        rel = file_path.relative_to(repo).as_posix()
        if not check_filename_allowed(rel):
            scanned_blobs.add((rel, b"__forbidden__"))
            errors.append(f"[forbidden-file] {rel}: file pattern is blocked for public repo")
            continue

        try:
            raw = os.fsencode(os.readlink(file_path)) if file_path.is_symlink() else file_path.read_bytes()
        except OSError:
            errors.append(f"Cannot read {rel}")
            continue
        scanned_blobs.add((rel, hashlib.sha256(raw).digest()))
        text = decode_text_bytes(raw)
        if text is None:
            continue

        if (b"\r\n" in raw or "\r\n" in text) and file_path.suffix.lower() not in CRLF_ALLOWED_SUFFIXES:
            warnings.append(f"[line-ending] {rel}: contains CRLF (expected LF)")

        warnings.extend(check_portability_warnings(rel, text))
        errors.extend(scan_text_for_privacy(rel, text, allowed_emails, custom_terms))

    try:
        errors.extend(audit_unpushed_commit_history(repo, allowed_emails, custom_terms, scanned_blobs))
    except RuntimeError as exc:
        errors.append(str(exc))

    return {
        "ok": len(errors) == 0,
        "scannedFiles": len(files),
        "scope": "all" if scan_all else "changed",
        "errors": errors,
        "warnings": warnings,
    }


def cmd_doctor(repo: Path, local_env: dict[str, str], as_json: bool) -> int:
    res = run_doctor(repo, local_env)
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Repo:        {res['repo']}")
        print(f"Platform:    {res['platform']}")
        print(
            f"Antigravity: skills={'OK' if res['antigravity']['skillsMounted'] else 'MISSING'}, "
            f"globalRule={res['antigravity']['globalRule']}"
        )
        if res["codex"]["installed"]:
            print(
                f"Codex:       skills={'OK' if res['codex']['syncSkillMounted'] else 'MISSING'}, "
                f"globalRule={res['codex']['globalRule']}"
            )
        else:
            print("Codex:       not installed (skipped)")
        if res["claude"]["installed"]:
            print(f"Claude Code: skills={'OK' if res['claude']['syncSkillMounted'] else 'MISSING'}")
        else:
            print("Claude Code: not installed (skipped)")
        print(
            f"Secrets:     {'loaded' if res['localSecrets']['exists'] else 'not configured'} "
            f"(custom redact terms: {res['localSecrets']['customRedactTermCount']})"
        )
        if res["issues"]:
            print(f"\nMissing / Outdated ({len(res['issues'])}):")
            for item in res["issues"]:
                print(f"  ACTION {item}")
            print(f"Fix command: {res['fixCommand']}")
        else:
            print("\nDoctor PASSED. Global rules and agent mounts are ready.")
        if res["notices"]:
            print("\nNotices:")
            for n in res["notices"]:
                print(f"  NOTE   {n}")
    return 0 if res["ok"] else 1


def cmd_status(repo: Path, local_env: dict[str, str], as_json: bool) -> int:
    info = get_status_info(repo, local_env)
    if as_json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0 if info.get("ok") else 1

    if not info.get("ok"):
        print(f"ERROR: {info['error']}", file=sys.stderr)
        return 1

    print(f"Repo:     {info['repo']}")
    print(f"Platform: {info['platform']}")
    print(f"Branch:   {info['branch']} (ahead {info['ahead']}, behind {info['behind']})")
    print(f"Remote:   {info['remote']}")
    print(
        f"Secrets:  {'loaded' if info['localSecretsLoaded'] else 'not configured'} "
        f"(custom redact terms: {info['customRedactTermCount']})"
    )
    if info["changedCodeSkills"]:
        print(f"TestGate: will run tests for {', '.join(info['changedCodeSkills'])}")
    if not info["hasChanges"]:
        print("Changes:  clean")
    else:
        if info["staged"]:
            print("Staged:")
            for p in info["staged"]:
                print(f"  + {p}")
        if info["modified"]:
            print("Modified:")
            for p in info["modified"]:
                print(f"  M {p}")
        if info["untracked"]:
            print("Untracked:")
            for p in info["untracked"]:
                print(f"  ? {p}")
    return 0


def cmd_test(repo: Path, run_all: bool, skill: str | None, as_json: bool) -> int:
    skill_list = [s.strip() for s in skill.split(",") if s.strip()] if skill else None
    if skill is not None and (not skill_list or run_all or any(not x.strip() for x in skill.split(","))):
        print(json.dumps({"ok": False, "error": "Use --all or a nonempty --skill list"}))
        return 2
    res = run_skill_tests(repo, skill_names=skill_list, run_all=run_all)
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        if not res["results"]:
            print("No matching skill tests to run.")
        else:
            for item in res["results"]:
                tag = "PASS" if item["ok"] else "FAIL"
                print(f"  {tag}  {item['skill']} ({item['runner']}): {item['summary']}")
                if not item["ok"] and item.get("details"):
                    for dline in item["details"].splitlines():
                        print(f"        {dline}")
            print("Tests PASSED." if res["ok"] else "Tests FAILED.")
    return 0 if res["ok"] else 1


def gate_snapshot(repo: Path) -> str | None:
    """Fingerprint the actual inputs, including unstaged changes and untracked files."""
    if not (repo / ".git").exists():
        return None
    digest = hashlib.sha256()
    try:
        upstream = run_git_bytes(repo, ["rev-parse", "--verify", "@{u}"])
        if upstream.returncode:
            # Include remote ref changes when no upstream is configured.
            refs = run_git_bytes(repo, ["for-each-ref", "--format=%(refname) %(objectname)", "refs/remotes"])
            if refs.returncode:
                return None
            digest.update(b"no-upstream\0" + refs.stdout)
        else:
            digest.update(upstream.stdout)
        for args in (["rev-parse", "HEAD"], ["ls-files", "--stage", "-z"],
                     ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]):
            response = run_git_bytes(repo, args)
            if response.returncode:
                return None
            digest.update(response.stdout)
        for name in response.stdout.split(b"\0"):
            if not name:
                continue
            file = repo / os.fsdecode(name)
            if file.is_symlink():
                digest.update(b"link" + hashlib.sha256(os.fsencode(os.readlink(file))).digest())
            elif not file.exists():
                digest.update(b"deleted")
            elif file.is_file():
                digest.update(b"file" + hashlib.sha256(file.read_bytes()).digest())
            else:
                return None
        digest.update(Path(__file__).read_bytes())
        digest.update(str((sys.version, sys.executable, platform.platform())).encode())
        for executable in (find_python_for_tests(), find_node_for_tests()):
            if executable:
                stat = Path(executable).stat()
                digest.update(str((executable, stat.st_size, stat.st_mtime_ns)).encode())
        for name in ("PATH", "PYTHONPATH", "NODE_OPTIONS", "VIRTUAL_ENV"):
            digest.update(repr((name, os.environ.get(name))).encode())
        return digest.hexdigest()
    except OSError:
        return None


def gate_file(repo):
    location = run_git(repo, ["rev-parse", "--absolute-git-dir"])
    if location.returncode:
        raise OSError("Missing Git directory")
    return Path(location.stdout.strip()) / "sync-skills-test.json"


def record_gate(repo: Path, snapshot: str) -> None:
    # Store no file contents or environment values. Atomic replacement avoids partial receipts.
    try:
        target = gate_file(repo)
        with tempfile.NamedTemporaryFile(dir=target.parent, mode="w", delete=False) as temp:
            json.dump({"digest": snapshot, "time": time.time()}, temp)
        os.replace(temp.name, target)
    except OSError:
        return


def consume_gate(repo: Path, snapshot: str | None) -> bool:
    if not snapshot:
        return False
    try:
        receipt = gate_file(repo)
        data = json.loads(receipt.read_text(encoding="utf-8"))
        receipt.unlink()
        return data["digest"] == snapshot and 0 <= time.time() - data["time"] < 600
    except (OSError, ValueError, KeyError, TypeError):
        return False


def cmd_audit(
    repo: Path, local_env: dict[str, str], scan_all: bool, with_tests: bool, as_json: bool, test_base: str | None = None
) -> int:
    start = time.monotonic()
    # A full local run covers the normal push gate too. A custom diff base
    # may omit changes that the normal gate would test.
    snapshot = gate_snapshot(repo) if with_tests and test_base is None else None
    if snapshot:
        consume_gate(repo, snapshot)
    res = run_audit(repo, local_env, scan_all=scan_all)
    audited = time.monotonic()
    test_res = None
    if with_tests:
        test_res = run_skill_tests(repo, run_all=scan_all and test_base is None, base=test_base)
        res["tests"] = test_res
        if not test_res["ok"]:
            res["ok"] = False

    if res["ok"] and snapshot and snapshot == gate_snapshot(repo):
        record_gate(repo, snapshot)
    res["seconds"] = {"audit": round(audited-start, 3), "tests": round(time.monotonic()-audited, 3)}
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"Audit {audited-start:.2f}s | tests {time.monotonic()-audited:.2f}s")
        print(f"Audit scope: {res['scope']} ({res['scannedFiles']} file(s) scanned)")
        if res["warnings"]:
            print(f"Warnings ({len(res['warnings'])}):")
            for w in res["warnings"]:
                print(f"  WARN  {w}")
        if res["errors"]:
            print(f"Errors ({len(res['errors'])}):")
            for e in res["errors"]:
                print(f"  BLOCK {e}")
        if test_res is not None:
            if test_res["results"]:
                print("Test gate:")
                for item in test_res["results"]:
                    tag = "PASS" if item["ok"] else "FAIL"
                    print(f"  {tag}  {item['skill']} ({item['runner']}): {item['summary']}")
                    if not item["ok"] and item.get("details"):
                        for dline in item["details"].splitlines():
                            print(f"        {dline}")
            else:
                print("Test gate: no code-bearing skill changes detected.")
        if res["ok"]:
            print("Audit PASSED. No blocking issues detected.")
        else:
            print("Audit FAILED. Resolve blocking errors before committing/pushing.")
    return 0 if res["ok"] else 1


def preflight(repo: Path) -> int:
    status = run_git(repo, ["status", "--porcelain"])
    if status.returncode or status.stdout.strip():
        print("Working tree unavailable or dirty. Preserve local edits before syncing.", file=sys.stderr)
        return 1
    fetch = run_git_network(repo, ["fetch"])
    if fetch.returncode:
        print(fetch.stderr, file=sys.stderr)
        return 1
    counts = run_git(repo, ["rev-list", "--left-right", "--count", "HEAD...@{u}"])
    if counts.returncode:
        print("Cannot verify upstream tracking branch.", file=sys.stderr)
        return 1
    ahead, behind = map(int, counts.stdout.split())
    print(f"ahead={ahead} behind={behind}")
    if behind:
        print("Branches diverged." if ahead else "Fast-forward with pull before editing.")
    return int(behind > 0)


def cmd_pull(repo: Path, refresh_setup: bool, user_mode: bool) -> int:
    remote_res = run_git(repo, ["remote", "get-url", "origin"])
    if remote_res.returncode != 0 or not remote_res.stdout.strip():
        print("ERROR: No 'origin' remote configured yet.", file=sys.stderr)
        return 1

    old_head = run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()
    print(f"Pulling latest updates in {repo} (local secret files outside Git are NEVER overwritten) ...")
    status = run_git(repo, ["status", "--porcelain"])
    if status.returncode or status.stdout.strip():
        print("Cannot pull over local edits.", file=sys.stderr)
        return 1
    pull_res = run_git_network(repo, ["pull", "--ff-only"])
    if pull_res.stdout.strip():
        print(pull_res.stdout.strip())
    if pull_res.stderr.strip():
        print(pull_res.stderr.strip(), file=sys.stderr)
    if pull_res.returncode != 0:
        print(
            "ERROR: git pull --ff-only failed. Resolve conflicts manually before pushing.",
            file=sys.stderr,
        )
        return pull_res.returncode

    new_head = run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()
    if old_head and new_head and old_head != new_head:
        diff_res = run_git(repo, ["diff", "--name-only", f"{old_head}..{new_head}"])
        changed_templates = [
            ln.strip()
            for ln in diff_res.stdout.splitlines()
            if "/templates/" in ln.strip()
        ]
        if changed_templates:
            print("\nNOTE: The following config template(s) changed in this pull:")
            for tpl in changed_templates:
                print(f"  - {tpl}")
            print(
                "Your existing local secret files (~/.config/agent-secrets/**, ~/.web-access/**) were NOT overwritten. "
                "Review the templates above if new fields were added."
            )

    print(f"Git pull complete: {old_head} -> {new_head}")
    if refresh_setup:
        cmd = [sys.executable, str(repo / "setup.py"), "--refresh-installed"]
        if user_mode:
            cmd.append("--no-rules")
        print("Refreshing local agent mounts via setup.py ...")
        try:
            rc = subprocess.run(cmd, env={**os.environ, "PYTHONUTF8": "1"}).returncode
        except OSError as exc:
            print(exc, file=sys.stderr)
            rc = 1
        if rc:
            print(f"Partial completion: Git pull succeeded, mount refresh failed. "
                  f"Fix the error and retry {subprocess.list2cmdline(cmd)}", file=sys.stderr)
            return rc
        print("Mount refresh complete.")
    else:
        print("Mount refresh not requested.")
    return 0


def ci_helpers():
    return runpy.run_path(str(Path(__file__).resolve().with_name("ci_monitor.py")))


def start_ci_monitor(repo: Path, remote: str, sha: str, branch: str) -> bool:
    match = re.fullmatch(r"(?:https://github[.]com/|git@github[.]com:)([\w.-]+/[\w.-]+)", remote)
    if not match:
        print("CI monitor unavailable for this remote.")
        return False
    slug = match[1].removesuffix(".git")
    print(f"GitHub Actions: https://github.com/{slug}/actions")
    gh = find_gh_cli()
    if not gh:
        print("Background CI unavailable: gh not installed.")
        return False
    git_dir = run_git(repo, ["rev-parse", "--absolute-git-dir"])
    if git_dir.returncode or not re.fullmatch("[a-f0-9]{40}", sha):
        print("Background CI unavailable: missing Git metadata.")
        return False
    path = Path(git_dir.stdout.strip()) / f"sync-ci-{sha}.json"
    worker = Path(__file__).resolve().with_name("ci_monitor.py")
    options = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == "nt" else {"start_new_session": True})
    try:
        if not worker.is_file():
            raise FileNotFoundError(worker.name)
        subprocess.Popen([sys.executable, str(worker), gh, slug, sha, str(path), branch],
                         cwd=repo, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **options)
        print(f"Background CI started for {sha[:8]}. Status: {path}")
        return True
    except OSError as exc:
        print(f"Push succeeded. Could not start CI monitor: {exc}")
        return False


def cmd_commit_push(
    repo: Path, local_env: dict[str, str], message: str, no_push: bool, skip_tests: bool,
    wait_ci: bool = False,
) -> int:
    start = time.monotonic()
    snapshot = gate_snapshot(repo)
    audit_res = run_audit(repo, local_env, scan_all=False)
    audited = time.monotonic()
    print(f"Privacy audit {audited-start:.2f}s")
    if audit_res["warnings"]:
        print(f"Pre-commit audit warnings ({len(audit_res['warnings'])}):")
        for w in audit_res["warnings"]:
            print(f"  WARN  {w}")
    if not audit_res["ok"]:
        print("ERROR: Pre-commit audit failed. Aborting commit/push.", file=sys.stderr)
        for e in audit_res["errors"]:
            print(f"  BLOCK {e}", file=sys.stderr)
        return 1

    if not skip_tests and consume_gate(repo, snapshot):
        print("Reused successful local tests for this exact checkout.")
    elif not skip_tests:
        test_res = run_skill_tests(repo, run_all=False)
        if test_res["results"]:
            print("Pre-commit test gate:")
            for item in test_res["results"]:
                tag = "PASS" if item["ok"] else "FAIL"
                print(f"  {tag}  {item['skill']} ({item['runner']}): {item['summary']}")
                if not item["ok"] and item.get("details"):
                    for dline in item["details"].splitlines():
                        print(f"        {dline}")
        if not test_res["ok"]:
            print("ERROR: Skill unit tests failed. Aborting commit/push.", file=sys.stderr)
            return 1

    print(f"Test gate {time.monotonic()-audited:.2f}s")
    if not snapshot or snapshot != gate_snapshot(repo):
        print("Checkout changed during verification. Run the audit again.", file=sys.stderr)
        return 1
    status = get_status_info(repo, local_env)
    if not status.get("ok"):
        print(f"ERROR: {status['error']}", file=sys.stderr)
        return 1

    if status["branch"] == "HEAD":
        print("ERROR: Repository is in detached HEAD state. Check out a branch before commit-push.", file=sys.stderr)
        return 1

    allowed = {x.strip().lower() for x in local_env.get("ALLOWED_EMAILS", "").split(",") if x.strip()}
    terms = [x.strip() for x in local_env.get("CUSTOM_REDACT_TERMS", "").split(",") if len(x.strip()) >= 2]
    if status["hasChanges"]:
        if scan_text_for_privacy("commit message", message, allowed, terms):
            print("Commit message failed privacy review.", file=sys.stderr)
            return 1
        add_res = run_git(repo, ["add", "-A"])
        if add_res.returncode != 0:
            print(add_res.stderr, file=sys.stderr)
            return add_res.returncode

        staged_tree = run_git(repo, ["write-tree"], check=True).stdout.strip()
        commit_res = run_git(repo, ["commit", "-m", message])
        if commit_res.stdout.strip():
            print(commit_res.stdout.strip())
        if commit_res.returncode != 0:
            print(commit_res.stderr, file=sys.stderr)
            return commit_res.returncode
        try:
            issues = audit_unpushed_commit_history(repo, allowed, terms, set())
        except RuntimeError as exc:
            issues = [str(exc)]
        if issues or staged_tree != run_git(repo, ["rev-parse", "HEAD^{tree}"]).stdout.strip():
            print("Local commit retained. Actual commit changed or failed privacy checks. Push blocked.", file=sys.stderr)
            return 1
    else:
        if status["upstream"] != "(none)" and status["ahead"] == 0:
            print("No local changes or unpushed commits to push.")
            return 0
        print("No local file changes to commit.")

    local_sha = run_git(repo, ["rev-parse", "HEAD"], check=True).stdout.strip()
    print(f"Local commit ready: {local_sha}")
    if no_push:
        print("Push and CI not requested.")
        return 0

    remote = tracked_remote(repo)
    remote_res = run_git(repo, ["remote", "get-url", "--push", "--all", remote])
    if remote_res.returncode != 0 or not remote_res.stdout.strip():
        print("Local commit retained. No destination remote, push and CI not started.", file=sys.stderr)
        return 1

    fetch_url = run_git(repo, ["remote", "get-url", remote])
    configured = run_git(repo, ["config", "--get", f"branch.{status['branch']}.pushRemote"])
    if configured.returncode == 1:
        configured = run_git(repo, ["config", "--get", "remote.pushDefault"])
    if (fetch_url.returncode or fetch_url.stdout.strip() != remote_res.stdout.strip()
            or len(remote_res.stdout.splitlines()) != 1 or configured.returncode not in (0, 1)
            or (not configured.returncode and configured.stdout.strip() != remote)):
        print("Local commit retained. Conflicting fetch/push destinations. Verify remote settings.", file=sys.stderr)
        return 1
    upstream_res = run_git(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
    if upstream_res.returncode == 0 and upstream_res.stdout.strip():
        if preflight(repo):
            print("Local commit retained. Push blocked by preflight, CI not started.", file=sys.stderr)
            return 1
        target = run_git(repo, ["for-each-ref", "--format=%(upstream:remoteref)", "refs/heads/" + status["branch"]]).stdout.strip()
        if not target.startswith("refs/heads/"):
            print("Cannot verify destination branch", file=sys.stderr)
            return 1
        push_args = ["push", remote, f"{local_sha}:{target}"]
    else:
        branch = run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip() or "main"
        target = "refs/heads/" + branch
        push_args = ["push", "-u", "origin", f"{branch}:{target}"]

    sha = run_git(repo, ["rev-parse", "HEAD"], check=True).stdout.strip()
    if sha != local_sha:
        print("HEAD changed. Run the audit again.", file=sys.stderr)
        return 1
    print(f"Push destination: {remote} {target}")
    # Fetch may have changed the history no longer reachable at the destination.
    try:
        history_errors = audit_unpushed_commit_history(repo, allowed, terms, set())
    except RuntimeError as exc:
        history_errors = [str(exc)]
    if history_errors:
        print("Local commit retained. Destination history failed privacy review.", file=sys.stderr)
        return 1
    changes = list_unpushed_changed_rels(repo)
    uploading = time.monotonic()
    push_res = run_git_network(repo, push_args)
    print(f"Git push {time.monotonic()-uploading:.2f}s | total {time.monotonic()-start:.2f}s")
    if push_res.stdout.strip():
        print(push_res.stdout.strip())
    if push_res.stderr.strip():
        print(push_res.stderr.strip())
    if push_res.returncode:
        print("Local commit retained. Push unconfirmed, CI not started. Check upstream before retrying.", file=sys.stderr)
        return push_res.returncode
    upstream = run_git(repo, ["rev-parse", "@{u}"])
    if upstream.returncode or upstream.stdout.strip() != sha:
        print("Git push returned success but upstream SHA is unverified. CI not started.", file=sys.stderr)
        return 1
    print(f"Confirmed upstream {sha}")
    ci_helpers()["inbox"]("remind")
    if changes and not files_need_ci_watch(changes):
        print("CI watch skipped (root README only).")
        return 0
    if wait_ci:
        return cmd_watch_ci(repo, sha, True, False, wait_until_complete=True)
    if not start_ci_monitor(repo, remote_res.stdout.strip(), sha, target.removeprefix("refs/heads/")):
        print("Push confirmed, CI unverified. Check Actions or run watch-ci --force --commit " + sha, file=sys.stderr)
        return 2
    print("CI pending. Local monitor will notify on completion. No further polling needed.")
    return 0


def list_ci_watch_changed_files(repo: Path, sha: str, commit_ref: str | None) -> list[str]:
    """Return files changed in the pushed commit range (covering multi-commit pushes when detectable)."""
    if commit_ref is None:
        upstream_res = run_git(repo, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
        upstream = upstream_res.stdout.strip() if upstream_res.returncode == 0 else ""
        if upstream:
            prev_res = run_git(repo, ["rev-parse", "--verify", "-q", f"{upstream}@{{1}}"])
            prev_sha = prev_res.stdout.strip() if prev_res.returncode == 0 else ""
            if prev_sha and prev_sha != sha:
                anc = run_git(repo, ["merge-base", "--is-ancestor", prev_sha, sha])
                if anc.returncode == 0:
                    range_res = run_git(repo, ["diff", "--name-only", "-z", f"{prev_sha}..{sha}"])
                    if range_res.returncode == 0 and range_res.stdout:
                        return [p for p in range_res.stdout.split("\x00") if p]

    changed_res = run_git(repo, ["diff-tree", "--no-commit-id", "--name-only", "-r", "--root", "-m", "-z", sha])
    if changed_res.returncode != 0 or not changed_res.stdout:
        return []
    if "\x00" in changed_res.stdout:
        return [p for p in changed_res.stdout.split("\x00") if p]
    return [ln.strip() for ln in changed_res.stdout.splitlines() if ln.strip()]


def cmd_watch_ci(repo: Path, commit_ref: str | None, force: bool, as_json: bool,
                 wait_until_complete: bool = False) -> int:
    """Watch GitHub Actions cross-platform CI for the latest commit and return failed logs on failure."""
    sha_res = run_git(repo, ["rev-parse", commit_ref or "HEAD"])
    if sha_res.returncode != 0 or not sha_res.stdout.strip():
        print("ERROR: Could not resolve commit SHA.", file=sys.stderr)
        return 1
    sha = sha_res.stdout.strip()
    short_sha = sha[:7]

    remote_url = run_git(repo, ["remote", "get-url", "--push", tracked_remote(repo)]).stdout.strip()
    actions_url = remote_to_actions_url(remote_url)

    # Skip the wait for README-only changes unless --force is given.
    changed_files = list_ci_watch_changed_files(repo, sha, commit_ref)
    if not force and changed_files and not files_need_ci_watch(changed_files):
        payload = {
            "status": "skipped_docs_only",
            "ok": True,
            "commit": short_sha,
            "actionsUrl": actions_url,
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"Only docs changed in {short_sha}; skipping CI watch (pass --force to wait anyway).")
            if actions_url:
                print(f"Actions: {actions_url}")
        return 0

    gh_bin = find_gh_cli()
    if not gh_bin:
        payload = {
            "status": "gh_unavailable",
            "ok": False,
            "commit": short_sha,
            "actionsUrl": actions_url,
            "note": "gh CLI not installed; inspect CI manually at actionsUrl",
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print("gh CLI not found; skipping live CI watch.")
            if actions_url:
                print(f"Check CI manually: {actions_url}")
        return 2

    github = re.fullmatch(r"https://github[.]com/([\w.-]+/[\w.-]+)/actions", actions_url)
    destination = ["--repo", github[1]] if github else []

    def gh_run(args: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [gh_bin, *args, *destination],
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    # Wait up to 25s for GitHub Actions to create the workflow run for this commit
    run_info: dict[str, Any] | None = None
    fatal_gh_error = ""
    last_gh_error = ""
    fatal_auth_markers = (
        "not logged",
        "authentication",
        "gh auth login",
        "http 401",
        "http 403",
        "could not resolve to a repository",
    )
    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            res = gh_run(
                ["run", "list", "--commit", sha, "--workflow", "ci.yml", "--event", "push", "--limit", "1", "--json", "databaseId,url,status,conclusion"],
                timeout=15,
            )
            if res.returncode == 0 and res.stdout.strip():
                items = json.loads(res.stdout)
                last_gh_error = ""
                if not isinstance(items, list) or (items and (not isinstance(items[0], dict)
                        or type(items[0].get("databaseId")) is not int)):
                    raise ValueError("Invalid run list")
                if items:
                    run_info = items[0]
                    break
            elif res.returncode != 0:
                err_msg = (res.stderr or res.stdout or f"gh exited with {res.returncode}").strip()
                last_gh_error = err_msg.splitlines()[-1]
                if any(marker in err_msg.lower() for marker in fatal_auth_markers):
                    fatal_gh_error = last_gh_error
                    break
        except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
            last_gh_error = str(exc)
        time.sleep(2)

    if not run_info:
        if fatal_gh_error or last_gh_error:
            err_detail = fatal_gh_error or last_gh_error
            payload = {
                "status": "gh_error",
                "ok": False,
                "commit": short_sha,
                "actionsUrl": actions_url,
                "error": err_detail,
            }
            if as_json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"ERROR: gh CLI failed to query Actions runs: {err_detail}", file=sys.stderr)
                if actions_url:
                    print(f"Check manually: {actions_url}", file=sys.stderr)
            return 1

        payload = {
            "status": "run_not_found",
            "ok": False,
            "commit": short_sha,
            "actionsUrl": actions_url,
            "note": "No GitHub Actions run appeared within 25s; check actionsUrl manually.",
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"No Actions run detected for {short_sha} within 25s.")
            if actions_url:
                print(f"Check manually: {actions_url}")
        return 2

    run_id = str(run_info["databaseId"])
    run_url = run_info.get("url") or actions_url
    if not as_json:
        print(f"Watching GitHub Actions run {run_id} ({run_url}) ...")

    # Watch with 1 automatic retry if API connection resets mid-stream
    last_watch_error = ""
    for attempt in range(2):
        try:
            wres = subprocess.run(
                [gh_bin, "run", "watch", run_id, "--exit-status", *destination],
                cwd=str(repo),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=None if wait_until_complete else 300,
            )
            if wres.returncode == 0:
                break
            err_text = (wres.stderr or wres.stdout).strip()
            if err_text:
                last_watch_error = err_text.splitlines()[-1]
        except subprocess.TimeoutExpired:
            payload = {
                "status": "timeout",
                "ok": False,
                "commit": short_sha,
                "runId": run_id,
                "url": run_url,
                "error": f"Timed out waiting for CI run {run_id}",
            }
            if as_json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"WARNING: Timed out waiting for CI run {run_id}. Check: {run_url}", file=sys.stderr)
            return 1
        except OSError as exc:
            last_watch_error = str(exc)

        # Re-check actual status in case gh watch dropped due to transient network reset
        try:
            vcheck = gh_run(["run", "view", run_id, "--json", "status,conclusion,url,jobs"], timeout=20)
            if vcheck.returncode == 0 and vcheck.stdout.strip():
                cur = json.loads(vcheck.stdout)
                if isinstance(cur, dict) and cur.get("status") == "completed":
                    break
        except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
            last_watch_error = str(exc)
        if attempt == 0:
            time.sleep(2)

    try:
        final_res = gh_run(["run", "view", run_id, "--json", "status,conclusion,url,jobs,headBranch,headSha,attempt,workflowDatabaseId"], timeout=20)
        if final_res.returncode != 0 or not final_res.stdout.strip():
            err_detail = (final_res.stderr or last_watch_error or "empty response").strip()
            raise RuntimeError(err_detail)
        final = json.loads(final_res.stdout)
        if (not isinstance(final, dict) or not isinstance(final.get("jobs", []), list)
                or any(not isinstance(j, dict) or not isinstance(j.get("name"), str) for j in final.get("jobs", []))):
            raise RuntimeError("Invalid run details")
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError, RuntimeError) as exc:
        payload = {
            "status": "gh_error",
            "ok": False,
            "commit": short_sha,
            "runId": run_id,
            "url": run_url,
            "error": str(exc),
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(
                f"WARNING: Could not fetch final CI status for run {run_id} ({exc}). Check: {run_url}",
                file=sys.stderr,
            )
        return 1

    run_status = final.get("status")
    conclusion = final.get("conclusion")
    jobs = [
        {"name": j.get("name"), "status": j.get("status"), "conclusion": j.get("conclusion")}
        for j in final.get("jobs", [])
    ]
    if run_status != "completed":
        payload = {
            "status": run_status or "unknown",
            "conclusion": conclusion,
            "ok": False,
            "commit": short_sha,
            "runId": run_id,
            "url": final.get("url") or run_url,
            "jobs": jobs,
            "note": f"CI watch interrupted while run is still '{run_status}'.",
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(
                f"WARNING: CI run {run_id} is still '{run_status}' (watch interrupted). Check: {payload['url']}",
                file=sys.stderr,
            )
        return 1

    if final.get("headSha") != sha:
        if as_json:
            print(json.dumps({"status": "sha_unverified", "ok": False, "commit": short_sha, "runId": run_id}))
        else:
            print("CI unverified: missing or mismatched commit SHA.", file=sys.stderr)
        return 1

    required = {"Verify on macos-latest", "Verify on windows-latest"}
    passed = {j["name"] for j in jobs if j["conclusion"] == "success"}
    ok = conclusion == "success" and required <= passed
    failed_log_tail = ""
    slug = re.fullmatch(r"https://github[.]com/([\w.-]+/[\w.-]+)/actions", actions_url)
    if slug and final.get("headSha") == sha and final.get("attempt") and run_id.isdigit():
        ci_helpers()["remember"](slug[1], final.get("headBranch"), sha,
                                 dict(final, databaseId=int(run_id), verifiedChecks=sorted(passed)))
    if not ok and conclusion == "failure":
        try:
            lres = gh_run(["run", "view", run_id, "--log-failed"], timeout=30)
            raw_log = (lres.stdout or lres.stderr or "").strip().splitlines()
            failed_log_tail = "\n".join(raw_log[-80:])
        except (subprocess.TimeoutExpired, OSError) as exc:
            failed_log_tail = f"(could not fetch failed logs: {exc})"

    payload = {
        "status": final.get("status"),
        "conclusion": conclusion,
        "ok": ok,
        "commit": short_sha,
        "runId": run_id,
        "url": final.get("url") or run_url,
        "jobs": jobs,
        "failedLogTail": failed_log_tail,
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for j in jobs:
            if j["conclusion"] == "success":
                mark = "PASS"
            elif j["conclusion"] in ("skipped", "neutral"):
                mark = "SKIP"
            else:
                mark = "FAIL"
            print(f"  {mark}  {j['name']} ({j['conclusion'] or j['status']})")
        if ok:
            print(f"CI PASSED on all platforms ({payload['url']}).")
        elif conclusion in ("skipped", "neutral", "success"):
            print("CI unverified: missing or skipped platform checks", payload["url"])
        else:
            print(f"CI FAILED ({conclusion}): {payload['url']}")
            if failed_log_tail:
                print("\n--- Failed log tail ---")
                print(failed_log_tail)
    return 0 if ok else 1


def main() -> int:
    configure_utf8_output()
    repo_parent = argparse.ArgumentParser(add_help=False)
    repo_parent.add_argument("--repo", default=argparse.SUPPRESS, help="Path to agent-skills repository")

    parser = argparse.ArgumentParser(
        description="Cross-platform agent-skills doctor, test gate, audit, and GitHub sync CLI"
    )
    parser.add_argument("--repo", help="Path to agent-skills repository")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("preflight", parents=[repo_parent], help="Fetch and check before editing")
    p_doctor = sub.add_parser(
        "doctor", parents=[repo_parent], help="Check global rules, agent mounts, setup verify, and secrets"
    )
    p_doctor.add_argument("--json", action="store_true", help="Output JSON")

    p_status = sub.add_parser("status", parents=[repo_parent], help="Show repository status")
    p_status.add_argument("--json", action="store_true", help="Output JSON")

    p_test = sub.add_parser(
        "test", parents=[repo_parent], help="Run bundled unit tests for changed or specified skills"
    )
    p_test.add_argument("--all", action="store_true", help="Run tests for all skills")
    p_test.add_argument("--skill", help="Comma-separated skill names to test")
    p_test.add_argument("--json", action="store_true", help="Output JSON")

    p_audit = sub.add_parser(
        "audit", parents=[repo_parent], help="Audit SKILL.md, manifests, privacy, and optionally tests"
    )
    p_audit.add_argument("--all", action="store_true", help="Scan entire repository")
    p_audit.add_argument("--test-base", help="Select tests by Git base SHA independently of privacy scan")
    p_audit.add_argument("--with-tests", action="store_true", help="Also run skill unit test gate")
    p_audit.add_argument("--json", action="store_true", help="Output JSON")

    p_pull = sub.add_parser(
        "pull", parents=[repo_parent], help="Pull latest updates from GitHub (never overwrites local secrets)"
    )
    p_pull.add_argument("--refresh-setup", action="store_true", help="Run setup.py after pull")
    p_pull.add_argument("--user", action="store_true", help="Legacy consumer refresh, leave rules untouched")

    p_push = sub.add_parser(
        "commit-push", parents=[repo_parent], help="Audit, test gate, commit, check upstream, and push"
    )
    p_push.add_argument("-m", "--message", required=True, help="Commit message")
    p_push.add_argument("--wait-ci", action="store_true", help="Wait for Actions instead of monitoring in background")
    p_push.add_argument("--no-push", action="store_true", help="Only commit locally without pushing")
    p_push.add_argument("--skip-tests", action="store_true", help="Skip pre-commit skill unit tests")

    p_watch = sub.add_parser(
        "watch-ci", parents=[repo_parent], help="Watch GitHub Actions macOS & Windows CI for the pushed commit"
    )
    p_watch.add_argument("--commit", help="Commit ref or SHA (default: HEAD)")
    p_watch.add_argument("--force", action="store_true", help="Watch CI even for docs-only commits")
    p_watch.add_argument("--json", action="store_true", help="Output JSON")

    args = parser.parse_args()
    local_env = load_local_env()
    repo = resolve_repo_dir(args.repo, local_env)

    if args.command == "doctor":
        return cmd_doctor(repo, local_env, as_json=args.json)
    if args.command == "preflight":
        return preflight(repo)
    if args.command == "status":
        return cmd_status(repo, local_env, as_json=args.json)
    if args.command == "test":
        return cmd_test(repo, run_all=args.all, skill=args.skill, as_json=args.json)
    if args.command == "audit":
        return cmd_audit(
            repo, local_env, scan_all=args.all, with_tests=args.with_tests, as_json=args.json, test_base=args.test_base
        )
    if args.command == "pull":
        return cmd_pull(repo, refresh_setup=args.refresh_setup, user_mode=args.user)
    if args.command == "commit-push":
        return cmd_commit_push(
            repo, local_env, message=args.message, no_push=args.no_push, skip_tests=args.skip_tests, wait_ci=args.wait_ci
        )
    if args.command == "watch-ci":
        return cmd_watch_ci(repo, commit_ref=args.commit, force=args.force, as_json=args.json)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
