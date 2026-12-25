#!/usr/bin/env python3
"""Cross-platform setup script to mount agent-skills & rules into Antigravity, Codex, and Claude Code.

Supports macOS, Windows, and Linux using only the Python 3 standard library.
Works regardless of which local directory the GitHub repository is cloned into.

Modes:
  - Default (clean consumer): installs business skills only; NEVER installs maintainer-only skills
    (sync-skills, skill-auditor) or maintainer sync rules. Selected web-access installs client routing.
  - --maintainer: installs default skills plus sync-skills & skill-auditor plus maintainer global sync rules and Codex descriptions.
  - --only a,b: mount only the specified skill names (maintainer sync rules are installed ONLY if
    sync-skills is explicitly included in --only or --maintainer is set).
  - --init-secrets: create missing local secret files from templates (STRICTLY NEVER overwrites existing files).
  - --verify [--json]: verify mounts, runtime dependencies (Python/openpyxl/Node), and local secret presence.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import runpy
import platform
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
SKILLS_DIR = REPO_ROOT / "skills"
RULES_DIR = REPO_ROOT / "rules"
SKILL_MGMT_RULE_SRC = RULES_DIR / "skills-management.md"
LOCAL_VIEWS_DIR = REPO_ROOT / ".local-views"

# Preserve legacy restrictions if an old checkout lacks manifest metadata.
LEGACY_MAINTAINER_ONLY = {"sync-skills", "skill-auditor"}
MANAGED_COPY_MARKER = ".agent-skills-managed.json"
REPO_CANONICAL_URL = "https://github.com/goEdward/agent-skills"
COPY_IGNORE_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db", MANAGED_COPY_MARKER}
COPY_IGNORE_SUFFIXES = {".pyc", ".pyo"}
PRIVATE_ADOPT_BLOCK_RE = re.compile(
    r"(?:^|/)(?:\.env(?:\.[^/]+)?|products\.json)$|\.(?:local|secret)\.[^/]+$|\.(?:pem|key|p12|pfx)$",
    re.IGNORECASE,
)
PRIVATE_ADOPT_ALLOW_RE = re.compile(
    r"(?:^|/)(?:\.env\.example|\.env\.template|config\.example\.[^/]+|products\.example\.json)$|\.example\.env$",
    re.IGNORECASE,
)

ANTIGRAVITY_CONFIG_DIR = Path.home() / ".gemini" / "config"
ANTIGRAVITY_SKILLS_DIR = ANTIGRAVITY_CONFIG_DIR / "skills"
ANTIGRAVITY_SKILLS_JSON = ANTIGRAVITY_CONFIG_DIR / "skills.json"
ANTIGRAVITY_RULES_DIR = ANTIGRAVITY_CONFIG_DIR / "rules"
ANTIGRAVITY_PLUGINS_DIR = ANTIGRAVITY_CONFIG_DIR / "plugins"

_paths = runpy.run_path(str(SKILLS_DIR / "sync-skills" / "scripts" / "codex_paths.py"))
_config = runpy.run_path(str(SKILLS_DIR / "sync-skills" / "scripts" / "install_config.py"))
backup = _config["backup"]
descriptions = _config["descriptions"]
CODEX_DIR = _paths["codex_home"]()
CODEX_AGENTS_MD = CODEX_DIR / "AGENTS.md"

CLAUDE_DIR = Path.home() / ".claude"
CLAUDE_SKILLS_DIR = CLAUDE_DIR / "skills"

MANAGED_BLOCK_START = "<!-- agent-skills:start -->"
MANAGED_BLOCK_END = "<!-- agent-skills:end -->"


def configure_utf8_output() -> None:
    """Prevent UnicodeEncodeError on Windows legacy code pages."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def strip_frontmatter(md_text: str) -> str:
    lines = md_text.splitlines()
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                return "\n".join(lines[idx + 1 :]).strip()
    return md_text.strip()


def discover_skills() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not SKILLS_DIR.is_dir():
        return items
    for sub in sorted(SKILLS_DIR.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        main_md = sub / "SKILL.md"
        if not main_md.is_file():
            continue
        manifest: dict[str, Any] = {}
        manifest_path = sub / "skill.manifest.json"
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"Invalid manifest: {sub.name}") from exc
            if (not isinstance(manifest, dict) or manifest.get("name", sub.name) != sub.name
                    or any(type(manifest.get(k, False)) is not bool for k in ("maintainerOnly", "optInOnly"))
                    or any(not isinstance(manifest.get(k) or "", str)
                           for k in ("localSecretsTemplate", "localSecretsTarget"))):
                raise ValueError(f"Invalid manifest fields: {sub.name}")

        overrides: dict[str, Path] = {}
        agent_rules: dict[str, list[Path]] = {}
        for agent_name in ("antigravity", "codex", "claude"):
            override_dir = sub / "agents" / agent_name
            if (override_dir / "SKILL.md").is_file():
                overrides[agent_name] = override_dir
            rules_sub = override_dir / "rules"
            if rules_sub.is_dir():
                md_files = sorted(p for p in rules_sub.glob("*.md") if p.is_file())
                if md_files:
                    agent_rules[agent_name] = md_files

        items.append(
            {
                "name": sub.name,
                "root": sub,
                "manifest": manifest,
                "overrides": overrides,
                "agentRules": agent_rules,
            }
        )
    return items


def select_skills(
    all_skills: list[dict[str, Any]],
    *,
    maintainer_mode: bool,
    only_arg: str | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Filter skills according to --maintainer and --only. Default excludes maintainer-only skills."""
    by_name = {s["name"]: s for s in all_skills}
    if only_arg is not None:
        if not any(x.strip() for x in only_arg.split(",")):
            raise SystemExit("Empty --only selection")
        requested = [item.strip() for item in only_arg.split(",") if item.strip()]
        unknown = [name for name in requested if name not in by_name]
        if unknown:
            available = ", ".join(sorted(by_name.keys()))
            raise SystemExit(
                f"ERROR: Unknown skill(s) in --only: {', '.join(unknown)}. Available: {available}"
            )
        selected = [by_name[name] for name in dict.fromkeys(requested)]
    else:
        selected = [
            s for s in all_skills
            if not s.get("manifest", {}).get("optInOnly", False)
            and (maintainer_mode or not s.get("manifest", {}).get(
                "maintainerOnly", s["name"] in LEGACY_MAINTAINER_ONLY))
        ]

    selected_names = {s["name"] for s in selected}
    excluded_names = sorted(name for name in by_name if name not in selected_names)
    return selected, excluded_names


def path_entry_exists(path: Path) -> bool:
    """Return True if any filesystem entry exists at path, including broken symlinks/junctions."""
    if path.is_symlink() or path.exists():
        return True
    try:
        os.lstat(path)
        return True
    except OSError:
        return False


def strip_win_extended_prefix(raw: str) -> str:
    """Strip Windows extended-length path prefixes (\\\\?\\ and \\\\?\\UNC\\)."""
    if raw.startswith("\\\\?\\UNC\\"):
        return "\\\\" + raw[8:]
    if raw.startswith("\\\\?\\"):
        return raw[4:]
    return raw


def path_is_within(candidate: Path, root: Path) -> bool:
    """Cross-platform check whether candidate is equal to or inside root."""
    try:
        candidate.relative_to(root)
        return True
    except ValueError:
        pass
    if platform.system() == "Windows":
        cand_norm = os.path.normcase(os.path.normpath(strip_win_extended_prefix(str(candidate))))
        root_norm = os.path.normcase(os.path.normpath(strip_win_extended_prefix(str(root))))
        prefix = root_norm.rstrip("\\/") + os.sep
        return cand_norm == root_norm or cand_norm.startswith(prefix)
    return False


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


def points_into_repo(path: Path) -> bool:
    if not is_reparse_or_symlink(path):
        return False
    try:
        target = Path(strip_win_extended_prefix(os.readlink(path)))
        if not target.is_absolute():
            target = path.parent / target
        return path_is_within(target.resolve(), REPO_ROOT.resolve())
    except (OSError, RuntimeError):
        return False


def remove_link(path: Path) -> None:
    if platform.system() == "Windows" and not path.is_symlink():
        try:
            os.rmdir(path)
            return
        except OSError:
            pass
    path.unlink()


def safe_rmtree(path: Path) -> None:
    """Recursively remove a directory tree without traversing symlinks or Windows junctions."""
    if not path_entry_exists(path):
        return
    if is_reparse_or_symlink(path):
        remove_link(path)
        return
    if not path.is_dir():
        path.unlink()
        return
    for child in list(path.iterdir()):
        safe_rmtree(child)
    path.rmdir()


def use_managed_copy_mode() -> bool:
    """Return True on Windows where shallow directory scanners (e.g. Antigravity UI) skip Junctions/symlinks."""
    return platform.system() == "Windows"


def normalize_path_for_compare(path: Path) -> str:
    try:
        resolved = str(path.resolve())
    except OSError:
        resolved = str(path)
    cleaned = strip_win_extended_prefix(resolved)
    return os.path.normcase(os.path.normpath(cleaned))


def read_managed_marker(path: Path) -> dict[str, Any] | None:
    if is_reparse_or_symlink(path) or not path.is_dir():
        return None
    marker_path = path / MANAGED_COPY_MARKER
    if not marker_path.is_file():
        return None
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("managedBy") == "agent-skills":
            return data
    except (OSError, ValueError):
        pass
    return None


def is_managed_copy_for_repo(path: Path) -> bool:
    marker = read_managed_marker(path)
    if not marker:
        return False
    recorded_repo = marker.get("repoRoot")
    if not isinstance(recorded_repo, str) or not recorded_repo.strip():
        return False
    return normalize_path_for_compare(Path(recorded_repo)) == normalize_path_for_compare(REPO_ROOT)


def is_managed_mount(path: Path) -> bool:
    """Return True if path is either a symlink/junction into this repo or a managed real directory copy."""
    return points_into_repo(path) or is_managed_copy_for_repo(path)


CODEX_SKILLS_DIR = _paths["skills_dir"](CODEX_DIR, is_managed_mount)


def iter_tree_files(root: Path, *, allowed: Path | None = None) -> list[tuple[str, Path]]:
    """List all files under root (following links in source), ignoring transient cache/OS metadata."""
    entries: list[tuple[str, Path]] = []
    if not root.exists():
        return entries

    roots = (root.resolve(), (allowed or root).resolve())
    active = set()

    def _walk(cur: Path, rel_prefix: str) -> None:
        resolved = cur.resolve(strict=True)
        if resolved in active:
            raise ValueError(f"Recursive directory link: {rel_prefix}")
        active.add(resolved)
        for child in sorted(cur.iterdir(), key=lambda p: p.name):
            name = child.name
            if name in COPY_IGNORE_NAMES:
                continue
            rel = f"{rel_prefix}/{name}" if rel_prefix else name
            if is_reparse_or_symlink(child):
                real = child.resolve(strict=True)
                if not any(real.is_relative_to(base) for base in roots):
                    raise ValueError(f"Link leaves skill directory: {rel}")
            if child.is_dir():
                _walk(child, rel)
            elif child.is_file():
                if child.suffix.lower() in COPY_IGNORE_SUFFIXES:
                    continue
                entries.append((rel, child.resolve(strict=True)))
        active.remove(resolved)

    _walk(root, "")
    return entries


def compute_tree_digest(root: Path, *, normalize_eol: bool = False, allowed: Path | None = None) -> str:
    """Deterministic 16-char SHA-256 digest of a skill directory tree."""
    h = hashlib.sha256()
    for rel, fpath in iter_tree_files(root, allowed=allowed):
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        raw = fpath.read_bytes()
        if normalize_eol and b"\x00" not in raw[:8192]:
            raw = raw.replace(b"\r\n", b"\n")
        h.update(raw)
        h.update(b"\0")
    return h.hexdigest()[:16]


def copy_tree_real(src: Path, dst: Path, *, allowed: Path | None = None) -> None:
    entries = iter_tree_files(src, allowed=allowed)
    dst.mkdir(parents=True, exist_ok=True)
    for rel, source in entries:
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def write_managed_marker(
    dst: Path,
    *,
    skill_name: str,
    agent_name: str,
    src_label: str,
    digest: str,
    repo_source_digest: str,
) -> None:
    payload = {
        "schemaVersion": 1,
        "managedBy": "agent-skills",
        "repoRoot": strip_win_extended_prefix(str(REPO_ROOT.resolve())),
        "skill": skill_name,
        "agent": agent_name,
        "source": src_label,
        "digest": digest,
        "repoSourceDigest": repo_source_digest,
    }
    (dst / MANAGED_COPY_MARKER).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def sync_real_directory_copy(
    src: Path,
    dst: Path,
    *,
    skill_root: Path,
    skill_name: str,
    agent_name: str,
    src_label: str,
    dry_run: bool,
) -> str:
    """Create or refresh a managed real directory copy at dst (Windows UI-safe, zero Junctions)."""
    digest = compute_tree_digest(src, allowed=skill_root)
    repo_source_digest = compute_tree_digest(skill_root)
    if dry_run:
        return digest
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{dst.name}-", dir=dst.parent) as staging:
        tmp, old = Path(staging) / "new", Path(staging) / "previous"
        copy_tree_real(src, tmp, allowed=skill_root)
        if compute_tree_digest(tmp) != digest:
            raise ValueError("Source changed while copying")
        write_managed_marker(tmp, skill_name=skill_name, agent_name=agent_name,
                             src_label=src_label, digest=digest, repo_source_digest=repo_source_digest)
        # Keep the old tree outside the disposable staging folder during promotion.
        if path_entry_exists(dst):
            old = dst.parent / (Path(staging).name + ".previous")
            dst.rename(old)
        try:
            tmp.replace(dst)
        except BaseException:
            if path_entry_exists(old):
                old.rename(dst)
            raise
        if path_entry_exists(old):
            if is_reparse_or_symlink(old):
                remove_link(old)
            else:
                safe_rmtree(old)
    return digest


def has_private_user_files(root: Path) -> bool:
    for rel, _ in iter_tree_files(root):
        if PRIVATE_ADOPT_ALLOW_RE.search(rel):
            continue
        if PRIVATE_ADOPT_BLOCK_RE.search(rel):
            return True
    return False


def can_safely_adopt_real_copy(src: Path, dst: Path, skill_name: str) -> bool:
    """Return True if an unmarked real directory at dst is a safe repo copy with no extra local/private files."""
    if is_reparse_or_symlink(dst) or not dst.is_dir():
        return False
    if path_entry_exists(dst / MANAGED_COPY_MARKER) or has_private_user_files(dst):
        return False
    return compute_tree_digest(src, normalize_eol=True, allowed=SKILLS_DIR / skill_name) == compute_tree_digest(dst, normalize_eol=True)


def modified_copy(path: Path) -> bool:
    if is_reparse_or_symlink(path) or not is_managed_copy_for_repo(path):
        return False
    return (read_managed_marker(path) or {}).get("digest") != compute_tree_digest(path)


def create_dir_link(src: Path, dst: Path, dry_run: bool) -> None:
    if dry_run:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if use_managed_copy_mode():
        copy_tree_real(src, dst)
    else:
        os.symlink(src, dst)


def link_or_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if path_entry_exists(dst):
        if is_reparse_or_symlink(dst):
            remove_link(dst)
        else:
            dst.unlink()
    if use_managed_copy_mode():
        shutil.copy2(src, dst)
        return
    os.symlink(src, dst)


def merge_directory_view(base_dir: Path, override_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    names: set[str] = set()
    if base_dir.is_dir():
        names.update(p.name for p in base_dir.iterdir() if p.name != ".DS_Store")
    if override_dir.is_dir():
        names.update(p.name for p in override_dir.iterdir() if p.name != ".DS_Store")

    for name in sorted(names):
        b_item = base_dir / name if base_dir.is_dir() else None
        o_item = override_dir / name if override_dir.is_dir() else None
        b_exists = bool(b_item and b_item.exists())
        o_exists = bool(o_item and o_item.exists())

        if o_exists and o_item is not None:
            if o_item.is_dir():
                if b_exists and b_item is not None and b_item.is_dir():
                    merge_directory_view(b_item, o_item, dst_dir / name)
                else:
                    create_dir_link(o_item, dst_dir / name, dry_run=False)
            else:
                link_or_copy_file(o_item, dst_dir / name)
        elif b_exists and b_item is not None:
            if b_item.is_dir():
                create_dir_link(b_item, dst_dir / name, dry_run=False)
            else:
                link_or_copy_file(b_item, dst_dir / name)


def build_agent_override_view(skill: dict[str, Any], agent_name: str, dry_run: bool, *, base: Path | None = None) -> Path:
    view_skill_dir = (base or LOCAL_VIEWS_DIR) / agent_name / skill["name"]
    if dry_run:
        return view_skill_dir

    if path_entry_exists(view_skill_dir):
        safe_rmtree(view_skill_dir)
    view_skill_dir.mkdir(parents=True, exist_ok=True)

    root: Path = skill["root"]
    override_dir: Path = skill["overrides"][agent_name]

    if agent_name == "codex":
        # Codex follows the skill directory link but skips symlinked SKILL.md entries.
        shutil.copy2(override_dir / "SKILL.md", view_skill_dir / "SKILL.md")
    else:
        link_or_copy_file(override_dir / "SKILL.md", view_skill_dir / "SKILL.md")

    for fname in ("README.md", "skill.manifest.json"):
        if (override_dir / fname).is_file():
            link_or_copy_file(override_dir / fname, view_skill_dir / fname)
        elif (root / fname).is_file():
            link_or_copy_file(root / fname, view_skill_dir / fname)

    for dirname in ("scripts", "templates", "references", "tests", "platforms"):
        base_sub = root / dirname
        over_sub = override_dir / dirname
        if over_sub.is_dir() and base_sub.is_dir():
            merge_directory_view(base_sub, over_sub, view_skill_dir / dirname)
        elif over_sub.is_dir():
            create_dir_link(over_sub, view_skill_dir / dirname, dry_run=False)
        elif base_sub.is_dir():
            create_dir_link(base_sub, view_skill_dir / dirname, dry_run=False)

    if agent_name == "codex" and (override_dir / "openai.yaml").is_file():
        link_or_copy_file(override_dir / "openai.yaml", view_skill_dir / "agents" / "openai.yaml")

    return view_skill_dir


def matches_override_view(skill: dict[str, Any], agent: str, dst: Path) -> bool:
    """Check the merged view without rebuilding the installed mount or traversing foreign links."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            expected = build_agent_override_view(skill, agent, False, base=Path(tmp))
            def names(root):
                return {p.relative_to(root) for p in root.rglob("*")
                        if not COPY_IGNORE_NAMES.intersection(p.relative_to(root).parts)
                        and p.suffix not in COPY_IGNORE_SUFFIXES}
            if names(expected) != names(dst):
                return False
            for entry in expected.rglob("*"):
                actual = dst / entry.relative_to(expected)
                if entry.is_symlink():
                    if not actual.is_symlink() or actual.resolve(strict=True) != entry.resolve(strict=True):
                        return False
                elif actual.is_symlink():
                    return False
                elif entry.is_dir():
                    if not actual.is_dir():
                        return False
                elif not actual.is_file() or actual.read_bytes() != entry.read_bytes():
                    return False
    except (OSError, RuntimeError):
        return False
    return True


def mount_link_based_agent(
    agent_name: str,
    target_dir: Path,
    selected_skills: list[dict[str, Any]],
    dry_run: bool,
    force: bool,
    uninstall: bool,
    quiet: bool = False,
    *, incremental: bool = False,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "targetDir": str(target_dir),
        "mounted": [],
        "updated": [],
        "ok": [],
        "skippedConflicts": [],
        "pruned": [],
    }
    if not quiet:
        print(f"\n[{agent_name}:skills] Target directory: {target_dir}")
    view_agent_root = LOCAL_VIEWS_DIR / agent_name

    def protect(path: Path) -> bool:
        if not modified_copy(path):
            return False
        report["skippedConflicts"].append(str(path))
        if not quiet:
            print(f"  SKIP     modified managed copy: {path}. Move it to a backup location before retrying.")
        return True

    def backup_forced(path: Path) -> None:
        if dry_run:
            return
        directory = target_dir.parent / ".agent-skills-backups"
        directory.mkdir(parents=True, exist_ok=True)
        saved = Path(tempfile.mkdtemp(dir=directory)) / path.name
        path.rename(saved)
        report.setdefault("backups", []).append(str(saved))
        if not quiet:
            print(f"  Backup   {saved}")

    if uninstall:
        if target_dir.is_dir():
            for child in sorted(target_dir.iterdir()):
                if is_managed_mount(child) and not protect(child):
                    report["pruned"].append(child.name)
                    if not quiet:
                        kind = "link" if is_reparse_or_symlink(child) else "managed copy"
                        print(f"  Removing {kind}: {child.name}")
                    if not dry_run:
                        if is_reparse_or_symlink(child):
                            remove_link(child)
                        else:
                            safe_rmtree(child)
        if path_entry_exists(view_agent_root) and not dry_run:
            safe_rmtree(view_agent_root)
        return report

    desired_names = {s["name"] for s in selected_skills}
    # Installing only opt-in skills is additive. Normal refreshes retain
    # existing opt-ins per agent, including managed copies on Windows.
    additive = bool(selected_skills) and all(
        s.get("manifest", {}).get("optInOnly", False) for s in selected_skills
    )
    if target_dir.is_dir() and not additive and not incremental:
        for child in sorted(target_dir.iterdir()):
            if child.name not in desired_names and is_managed_mount(child) and not protect(child):
                report["pruned"].append(child.name)
                if not quiet:
                    kind = "link" if is_reparse_or_symlink(child) else "managed copy"
                    print(f"  Pruning unselected/stale {kind}: {child.name}")
                if not dry_run:
                    if is_reparse_or_symlink(child):
                        remove_link(child)
                    else:
                        safe_rmtree(child)

    copy_mode = use_managed_copy_mode()

    # Compute a fresh merged source even when no installed view exists.
    with tempfile.TemporaryDirectory() as preview:
        for skill in selected_skills:
            name = skill["name"]
            if protect(target_dir / name):
                continue
            if agent_name in skill["overrides"]:
                if dry_run and copy_mode:
                    src = build_agent_override_view(skill, agent_name, False, base=Path(preview))
                else:
                    src = build_agent_override_view(skill, agent_name, dry_run=dry_run)
                src_label = f".local-views/{agent_name}/{name} (merged override)"
            else:
                src = skill["root"]
                src_label = src.relative_to(REPO_ROOT).as_posix()
            dst = target_dir / name

            if copy_mode:
                src_digest = compute_tree_digest(src, allowed=skill["root"]) if src.exists() else ""
                repo_src_digest = compute_tree_digest(skill["root"]) if skill["root"].exists() else ""
                if path_entry_exists(dst):
                    if is_managed_copy_for_repo(dst):
                        marker = read_managed_marker(dst) or {}
                        if (
                            src_digest
                            and marker.get("skill") == name
                            and marker.get("agent") == agent_name
                            and marker.get("digest") == src_digest
                            and marker.get("repoSourceDigest") == repo_src_digest
                            and compute_tree_digest(dst) == src_digest
                        ):
                            report["ok"].append(name)
                            if not quiet:
                                print(f"  OK       {name} -> {src_label} (managed copy)")
                            continue
                        report["updated"].append(name)
                        if not quiet:
                            print(f"  Updating {name} -> {src_label} (managed copy)")
                        sync_real_directory_copy(
                            src,
                            dst,
                            skill_root=skill["root"],
                            skill_name=name,
                            agent_name=agent_name,
                            src_label=src_label,
                            dry_run=dry_run,
                        )
                    elif points_into_repo(dst):
                        # Auto-migrate legacy Windows Junction/symlink into UI-compatible real directory copy
                        report["updated"].append(name)
                        if not quiet:
                            print(f"  Migrating junction -> real copy: {name} -> {src_label}")
                        sync_real_directory_copy(
                            src,
                            dst,
                            skill_root=skill["root"],
                            skill_name=name,
                            agent_name=agent_name,
                            src_label=src_label,
                            dry_run=dry_run,
                        )
                    elif src.exists() and can_safely_adopt_real_copy(src, dst, name):
                        report["updated"].append(name)
                        if not quiet:
                            print(f"  Adopting existing copy -> managed sync: {name} -> {src_label}")
                        sync_real_directory_copy(
                            src,
                            dst,
                            skill_root=skill["root"],
                            skill_name=name,
                            agent_name=agent_name,
                            src_label=src_label,
                            dry_run=dry_run,
                        )
                    elif force:
                        backup_forced(dst)
                        report["updated"].append(name)
                        if not quiet:
                            print(f"  Replacing (--force) {name} -> {src_label} (managed copy)")
                        sync_real_directory_copy(
                            src,
                            dst,
                            skill_root=skill["root"],
                            skill_name=name,
                            agent_name=agent_name,
                            src_label=src_label,
                            dry_run=dry_run,
                        )
                    else:
                        report["skippedConflicts"].append(str(dst))
                        if not quiet:
                            print(
                                f"  SKIP     {name}: existing non-managed folder/link at {dst} "
                                f"(use --force to replace)"
                            )
                else:
                    report["mounted"].append(name)
                    if not quiet:
                        print(f"  Mounting {name} -> {src_label} (managed copy)")
                    sync_real_directory_copy(
                        src,
                        dst,
                        skill_root=skill["root"],
                        skill_name=name,
                        agent_name=agent_name,
                        src_label=src_label,
                        dry_run=dry_run,
                    )
                continue

            # POSIX symlink mode (macOS / Linux)
            if path_entry_exists(dst):
                if points_into_repo(dst):
                    try:
                        if dst.resolve() == src.resolve():
                            report["ok"].append(name)
                            if not quiet:
                                print(f"  OK       {name} -> {src_label}")
                            continue
                    except OSError:
                        pass
                    report["updated"].append(name)
                    if not quiet:
                        print(f"  Updating {name} -> {src_label}")
                    if not dry_run:
                        remove_link(dst)
                    create_dir_link(src, dst, dry_run=dry_run)
                elif is_managed_copy_for_repo(dst):
                    report["updated"].append(name)
                    if not quiet:
                        print(f"  Updating managed copy -> symlink: {name} -> {src_label}")
                    if not dry_run:
                        safe_rmtree(dst)
                    create_dir_link(src, dst, dry_run=dry_run)
                elif force:
                    backup_forced(dst)
                    report["updated"].append(name)
                    if not quiet:
                        print(f"  Replacing (--force) {name} -> {src_label}")
                    create_dir_link(src, dst, dry_run=dry_run)
                else:
                    report["skippedConflicts"].append(str(dst))
                    if not quiet:
                        print(
                            f"  SKIP     {name}: existing non-managed folder/link at {dst} "
                            f"(use --force to replace)"
                        )
            else:
                report["mounted"].append(name)
                if not quiet:
                    print(f"  Mounting {name} -> {src_label}")
                create_dir_link(src, dst, dry_run=dry_run)

    return report


def load_json_or_empty(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"entries": []}
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {"entries": []}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def is_tilde_path(raw_path: str) -> bool:
    """Return True if raw_path uses a leading '~' segment (which Antigravity does not expand)."""
    stripped = raw_path.strip()
    return stripped == "~" or stripped.startswith("~/") or stripped.startswith("~\\")


def resolve_antigravity_entry_path(raw_path: str, *, expand_tilde: bool = False) -> Path | None:
    """Resolve an entry path from ~/.gemini/config/skills.json.

    By default (expand_tilde=False), follows Antigravity's actual resolution rules:
    - '~' paths are NOT expanded (returns None so verification never treats them as valid).
    - Relative paths resolve against ANTIGRAVITY_CONFIG_DIR (~/.gemini/config/), not process CWD.
    - Absolute paths resolve directly.

    When expand_tilde=True (for matching/cleaning legacy repo entries only), both '~/...' and
    '~\\...' expand against Path.home() across macOS, Linux, and Windows.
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


def is_repo_legacy_skills_json_entry(raw_path: str) -> bool:
    """Return True if a legacy skills.json path points to this repo's skills/ or .local-views/antigravity."""
    resolved = resolve_antigravity_entry_path(raw_path, expand_tilde=True)
    if resolved is None:
        return False
    repo_targets = {
        SKILLS_DIR.resolve(),
        (LOCAL_VIEWS_DIR / "antigravity").resolve(),
    }
    return resolved in repo_targets


def inspect_antigravity_skills_json() -> tuple[list[str], list[str]]:
    """Check ~/.gemini/config/skills.json for invalid '~' paths or stale legacy repo entries.

    Never uses expanduser() to pass '~' paths as valid, because Antigravity does not expand '~'.
    """
    errors: list[str] = []
    warnings: list[str] = []
    if not ANTIGRAVITY_SKILLS_JSON.is_file():
        return errors, warnings
    try:
        config = load_json_or_empty(ANTIGRAVITY_SKILLS_JSON)
    except Exception as exc:
        errors.append(f"[antigravity] Failed to parse {ANTIGRAVITY_SKILLS_JSON}: {exc}")
        return errors, warnings

    repo_targets = {
        SKILLS_DIR.resolve(),
        (LOCAL_VIEWS_DIR / "antigravity").resolve(),
    }
    for entry in config.get("entries", []):
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            continue
        raw = entry["path"]
        if is_tilde_path(raw):
            if is_repo_legacy_skills_json_entry(raw):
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


def cleanup_legacy_antigravity_skills_json(dry_run: bool, quiet: bool) -> list[str]:
    """Remove stale entries previously written to ~/.gemini/config/skills.json (Antigravity discovers ~/.gemini/config/skills/*)."""
    if not ANTIGRAVITY_SKILLS_JSON.is_file():
        return []
    try:
        config = load_json_or_empty(ANTIGRAVITY_SKILLS_JSON)
        entries = config.get("entries", [])
        if not isinstance(entries, list):
            raise ValueError("entries must be a list")
    except (OSError, ValueError) as exc:
        print(f"Warning: skipped legacy cleanup. Repair {ANTIGRAVITY_SKILLS_JSON} "
              f"and retry. Original file preserved ({exc}).", file=sys.stderr)
        return []
    preserved: list[Any] = []
    removed_paths: list[str] = []
    for entry in entries:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("path"), str)
            and is_repo_legacy_skills_json_entry(entry["path"])
        ):
            removed_paths.append(entry["path"])
        else:
            preserved.append(entry)
    if not removed_paths:
        return []
    if not quiet:
        print(f"  Cleaning {len(removed_paths)} legacy repo entry(s) from {ANTIGRAVITY_SKILLS_JSON}")
    if dry_run:
        return removed_paths
    backup(ANTIGRAVITY_SKILLS_JSON)
    other_keys = {k for k in config if k != "entries"}
    if not preserved and not other_keys:
        ANTIGRAVITY_SKILLS_JSON.unlink(missing_ok=True)
    else:
        config["entries"] = preserved
        ANTIGRAVITY_SKILLS_JSON.write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return removed_paths


def mount_antigravity_skills(
    selected_skills: list[dict[str, Any]],
    excluded_names: list[str],
    dry_run: bool,
    force: bool,
    uninstall: bool,
    quiet: bool = False,
) -> dict[str, Any]:
    report = mount_link_based_agent(
        "antigravity",
        ANTIGRAVITY_SKILLS_DIR,
        selected_skills,
        dry_run=dry_run,
        force=force,
        uninstall=uninstall,
        quiet=quiet,
    )
    report["excluded"] = excluded_names
    report["legacyPluginConflicts"] = []
    report["cleanedLegacySkillsJson"] = cleanup_legacy_antigravity_skills_json(
        dry_run=dry_run, quiet=quiet
    )

    if not uninstall:
        for s in selected_skills:
            legacy_plugin = ANTIGRAVITY_PLUGINS_DIR / s["name"]
            if legacy_plugin.is_dir():
                report["legacyPluginConflicts"].append(str(legacy_plugin))
                if not quiet:
                    print(
                        f"  NOTE     legacy Antigravity plugin also exists at {legacy_plugin}; "
                        f"disable/uninstall it in Customizations to avoid duplicates."
                    )
    return report


def collect_antigravity_rule_sources(
    selected_skills: list[dict[str, Any]],
    *,
    include_maintainer_rules: bool,
) -> list[tuple[str, Path]]:
    sources: list[tuple[str, Path]] = []
    if include_maintainer_rules and RULES_DIR.is_dir():
        for md in sorted(RULES_DIR.glob("*.md")):
            if md.is_file():
                sources.append((md.name, md))
    for s in selected_skills:
        for md in s["agentRules"].get("antigravity", []):
            sources.append((md.name, md))
    return sources


def collect_all_repo_antigravity_rules() -> dict[str, Path]:
    """Return every Antigravity rule filename managed by this repo (maintainer + all skills)."""
    rules: dict[str, Path] = {}
    if RULES_DIR.is_dir():
        for md in sorted(RULES_DIR.glob("*.md")):
            if md.is_file():
                rules[md.name] = md
    if SKILLS_DIR.is_dir():
        for sub in sorted(SKILLS_DIR.iterdir()):
            rules_sub = sub / "agents" / "antigravity" / "rules"
            if rules_sub.is_dir():
                for md in sorted(rules_sub.glob("*.md")):
                    if md.is_file():
                        rules[md.name] = md
    return rules


def is_managed_antigravity_rule(child: Path, repo_rules: dict[str, Path]) -> bool:
    """Return True if child in ~/.gemini/config/rules is managed by this repo (link or Windows copy fallback)."""
    if points_into_repo(child):
        return True
    src = repo_rules.get(child.name)
    if not child.is_file() or child.is_symlink() or child.suffix != ".md":
        return False
    try:
        raw = child.read_bytes()
        if src and raw.replace(b"\r\n", b"\n") == src.read_bytes().replace(b"\r\n", b"\n"):
            return True
        marker = child.parent / ".agent-skills-backups" / (child.name + ".sha256")
        return (marker.is_file() and not marker.is_symlink()
                and marker.read_text(encoding="ascii") == hashlib.sha256(raw).hexdigest())
    except (OSError, ValueError):
        return False



def sync_antigravity_rules(
    selected_skills: list[dict[str, Any]],
    *,
    include_maintainer_rules: bool,
    dry_run: bool,
    uninstall: bool,
    quiet: bool = False,
) -> dict[str, Any]:
    report: dict[str, Any] = {"targetDir": str(ANTIGRAVITY_RULES_DIR), "installed": [], "removed": []}
    if not quiet:
        print(f"\n[antigravity:rules] Target directory: {ANTIGRAVITY_RULES_DIR}")
    sources = collect_antigravity_rule_sources(
        selected_skills, include_maintainer_rules=include_maintainer_rules
    )
    desired_names = {fname for fname, _ in sources}
    all_repo_rules = collect_all_repo_antigravity_rules()

    if uninstall:
        if ANTIGRAVITY_RULES_DIR.is_dir():
            for child in sorted(ANTIGRAVITY_RULES_DIR.iterdir()):
                if is_managed_antigravity_rule(child, all_repo_rules):
                    report["removed"].append(child.name)
                    if not quiet:
                        print(f"  Removing managed rule: {child.name}")
                    if not dry_run:
                        backup(child)
                        child.unlink()
        return report

    if sources and not dry_run:
        ANTIGRAVITY_RULES_DIR.mkdir(parents=True, exist_ok=True)

    # Prune managed rule links/copies from this repo that are no longer desired (e.g., switching to --user)
    if ANTIGRAVITY_RULES_DIR.is_dir():
        for child in sorted(ANTIGRAVITY_RULES_DIR.iterdir()):
            if child.name not in desired_names and is_managed_antigravity_rule(child, all_repo_rules):
                report["removed"].append(child.name)
                if not quiet:
                    print(f"  Pruning unselected rule: {child.name}")
                if not dry_run:
                    backup(child)
                    child.unlink()

    for filename, src in sources:
        dst = ANTIGRAVITY_RULES_DIR / filename
        if path_entry_exists(dst) and not is_managed_antigravity_rule(dst, all_repo_rules):
            report.setdefault("conflicts", []).append(filename)
            if not quiet:
                print(f"  SKIP     unmanaged rule {filename}")
            continue
        report["installed"].append(filename)
        if dry_run:
            if not quiet:
                print(f"  [dry-run] sync {dst} <- {src.relative_to(REPO_ROOT).as_posix()}")
            continue
        if use_managed_copy_mode():
            if dst.is_file() and not is_reparse_or_symlink(dst):
                try:
                    if dst.read_bytes() == src.read_bytes():
                        if not quiet:
                            print(f"  OK       {filename} (synced copy)")
                        continue
                except OSError:
                    pass
            backup(dst)
            link_or_copy_file(src, dst)
            marker = dst.parent / ".agent-skills-backups" / (filename + ".sha256")
            _config["atomic"](marker, hashlib.sha256(dst.read_bytes()).hexdigest().encode())
            if not quiet:
                print(f"  Copied   {filename} <- {src.relative_to(REPO_ROOT).as_posix()}")
            continue
        if dst.is_symlink():
            try:
                if dst.resolve() == src.resolve():
                    if not quiet:
                        print(f"  OK       {filename}")
                    continue
            except OSError:
                pass
            backup(dst)
            dst.unlink()
        elif dst.exists():
            backup(dst)
            dst.unlink()
        link_or_copy_file(src, dst)
        if not quiet:
            print(f"  Linked   {filename} -> {src.relative_to(REPO_ROOT).as_posix()}")

    return report


def codex_body(maintainer, web):
    parts = []
    if maintainer:
        if RULES_DIR.is_dir():
            for md in sorted(RULES_DIR.glob("*.md")):
                if md.is_file():
                    text = strip_frontmatter(md.read_text(encoding="utf-8")).strip()
                    if text:
                        parts.append(text)
        elif SKILL_MGMT_RULE_SRC.is_file():
            parts.append(strip_frontmatter(SKILL_MGMT_RULE_SRC.read_text(encoding="utf-8")).strip())
    body = "\n\n".join(parts)
    return _paths["with_web_rule"](body, SKILLS_DIR).strip() if web else body


def sync_codex_rule(dry_run: bool, uninstall: bool, quiet: bool = False,
                    *, maintainer=True, web=True) -> dict[str, Any]:
    report: dict[str, Any] = {"target": str(CODEX_AGENTS_MD), "action": "noop"}
    if not quiet:
        print(f"\n[codex:rule] Target: {CODEX_AGENTS_MD}")
    block_re = re.compile(
        re.escape(MANAGED_BLOCK_START) + r".*?" + re.escape(MANAGED_BLOCK_END),
        re.DOTALL,
    )

    baseline = CODEX_AGENTS_MD.read_bytes() if CODEX_AGENTS_MD.is_file() else None
    existing = (baseline or b"").decode("utf-8")

    if (existing.count(MANAGED_BLOCK_START) != existing.count(MANAGED_BLOCK_END)
            or existing.count(MANAGED_BLOCK_START) != len(block_re.findall(existing))
            or existing.count(MANAGED_BLOCK_START) > 1 or CODEX_AGENTS_MD.is_symlink()):
        raise ValueError("Check Codex AGENTS.md markers or symlink before installing rules")
    body = "" if uninstall else codex_body(maintainer, web)
    if not body:
        if not block_re.search(existing):
            if not quiet:
                print("  Nothing to uninstall.")
            return report
        match = block_re.search(existing)
        prefix, suffix = existing[:match.start()], existing[match.end():]
        if prefix.endswith("\n\n") and suffix == "\n":
            prefix, suffix = prefix[:-2], ""
        cleaned = prefix + suffix
        report["action"] = "removed"
        if not quiet:
            print(f"  Removing managed block from {CODEX_AGENTS_MD} (preserving user rules)")
        if not dry_run:
            backup(CODEX_AGENTS_MD)
            if cleaned.strip():
                _config["atomic"](CODEX_AGENTS_MD, cleaned.encode(), expected=baseline)
            else:
                _config["unchanged"](CODEX_AGENTS_MD, baseline)
                CODEX_AGENTS_MD.unlink()
        return report

    managed_block = f"{MANAGED_BLOCK_START}\n{body}\n{MANAGED_BLOCK_END}"

    if block_re.search(existing):
        updated = block_re.sub(lambda _: managed_block, existing)
        if updated == existing:
            report["action"] = "ok"
            if not quiet:
                print("  OK       managed block already up to date")
            return report
        action = "updated"
    else:
        prefix = existing
        updated = f"{prefix}\n\n{managed_block}\n" if prefix else f"{managed_block}\n"
        action = "appended"

    report["action"] = action
    if not quiet:
        print(f"  {action.capitalize()} managed block in {CODEX_AGENTS_MD} (existing content preserved)")
    if not dry_run:
        CODEX_DIR.mkdir(parents=True, exist_ok=True)
        backup(CODEX_AGENTS_MD)
        _config["atomic"](CODEX_AGENTS_MD, updated.encode(), expected=baseline)
    return report


def init_missing_secrets(
    selected_skills: list[dict[str, Any]],
    *,
    dry_run: bool,
    quiet: bool = False,
) -> list[dict[str, str]]:
    """Create missing local secret files from templates. STRICTLY NEVER overwrites existing files."""
    results: list[dict[str, str]] = []
    if not quiet:
        print("\n[secrets] Initializing missing local templates (existing files are NEVER overwritten)")

    for skill in selected_skills:
        manifest = skill["manifest"]
        tpl_rel = manifest.get("localSecretsTemplate")
        target_raw = manifest.get("localSecretsTarget")
        if not tpl_rel or not target_raw:
            continue
        tpl_path = skill["root"] / tpl_rel
        dst_path = Path(target_raw).expanduser()
        if not tpl_path.is_file():
            continue

        # Hard safety guardrail: NEVER overwrite an existing user secret/config file
        if dst_path.exists():
            results.append(
                {
                    "skill": skill["name"],
                    "target": str(dst_path),
                    "status": "SKIP_EXISTING",
                }
            )
            if not quiet:
                print(f"  KEEP     {skill['name']}: existing local file preserved at {dst_path}")
        else:
            results.append(
                {
                    "skill": skill["name"],
                    "target": str(dst_path),
                    "status": "WOULD_CREATE" if dry_run else "CREATED_FROM_TEMPLATE",
                }
            )
            if not quiet:
                tag = "[dry-run] create" if dry_run else "CREATED "
                print(f"  {tag} {skill['name']}: {dst_path} <- {tpl_rel} (fill in your local values)")
            if not dry_run:
                dst_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                payload = tpl_path.read_bytes()
                try:
                    fd = os.open(dst_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    results[-1]["status"] = "SKIP_EXISTING"
                    continue
                with os.fdopen(fd, "wb") as output:
                    output.write(payload)
    return results


def validate_skill_md_visibility(skill_md: Path) -> str | None:
    """Check UTF-8 and frontmatter. Without PyYAML, only basic syntax is checked."""
    if not skill_md.is_file():
        return "SKILL.md is missing"
    try:
        raw = skill_md.read_bytes()
    except OSError as exc:
        return f"cannot read SKILL.md ({exc})"
    if raw.startswith(b"\xef\xbb\xbf"):
        return "SKILL.md starts with UTF-8 BOM (some UI frontmatter parsers skip BOM files)"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "Invalid UTF-8 in SKILL.md"
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return "SKILL.md is missing opening YAML frontmatter '---'"
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return "SKILL.md has unclosed YAML frontmatter"
    fm_block = "\n".join(lines[1:end_idx])
    if not re.search(r"^\s*name\s*:\s*\S+", fm_block, re.MULTILINE):
        return "SKILL.md frontmatter is missing 'name'"
    names = re.findall(r"^name[ \t]*:[ \t]*([^\n#]+)", fm_block, re.MULTILINE)
    if len(names) != 1 or names[0].strip().strip("\"'") != skill_md.parent.name:
        return "SKILL.md frontmatter name does not match skill directory"
    # Validate the repository's scalar and block description forms, even without PyYAML.
    found = re.findall(r"^description[ \t]*:[ \t]*(.*)$", fm_block, re.M)
    if len(found) != 1 or not found[0].strip().strip("'\"") or found[0].startswith(("#", "[", "{")):
        return "Invalid or missing top-level description"
    if found[0].strip() in {">", "|", ">-", "|-"} and not re.search(
            r"^description:[ \t]*[>|]-?[ \t]*\n[ \t]+[^ #\t\n]", fm_block, re.M):
        return "Empty block description"
    try:
        import yaml
    except ImportError:
        scalar = found[0].strip()
        if scalar.lower() in {"null", "~", "false", "true"} or scalar.isdecimal():
            return "Description must be text"
        if scalar[0] in ("'", '"') and (len(scalar) < 2 or not scalar.endswith(scalar[0])):
            return "Unclosed description"
        for line in lines[1:end_idx]:
            if line and not line.startswith((" ", "#")) and not re.match(r"^[\w-]+:", line):
                return "Unsupported frontmatter syntax"
            if re.match(r"^\s*[\w-]+:\s+[\[{]", line):
                return "Flow collections require YAML validation"
            if re.match(r"^[\w-]+:\s+[^'\"].*:\s", line):
                return "Quote scalar containing a colon"
    else:
        try:
            parsed = yaml.safe_load(fm_block)
        except yaml.YAMLError:
            return "Invalid YAML frontmatter"
        if not isinstance(parsed, dict) or not isinstance(parsed.get("description"), str) or not parsed["description"].strip():
            return "Invalid YAML description"
    return None


def inspect_local_secret_status(
    skill_name: str, secret_path: Path, template_path: Path | None
) -> tuple[str, str | None]:
    """Classify local config/secret status: missing | template_default | template_placeholder | configured."""
    if not secret_path.is_file():
        return (
            "missing",
            f"Run setup.py --init-secrets to create {secret_path} from template without overwriting existing files.",
        )
    try:
        text = secret_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return ("unreadable", "Cannot read local configuration. Check permissions and encoding.")

    if skill_name == "web-access":
        active_keys = {
            "WEB_ACCESS_BROWSER",
            "WEB_ACCESS_BROWSER_PROFILE",
            "WEB_ACCESS_CHROME_PROFILE",
            "WEB_ACCESS_DEBUG_PORT",
            "WEB_ACCESS_CHROME_ANCHOR_URL",
            "WEB_ACCESS_CHROME_ANCHOR_URLS",
            "EXA_API_KEY",
            "TAVILY_API_KEY",
        }
        has_configured = False
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k in active_keys and v:
                has_configured = True
                break
        if not has_configured:
            return (
                "template_default",
                "Public source access remains available. Optional AI search fallback needs EXA_API_KEY or "
                "TAVILY_API_KEY in config.env; Exa is preferred and Tavily is the fallback. For logged-in/JS "
                "browser automation, set WEB_ACCESS_BROWSER / WEB_ACCESS_BROWSER_PROFILE and enable remote debugging.",
            )
        return ("configured", None)

    if skill_name == "amazon-ads-optimizer":
        import runpy
        validator = Path(__file__).resolve().parent / "skills/amazon-ads-optimizer/scripts/product_db.py"
        prev = sys.path[:]
        try:
            module = runpy.run_path(str(validator))
            data = module["load_unique_json"](text)
            module["validate_product_database"](data)
        except (SystemExit, ValueError, TypeError, OSError, ImportError, KeyError, AttributeError):
            return "invalid_json", "Cannot validate product records. Check identifiers and field types."
        finally:
            sys.path[:] = prev
        products = data["products"]
        if not products:
            return (
                "template_placeholder",
                "products.json has no product entries yet; copy your real products.json from another device or add real ASIN/SKU records.",
            )
        all_placeholder = all(
            isinstance(p, dict)
            and (
                str(p.get("key", "")).startswith("example-")
                or str(p.get("asin", "")).upper().startswith("B0EXAMPLE")
            )
            for p in products
        )
        if all_placeholder:
            return (
                "template_placeholder",
                "products.json still contains only placeholder template records (B0EXAMPLE1); copy your real products.json from another device or fill in real ASINs.",
            )
        return ("configured", None)

    if skill_name == "sync-skills":
        has_val = False
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            _, v = line.split("=", 1)
            if v.strip().strip('"').strip("'"):
                has_val = True
                break
        if not has_val:
            return (
                "template_default",
                "Optional: set CUSTOM_REDACT_TERMS in sync-skills.env for extra personal/brand leak protection.",
            )
        return ("configured", None)

    if template_path is not None and template_path.is_file():
        try:
            tpl_text = template_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
            if text.replace("\r\n", "\n") == tpl_text:
                return ("template_default", f"{secret_path} is still identical to template; customize if needed.")
        except OSError:
            pass
    return ("configured", None)


def inspect_search_api_config(path: Path) -> dict[str, Any]:
    """Report configured search-provider names only, never API key values."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {"status": "config_missing", "providers": []}
    except (OSError, UnicodeError):
        return {"status": "config_unreadable", "providers": []}
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() in {"EXA_API_KEY", "TAVILY_API_KEY"}:
            values[key.strip()] = value.strip().strip("\"'")
    providers = [name for name, key in (("exa", "EXA_API_KEY"), ("tavily", "TAVILY_API_KEY")) if values.get(key)]
    return {"status": "configured" if providers else "not_configured", "providers": providers}


def check_node_version() -> tuple[bool, str]:
    node_bin = shutil.which("node")
    if not node_bin:
        return False, "not found"
    try:
        out = subprocess.check_output([node_bin, "-v"], text=True, timeout=10).strip()
        m = re.match(r"v?(\d+)", out)
        major = int(m.group(1)) if m else 0
        return major >= 22, out
    except Exception as exc:
        return False, str(exc)



def missing_dependencies(names: set[str]) -> list[str]:
    missing = []
    if names and sys.version_info < (3, 10):
        missing.append("python")
    if "web-access" in names and not check_node_version()[0]:
        missing.append("node")
    if names & {"amazon-ads-optimizer", "amazon-listing-upload"}:
        probe = subprocess.run([sys.executable, "-B", "-c", "import openpyxl"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if probe.returncode:
            missing.append("openpyxl")
    return missing


def report_dependencies(summary: dict, names: set[str], quiet: bool) -> None:
    missing = missing_dependencies(names)
    summary["missingDependencies"] = missing
    if missing and not quiet:
        print("Missing dependencies:", ", ".join(missing))
        print("Use bootstrap for Python 3.10+, --install-deps node for web scripts (22+), "
              "or --install-deps openpyxl for listing templates and ad Excel files.")


def install_dependency(package: str) -> int:
    names = {"node": {"web-access"}, "openpyxl": {"amazon-ads-optimizer"}}[package]
    if package not in missing_dependencies(names):
        print(f"{package} already available.")
        return 0
    if package == "openpyxl":
        command = [sys.executable, "-m", "pip", "install", "openpyxl"]
    elif sys.platform == "win32":
        command = ["winget", "install", "--exact", "--id", "OpenJS.NodeJS.LTS"]
    elif sys.platform == "darwin":
        command = ["brew", "install", "node"]
    else:
        print("Install Node.js 22+ and retry.", file=sys.stderr)
        return 1
    try:
        result = subprocess.run(command)
    except OSError as exc:
        print(f"Installer unavailable: {exc}", file=sys.stderr)
        return 1
    if result.returncode:
        return result.returncode
    if package in missing_dependencies(names):
        print(f"{package} still unavailable. Check PATH and interpreter, restart and verify.", file=sys.stderr)
        return 1
    print(f"Verified {package}.")
    return 0


_BROWSER_MCP_ACTIONS = {
    "not_registered": (
        "If local browser access is needed, reuse or install the official browser extension, "
        "register Browser MCP in the client, then verify the connection."
    ),
    "plugin_detected": "Check that the plugin is enabled and exposes the browser tool in a new client session.",
    "multiple_registrations": "Review the Browser MCP registrations and keep the intended one.",
    "disabled": "Browser MCP is disabled. Enable it only if the user wants local browser access.",
    "config_invalid": "Review the MCP configuration before making changes.",
    "config_unchecked": "Use Python 3.11+ to inspect the Codex MCP configuration.",
    "unverified": "Verify the browser tool in a new client session, or re-run --verify --probe-browser-mcp for a local stdio registration.",
    "launch_failed": "Check that the configured Browser MCP launcher and its dependencies are available.",
    "probe_failed": "Check that the MCP server starts and exposes the browser tool in a new client session.",
    "awaiting_pairing": "In the Browser MCP extension popup, compare the pairing code with the client and click Allow.",
    "browser_disconnected": "Open the intended browser profile and check that the official Browser MCP extension is installed, enabled and connected.",
    "browser_paused": "Resume Browser MCP in the intended extension popup, then check the connection again.",
    "extension_update_required": "Update the official Browser MCP extension in the intended browser profile.",
    "connection_unverified": "Check Browser MCP in a new client session and verify it can open, read and close a public test tab.",
}
_BROWSER_MCP_DOCS = "https://browsermcp.io/docs"
_BROWSER_MCP_EXTENSION = "https://chromewebstore.google.com/detail/bjfgambnhccakkhmkepdoekmckoijdlc"
_BROWSER_MCP_GUIDE = "browser-mcp-setup.html"


def open_browser_mcp_guide() -> int:
    guide = REPO_ROOT / _BROWSER_MCP_GUIDE
    try:
        if guide.is_file():
            if platform.system() == "Windows":
                os.startfile(str(guide))
                return 0
            if webbrowser.open(guide.as_uri(), new=2):
                return 0
    except (OSError, webbrowser.Error):
        pass
    print(f"Could not open the setup guide automatically. Open {guide} in your browser.", file=sys.stderr)
    return 1


def browser_mcp_registrations(path: Path, parser, key: str) -> list[dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return []
    doc = parser(raw) if raw.strip() else {}
    if not isinstance(doc, dict) or not isinstance(doc.get(key, {}), dict):
        raise ValueError("Expected an MCP server mapping")
    matches = []
    for name, config in doc.get(key, {}).items():
        arguments = [config.get("command"), *config.get("args", [])] if (
            isinstance(config, dict) and isinstance(config.get("args", []), list)
        ) else []
        if re.sub(r"[-_]", "", name.lower()) in {"browsermcp", "mcpserverbrowsermcp"} or any(
            isinstance(arg, str) and re.search(r"@browsermcp/mcp(?:$|[@/])", arg.replace("\\", "/"))
            for arg in arguments
        ):
            if not isinstance(config, dict):
                raise ValueError("Expected a Browser MCP server object")
            matches.append(config)
    return matches


def probe_browser_mcp(config: dict[str, Any]) -> dict[str, str]:
    command, args = config.get("command"), config.get("args", [])
    env = config.get("env", {})
    try:
        process = subprocess.Popen(
            [command, *args], cwd=config.get("cwd"), env={**os.environ, **env},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, ValueError, TypeError):
        return {"status": "launch_failed"}

    messages = queue.Queue(maxsize=16)
    deadline = time.monotonic() + 15

    def read_responses():
        for line in process.stdout:
            try:
                message = json.loads(line)
                if isinstance(message, dict) and message.get("id") in (1, 2, 3):
                    messages.put_nowait(message)
            except (ValueError, queue.Full):
                continue
        try:
            messages.put_nowait(None)
        except queue.Full:
            pass

    reader = threading.Thread(target=read_responses, daemon=True)
    reader.start()

    def request(method, request_id=None, **params):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if request_id is not None:
            message["id"] = request_id
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        if request_id is not None:
            while True:
                reply = messages.get(timeout=max(0, deadline - time.monotonic()))
                if reply is None:
                    raise ValueError("MCP server exited")
                if reply.get("id") == request_id:
                    return reply["result"]

    startup = "probe_failed"
    try:
        request("initialize", 1, protocolVersion="2024-11-05", capabilities={},
                clientInfo={"name": "agent-skills", "version": "1"})
        request("notifications/initialized")
        tools = request("tools/list", 2)["tools"]
        schema = next(tool["inputSchema"] for tool in tools if tool.get("name") == "browser")
        startup = "tool_available"
        properties = schema.get("properties", {})
        if "commands" not in properties:
            return {"startup": startup, "status": "connection_unverified"}
        commands = ["browser list"] if properties["commands"].get("type") == "array" else "browser list"
        response = request("tools/call", 3, name="browser", arguments={"commands": commands})
        if response.get("isError"):
            return {"startup": startup, "status": "connection_unverified"}
        output = "\n".join(item.get("text", "") for item in response["content"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, queue.Empty):
        status = "connection_unverified" if startup == "tool_available" else startup
        return {"startup": startup, "status": status}
    finally:
        process.kill()
        process.wait()
        reader.join(timeout=1)
        process.stdin.close()
        if not reader.is_alive():
            process.stdout.close()

    rows = re.findall(r'^[* ]\s*b\d+\s+"(?:[^"\\]|\\.)*"\s+—\s+(.+)$', output, re.MULTILINE)
    if any(re.fullmatch(r"\d+ tabs?", row) for row in rows):
        status = "connected"
    elif "Click Allow" in output or any("waiting for Allow" in row for row in rows):
        status = "awaiting_pairing"
    elif "(no browsers)" in output or "No browser is connected" in output or (
        rows and all(row == "disconnected" for row in rows)
    ):
        status = "browser_disconnected"
    elif rows and any(row.endswith(", paused") for row in rows):
        status = "browser_paused"
    elif "extension is outdated" in output:
        status = "extension_update_required"
    else:
        status = "connection_unverified"
    return {"startup": startup, "status": status}


EXPECTED_CODEX_CONTEXT_WINDOW = 262144


def inspect_codex_context_window(path: Path) -> dict[str, Any]:
    """Read the Codex context-window limit without exposing other config values."""
    toml = _config["tomllib"]
    if toml is None:
        return {"status": "config_unchecked", "expectedTokens": EXPECTED_CODEX_CONTEXT_WINDOW,
                "action": "Install-time TOML parsing is unavailable. Review model_context_window manually."}
    if not path.is_file():
        return {"status": "config_missing", "expectedTokens": EXPECTED_CODEX_CONTEXT_WINDOW,
                "action": "Codex config.toml is absent. Context-window limit was not checked."}
    try:
        cfg = toml.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return {"status": "config_invalid", "expectedTokens": EXPECTED_CODEX_CONTEXT_WINDOW,
                "action": "Codex config.toml could not be parsed. Review model_context_window manually."}
    actual = cfg.get("model_context_window")
    if isinstance(actual, int) and not isinstance(actual, bool) and actual == EXPECTED_CODEX_CONTEXT_WINDOW:
        return {"status": "matches_256k", "expectedTokens": EXPECTED_CODEX_CONTEXT_WINDOW,
                "configuredTokens": actual, "action": "Codex context-window limit is set to 256 Ki tokens (262,144)."}
    if isinstance(actual, int) and not isinstance(actual, bool):
        return {"status": "mismatch", "expectedTokens": EXPECTED_CODEX_CONTEXT_WINDOW,
                "configuredTokens": actual,
                "action": f"Set top-level model_context_window = {EXPECTED_CODEX_CONTEXT_WINDOW} for a 256 Ki-token limit."}
    return {"status": "missing", "expectedTokens": EXPECTED_CODEX_CONTEXT_WINDOW,
            "action": f"Set top-level model_context_window = {EXPECTED_CODEX_CONTEXT_WINDOW} for a 256 Ki-token limit."}


def inspect_browser_mcp(client: str, probe: bool = False) -> dict[str, Any]:
    if client == "codex":
        toml = _config["tomllib"]
        path, parser, key = CODEX_DIR / "config.toml", toml.loads if toml else None, "mcp_servers"
    else:
        path, parser, key = ANTIGRAVITY_CONFIG_DIR / "mcp_config.json", json.loads, "mcpServers"
    if parser is None:
        return {"status": "config_unchecked" if path_entry_exists(path) else "not_registered"}
    try:
        matches = browser_mcp_registrations(path, parser, key)
        if client == "antigravity":
            plugin_matches = []
            for plugin_config in ANTIGRAVITY_PLUGINS_DIR.glob("*/mcp_config.json"):
                try:
                    plugin_matches.extend(browser_mcp_registrations(plugin_config, parser, key))
                except (OSError, ValueError):
                    if plugin_config.parent.name.lower().replace("-", "") == "browsermcp":
                        return {"status": "config_invalid", "source": "plugin"}
            if plugin_matches:
                status = "multiple_registrations" if matches or len(plugin_matches) > 1 else "plugin_detected"
                return {"status": status, "source": "plugin"}
    except (OSError, ValueError):
        return {"status": "config_invalid"}
    if not matches:
        return {"status": "not_registered"}
    if len(matches) > 1:
        return {"status": "multiple_registrations", "source": "global"}
    config = matches[0]
    if config.get("enabled") is False or config.get("disabled") is True:
        return {"status": "disabled", "source": "global"}
    command = config.get("command")
    remote = config.get("url") or config.get("serverUrl")
    if not isinstance(command, str) or not command.strip():
        if "command" in config or not isinstance(remote, str) or not remote.strip():
            return {"status": "config_invalid", "source": "global"}
        return {"source": "global", "transport": "remote", "startup": "unverified", "status": "unverified"}
    args = config.get("args", [])
    env = config.get("env", {})
    cwd = config.get("cwd")
    if (not isinstance(args, list) or not all(isinstance(arg, str) for arg in args)
            or not isinstance(env, dict) or not all(isinstance(value, str) for value in env.values())
            or (cwd is not None and not isinstance(cwd, str))):
        return {"status": "config_invalid", "source": "global"}
    result = {"source": "global", "transport": "stdio", "startup": "unverified", "status": "unverified"}
    if probe:
        result.update(probe_browser_mcp(config))
    return result


def add_browser_mcp_report(report, clients, *, probe=False):
    checks = {
        client: inspect_browser_mcp(client, probe)
        for client in clients if client in ("codex", "antigravity")
    }
    if not checks:
        return
    report["browserMcp"] = checks
    actions = report.setdefault("onboardingActions", [])
    python = "python" if platform.system() == "Windows" else "python3"
    for client, check in checks.items():
        status = check["status"]
        if status in _BROWSER_MCP_ACTIONS:
            actions.append({
                "skill": "web-access", "client": client, "kind": "browser_mcp",
                "status": status, "optional": True, "action": _BROWSER_MCP_ACTIONS[status],
                "docsUrl": _BROWSER_MCP_DOCS,
                "extensionUrl": _BROWSER_MCP_EXTENSION,
                "guideCommand": f"{python} setup.py --browser-mcp-guide",
            })


def print_browser_mcp_report(report):
    for client, check in report.get("browserMcp", {}).items():
        print(f"  Browser MCP ({client}): {check['status']}")
        action = _BROWSER_MCP_ACTIONS.get(check["status"])
        if action:
            print(f"    {action} ({_BROWSER_MCP_DOCS})")
    guide = next((a["guideCommand"] for a in report.get("onboardingActions", [])
                  if a["kind"] == "browser_mcp"), None)
    if guide:
        print(f"  Open the step-by-step guide: {guide}")


def run_verify(
    selected_skills: list[dict[str, Any]],
    *,
    agent: str,
    user_mode: bool,
) -> dict[str, Any]:
    """Verify mounts, SKILL.md UI visibility, runtime dependencies, and local config readiness."""
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []
    errors: list[str] = []
    onboarding_actions: list[dict[str, Any]] = []

    try:
        import yaml  # noqa: F401
    except ImportError:
        yaml_check = "basic syntax only (PyYAML unavailable)"
    else:
        yaml_check = "PyYAML"
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    has_openpyxl = "openpyxl" not in missing_dependencies({"amazon-listing-upload"})
    node_ok, node_ver = check_node_version()

    if agent in ("all", "antigravity"):
        legacy_errors, legacy_warnings = inspect_antigravity_skills_json()
        errors.extend(legacy_errors)
        warnings.extend(legacy_warnings)

    copy_mode = use_managed_copy_mode()

    def _verify_agent_mount(agent_label: str, skills_dir: Path, skill_obj: dict[str, Any]) -> str:
        sname = skill_obj["name"]
        dst = skills_dir / sname
        override = skill_obj["overrides"].get(agent_label)
        expected = LOCAL_VIEWS_DIR / agent_label / sname if override else skill_obj["root"]
        if copy_mode:
            if is_reparse_or_symlink(dst) and points_into_repo(dst):
                errors.append(
                    f"[{agent_label}] {sname} at {dst} is a Windows junction/symlink "
                    f"(UI directory scanners skip junctions; re-run setup.py to migrate to a managed real directory copy)"
                )
                return "legacy_junction"
            if is_managed_copy_for_repo(dst) and (dst / "SKILL.md").is_file():
                md_err = validate_skill_md_visibility(dst / "SKILL.md")
                if md_err:
                    errors.append(f"[{agent_label}] {sname}: {md_err}")
                    return "invalid_skill_md"
                marker = read_managed_marker(dst) or {}
                repo_src_digest = compute_tree_digest(skill_obj["root"])
                expected_digest = marker.get("digest")
                with tempfile.TemporaryDirectory() as tmp:
                    source = build_agent_override_view(skill_obj, agent_label, False, base=Path(tmp)) if override else expected
                    correct = compute_tree_digest(source, allowed=skill_obj["root"]) == expected_digest
                if (
                    not correct or marker.get("agent") != agent_label or marker.get("skill") != sname
                    or marker.get("repoSourceDigest") != repo_src_digest
                    or not expected_digest
                    or compute_tree_digest(dst) != expected_digest
                ):
                    errors.append(f"[{agent_label}] {sname} managed copy mismatch")
                    warnings.append(
                        f"[{agent_label}] {sname} managed copy at {dst} is out of sync with repo (re-run setup.py to update)"
                    )
                    return "outdated_copy"
                return "ok"
            if dst.exists():
                errors.append(
                    f"[{agent_label}] {sname} at {dst} is an existing non-managed folder (not managed by repo)"
                )
                onboarding_actions.append(
                    {
                        "skill": sname,
                        "kind": "conflict_non_managed",
                        "optional": False,
                        "path": str(dst),
                        "action": f"Review existing non-managed {agent_label} folder at {dst}; check for local private data before deciding to replace.",
                    }
                )
                return "conflict_non_managed"
            errors.append(f"[{agent_label}] {sname} is missing from {skills_dir}")
            return "missing"

        if points_into_repo(dst) and (dst / "SKILL.md").is_file():
            if dst.resolve() != expected.resolve() or (override and not matches_override_view(skill_obj, agent_label, dst)):
                errors.append(f"[{agent_label}] {sname}: wrong mount target or override")
                return "wrong_target"
            md_err = validate_skill_md_visibility(dst / "SKILL.md")
            if md_err:
                errors.append(f"[{agent_label}] {sname}: {md_err}")
                return "invalid_skill_md"
            return "ok"
        if dst.exists():
            errors.append(
                f"[{agent_label}] {sname} at {dst} is an existing non-managed folder (not linked to repo)"
            )
            onboarding_actions.append(
                {
                    "skill": sname,
                    "kind": "conflict_non_managed",
                    "optional": False,
                    "path": str(dst),
                    "action": f"Review existing non-managed {agent_label} folder at {dst}; check for local private data before deciding to replace.",
                }
            )
            return "conflict_non_managed"
        errors.append(f"[{agent_label}] {sname} is missing from {skills_dir}")
        return "missing"

    for skill in selected_skills:
        name = skill["name"]
        item: dict[str, Any] = {"skill": name, "mounts": {}, "runtime": {}, "secrets": None}

        if agent in ("all", "antigravity"):
            item["mounts"]["antigravity"] = _verify_agent_mount("antigravity", ANTIGRAVITY_SKILLS_DIR, skill)
            if (ANTIGRAVITY_PLUGINS_DIR / name).is_dir():
                warnings.append(
                    f"[antigravity] legacy plugin exists for '{name}' at {ANTIGRAVITY_PLUGINS_DIR / name}"
                )
                onboarding_actions.append(
                    {
                        "skill": name,
                        "kind": "legacy_plugin",
                        "optional": False,
                        "action": f"Disable/uninstall legacy Antigravity plugin '{name}' via customization://{name} to avoid duplicates in the '/' menu.",
                    }
                )

        if agent in ("all", "codex") and (agent == "codex" or CODEX_DIR.exists() or CODEX_SKILLS_DIR.exists()):
            item["mounts"]["codex"] = _verify_agent_mount("codex", CODEX_SKILLS_DIR, skill)
            if item["mounts"]["codex"] == "ok":
                mode = _config["invocation"](CODEX_SKILLS_DIR / name, CODEX_DIR)
                item["codexInvocation"] = mode
                if mode in ("disabled", "manual-review"):
                    warnings.append(f"[codex] {name}: {mode}")
                elif name in {"amazon-ads-optimizer", "amazon-st-search-terms", "listing-generation", "skill-auditor"} and mode != "explicit":
                    errors.append(f"[codex] {name} should be explicit-only")
                elif name == "web-access" and mode == "explicit":
                    warnings.append("[codex] web-access is explicit-only, check routing")

        if agent == "claude" or (agent == "all" and CLAUDE_DIR.exists()):
            item["mounts"]["claude"] = _verify_agent_mount("claude", CLAUDE_SKILLS_DIR, skill)

        # Runtime dependency checks per skill
        if name in {"amazon-ads-optimizer", "amazon-listing-upload"}:
            item["runtime"]["python"] = py_ver
            item["runtime"]["openpyxl"] = has_openpyxl
            if sys.version_info < (3, 10):
                warnings.append(
                    f"[runtime] {name} requires Python 3.10+ (current launcher: {py_ver})"
                )
                onboarding_actions.append(
                    {
                        "skill": name,
                        "kind": "dependency",
                        "optional": False,
                        "action": f"Install Python 3.10+ (currently running {py_ver}).",
                    }
                )
            if not has_openpyxl:
                required = name == "amazon-listing-upload"
                (errors if required else warnings).append(
                    "[runtime] amazon-listing-upload requires openpyxl for template processing"
                    if required else
                    "[runtime] amazon-ads-optimizer Excel (.xlsx) input needs openpyxl (pip install openpyxl); CSV works without it"
                )
                onboarding_actions.append(
                    {
                        "skill": name,
                        "kind": "dependency",
                        "optional": not required,
                        "action": ("Install openpyxl to process listing templates." if required else
                                   "Install openpyxl if you analyze Excel (.xlsx) Amazon ad reports (CSV works without it)."),
                        "command": "python -m pip install openpyxl",
                    }
                )
        elif name == "web-access":
            item["runtime"]["node"] = node_ver
            item["runtime"]["node22Plus"] = node_ok
            if not node_ok:
                warnings.append(
                    f"[runtime] web-access CDP scripts require Node.js 22+ (detected: {node_ver})"
                )
                onboarding_actions.append(
                    {
                        "skill": name,
                        "kind": "dependency",
                        "optional": True,
                        "action": f"Install Node.js 22+ (detected: {node_ver}) if you need local CDP browser automation.",
                    }
                )
        else:
            item["runtime"]["python"] = py_ver

        # Local secrets / config readiness check (distinguishes missing vs unedited template vs configured)
        target_raw = skill["manifest"].get("localSecretsTarget")
        tpl_rel = skill["manifest"].get("localSecretsTemplate")
        if target_raw:
            secret_path = Path(target_raw).expanduser()
            template_path = (skill["root"] / tpl_rel) if tpl_rel else None
            exists = secret_path.is_file()
            sec_status, sec_hint = inspect_local_secret_status(name, secret_path, template_path)
            item["secrets"] = {"path": str(secret_path), "exists": exists, "status": sec_status}
            if sec_status == "missing":
                warnings.append(
                    f"[secrets] {name} local config not found at {secret_path} "
                    f"(run setup.py --init-secrets to create from template without overwriting)"
                )
                onboarding_actions.append(
                    {
                        "skill": name,
                        "kind": "config_missing",
                        "optional": name in {"web-access", "sync-skills"},
                        "path": str(secret_path),
                        "action": sec_hint or f"Initialize {secret_path}",
                    }
                )
            elif sec_status in {"template_default", "template_placeholder", "invalid_json", "unreadable"}:
                warnings.append(f"[config] {name} at {secret_path} is {sec_status}: {sec_hint}")
                onboarding_actions.append(
                    {
                        "skill": name,
                        "kind": sec_status,
                        "optional": name in {"web-access", "sync-skills"},
                        "path": str(secret_path),
                        "action": sec_hint or f"Configure {secret_path}",
                    }
                )

        if name == "web-access":
            item["searchApis"] = inspect_search_api_config(Path.home() / ".web-access" / "config.env")

        checks.append(item)

    if any(skill["name"] == "web-access" for skill in selected_skills) and agent in ("all", "codex"):
        context_check = inspect_codex_context_window(CODEX_DIR / "config.toml")
        warnings.append(f"[codex] context-window configuration: {context_check['status']}")
        onboarding_actions.append({
            "skill": "web-access",
            "client": "codex",
            "kind": "codex_context_window_config",
            "optional": True,
            "status": context_check["status"],
            "expectedTokens": context_check["expectedTokens"],
            "configuredTokens": context_check.get("configuredTokens"),
            "action": context_check["action"],
        })

    return {
        "ok": len(errors) == 0,
        "mode": "user" if user_mode else "maintainer",
        "repo": str(REPO_ROOT),
        "platform": platform.system(),
        "frontmatterValidation": yaml_check,
        "skills": checks,
        "onboardingActions": onboarding_actions,
        "errors": errors,
        "warnings": warnings,
    }


def print_status(all_skills: list[dict[str, Any]], as_json: bool) -> None:
    agy_links = [s["name"] for s in all_skills if is_managed_mount(ANTIGRAVITY_SKILLS_DIR / s["name"])]
    agy_legacy_errors, agy_legacy_warnings = inspect_antigravity_skills_json()
    rule_sources = collect_antigravity_rule_sources(all_skills, include_maintainer_rules=True)
    agy_rules_ok = sum(1 for fname, _ in rule_sources if (ANTIGRAVITY_RULES_DIR / fname).exists())
    codex_links = [s["name"] for s in all_skills if is_managed_mount(CODEX_SKILLS_DIR / s["name"])]
    codex_rule_ok = (
        CODEX_AGENTS_MD.is_file()
        and "# Personal Skill Management Rule" in CODEX_AGENTS_MD.read_text(encoding="utf-8", errors="replace")
    )
    claude_installed = CLAUDE_DIR.exists()
    claude_links = (
        [s["name"] for s in all_skills if is_managed_mount(CLAUDE_SKILLS_DIR / s["name"])]
        if claude_installed
        else []
    )

    if as_json:
        payload = {
            "repo": str(REPO_ROOT),
            "platform": platform.system(),
            "machine": platform.machine(),
            "skills": [
                {
                    "name": s["name"],
                    "overrides": sorted(s["overrides"].keys()),
                    "rules": sorted(s["agentRules"].keys()),
                    "localSecretsTarget": s["manifest"].get("localSecretsTarget"),
                }
                for s in all_skills
            ],
            "antigravity": {
                "mountedCount": len(agy_links),
                "mountedSkills": agy_links,
                "totalSkills": len(all_skills),
                "rulesInstalled": agy_rules_ok,
                "managedRules": sorted(
                    name for name, _ in rule_sources
                    if is_managed_antigravity_rule(ANTIGRAVITY_RULES_DIR / name, dict(rule_sources))
                ),
                "rulesTotal": len(rule_sources),
                "legacySkillsJsonErrors": agy_legacy_errors,
                "legacySkillsJsonWarnings": agy_legacy_warnings,
            },
            "codex": {
                "mountedCount": len(codex_links),
                "mountedSkills": codex_links,
                "totalSkills": len(all_skills),
                "maintainerRuleInstalled": codex_rule_ok,
                "skillDescriptions": descriptions(CODEX_DIR),
                "webRouting": CODEX_AGENTS_MD.is_file() and "# Web Access" in CODEX_AGENTS_MD.read_text(encoding="utf-8"),
            },
            "claude": {
                "installed": claude_installed,
                "mountedCount": len(claude_links),
                "mountedSkills": claude_links,
                "totalSkills": len(all_skills),
            },
        }
        for client in ("codex", "antigravity"):
            try:
                enabled, maintainer = rule_preference(client)
            except (OSError, ValueError) as exc:
                payload.setdefault("warnings", []).append(f"{client} preferences: {type(exc).__name__}")
                enabled, maintainer = None, None
            payload[client]["rulePreferences"] = {
                "rules": enabled, "maintainer": maintainer,
                "recorded": (CLIENTS[client][1] / ".agent-skills-install.json").is_file(),
            }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(f"Repository: {REPO_ROOT}")
    print(f"Platform:   {platform.system()} ({platform.machine()})")
    print(f"Skills ({len(all_skills)}):")
    for s in all_skills:
        ov = ", ".join(sorted(s["overrides"].keys())) or "none (shared SKILL.md)"
        rules_info = ", ".join(sorted(s["agentRules"].keys()))
        extra = f", rules: {rules_info}" if rules_info else ""
        print(f"  - {s['name']} (agent overrides: {ov}{extra})")

    print(
        f"\nAntigravity: skills={len(agy_links)}/{len(all_skills)} mounted ({ANTIGRAVITY_SKILLS_DIR}), "
        f"rules={agy_rules_ok}/{len(rule_sources)} installed ({ANTIGRAVITY_RULES_DIR})"
    )
    for err in agy_legacy_errors:
        print(f"  ERROR    {err}")
    for warn in agy_legacy_warnings:
        print(f"  WARN     {warn}")
    print(
        f"Codex:       skills={len(codex_links)}/{len(all_skills)} mounted, "
        f"maintainerRule={'INSTALLED' if codex_rule_ok else 'NOT INSTALLED'} ({CODEX_AGENTS_MD})"
    )
    if claude_installed:
        print(f"Claude Code: skills={len(claude_links)}/{len(all_skills)} mounted ({CLAUDE_SKILLS_DIR})")
    else:
        print("Claude Code: not installed (skipped)")


CLIENTS = {
    "codex": (CODEX_SKILLS_DIR, CODEX_DIR),
    "antigravity": (ANTIGRAVITY_SKILLS_DIR, ANTIGRAVITY_CONFIG_DIR),
    "claude": (CLAUDE_SKILLS_DIR, CLAUDE_DIR),
}


def rule_preference(client, save=None):
    """Persist consent separately from the live mount list, including --no-rules."""
    path = CLIENTS[client][1] / ".agent-skills-install.json"
    if path_entry_exists(path):
        if is_reparse_or_symlink(path) or not path.is_file():
            raise ValueError(f"Unexpected preference path: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("repository") != REPO_CANONICAL_URL
                or not isinstance(data.get("rules"), bool)
                or not isinstance(data.get("maintainer"), bool)):
            raise ValueError(f"Unknown install preferences: {path}")
        if save is None:
            return data["rules"], data["maintainer"]
    else:
        data = {"repository": REPO_CANONICAL_URL}
    if save is not None:
        data["rules"], data["maintainer"] = save
        _config["atomic"](path, json.dumps(data).encode())
        return save
    # Legacy clients: only refresh an existing managed block.
    if client == "codex" and CODEX_AGENTS_MD.is_file():
        raw = CODEX_AGENTS_MD.read_text(encoding="utf-8")
        block, end, _ = raw.partition(MANAGED_BLOCK_START)[2].partition(MANAGED_BLOCK_END)
        return bool(end and block.strip()), "# Personal Skill Management Rule" in block
    if client == "antigravity" and ANTIGRAVITY_RULES_DIR.is_dir():
        sources = collect_all_repo_antigravity_rules()
        managed = {p.name for p in ANTIGRAVITY_RULES_DIR.iterdir()
                   if is_managed_antigravity_rule(p, sources)}
        return bool(managed), "skills-management.md" in managed
    return False, False


def refresh_installed(args, skills, parser):
    requested = {n.strip() for n in args.update.split(",")} if args.update is not None else None
    plans = {}
    warnings = []
    for client, (root, _) in CLIENTS.items():
        if args.agent not in ("all", client):
            continue
        installed = [s for s in skills if is_managed_mount(root / s["name"])]
        chosen = [s for s in installed if requested is None or s["name"] in requested]
        if chosen:
            try:
                preference = rule_preference(client)
            except (OSError, ValueError) as exc:
                path = CLIENTS[client][1] / ".agent-skills-install.json"
                message = (f"Cannot read rule preferences for {client}. Repair or restore {path} "
                           f"and retry. Original file preserved ({exc}).")
                if not args.no_rules:
                    if args.json:
                        print(json.dumps({"ok": False, "error": message, "refreshed": {},
                                          "dryRun": args.dry_run}, ensure_ascii=False))
                    else:
                        print(message, file=sys.stderr)
                    return 1
                warnings.append(message)
                preference = (False, False)
            plans[client] = (installed, chosen, preference)
    found = {s["name"] for _, chosen, _ in plans.values() for s in chosen}
    if requested and requested - found:
        parser.error("Unknown or not mounted: " + ", ".join(sorted(requested - found)))
    result = {"dryRun": args.dry_run, "refreshed": {}}
    if warnings:
        result["warnings"] = warnings
        if not args.json:
            for message in warnings:
                print(message, file=sys.stderr)
    report_dependencies(result, found, args.json)
    failed = False
    for client, (installed, chosen, (rules, maintainer)) in plans.items():
        names = [s["name"] for s in chosen]
        result["refreshed"][client] = names
        report = mount_link_based_agent(client, CLIENTS[client][0], chosen, args.dry_run,
                                        False, False, args.json, incremental=True)
        result[client + "Skills"] = report
        if report.get("skippedConflicts"):
            failed = True
            continue
        if not rules or args.no_rules or not {"web-access", "sync-skills"}.intersection(names):
            continue
        if client == "codex":
            result["codexRule"] = sync_codex_rule(
                args.dry_run, False, args.json, maintainer=maintainer,
                web=any(s["name"] == "web-access" for s in installed))
        elif client == "antigravity":
            result["antigravityRules"] = sync_antigravity_rules(
                installed, include_maintainer_rules=maintainer, dry_run=args.dry_run,
                uninstall=False, quiet=args.json)
            failed |= bool(result["antigravityRules"].get("conflicts"))
    add_browser_mcp_report(result, (client for client, names in result["refreshed"].items()
                                   if "web-access" in names))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif not plans:
        print("No managed mounts found.")
    else:
        print_browser_mcp_report(result)
    return int(failed)


def main() -> int:
    configure_utf8_output()
    parser = argparse.ArgumentParser(
        description="Mount agent-skills and rules into Antigravity, Codex, and Claude Code."
    )
    parser.add_argument(
        "--agent",
        choices=["all", "antigravity", "codex", "claude"],
        default="all",
        help="Target agent to configure (default: all)",
    )
    parser.add_argument(
        "--maintainer",
        action="store_true",
        help="Maintainer mode (repo owner / fork owner): also install sync-skills and global sync rules",
    )
    parser.add_argument(
        "--user",
        action="store_true",
        help="Consumer mode (now the default; kept for backwards compatibility)",
    )
    parser.add_argument(
        "--only",
        help="Comma-separated list of specific skills to mount (e.g., listing-generation,web-access)",
    )
    parser.add_argument(
        "--init-secrets",
        action="store_true",
        help="Initialize missing local secret/config files from templates (NEVER overwrites existing files)",
    )
    parser.add_argument("--verify", action="store_true", help="Verify mounts, runtimes, and local secrets")
    parser.add_argument("--probe-browser-mcp", action="store_true",
                        help="With --verify, start the configured local Browser MCP server and check its browser connection")
    parser.add_argument("--status", action="store_true", help="Show current mount and rule status")
    parser.add_argument("--json", action="store_true", help="Output structured JSON where supported")
    parser.add_argument("--rules-only", action="store_true", help="Only install/update rules")
    parser.add_argument("--no-rules", action="store_true", help="Leave global rules and Codex description settings unchanged")
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without changing files")
    parser.add_argument("--force", action="store_true", help="Replace existing non-managed links/folders")
    parser.add_argument("--uninstall", action="store_true", help="Remove mounts and rules managed by this repo")

    refresh = parser.add_mutually_exclusive_group()
    refresh.add_argument("--update", metavar="NAMES", help="Refresh selected existing mounts without pruning")
    refresh.add_argument("--refresh-installed", action="store_true", help="Refresh each client's existing mounts")
    refresh.add_argument("--browser-mcp-guide", action="store_true", help="Open the Browser MCP setup guide")
    parser.add_argument("--install-deps", choices=("node", "openpyxl"),
                        help="Install one approved dependency and verify it")
    args = parser.parse_args()
    if args.install_deps:
        if any((args.only is not None, args.maintainer, args.user, args.uninstall, args.rules_only,
                args.init_secrets, args.force, args.verify, args.status, args.probe_browser_mcp,
                args.dry_run, args.no_rules, args.json, args.agent != "all", args.update is not None,
                args.refresh_installed, args.browser_mcp_guide)):
            parser.error("--install-deps is a standalone command")
        return install_dependency(args.install_deps)
    if args.browser_mcp_guide:
        if any((args.only, args.maintainer, args.user, args.uninstall, args.rules_only,
                args.init_secrets, args.force, args.verify, args.status, args.probe_browser_mcp,
                args.dry_run, args.no_rules, args.json, args.agent != "all")):
            parser.error("--browser-mcp-guide is a standalone command")
        return open_browser_mcp_guide()
    if args.probe_browser_mcp and (not args.verify or args.dry_run or args.status):
        parser.error("--probe-browser-mcp requires --verify without --dry-run or --status")
    try:
        all_skills = discover_skills()
    except (OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "errors": [str(exc)]}))
            return 1
        parser.error(str(exc))

    if args.update is not None or args.refresh_installed:
        if any((args.only is not None, args.maintainer, args.user, args.uninstall, args.rules_only,
                args.init_secrets, args.force, args.verify, args.status)):
            parser.error("Refresh accepts only --agent, --dry-run, --no-rules and --json")
        return refresh_installed(args, all_skills, parser)

    if args.only is not None and not any(part.strip() for part in args.only.split(",")):
        parser.error("--only requires a non-empty list")
    if args.only and args.uninstall:
        parser.error("--uninstall removes all managed mounts for the chosen agent. Do not combine with --only.")
    if args.status:
        print_status(all_skills, as_json=args.json)
        return 0

    maintainer_mode = bool(args.maintainer and not args.user)
    selected_skills, excluded_names = select_skills(
        all_skills, maintainer_mode=maintainer_mode, only_arg=args.only
    )
    selected_names = {s["name"] for s in selected_skills}
    include_maintainer_rules = maintainer_mode or ("sync-skills" in selected_names)

    web = "web-access" in selected_names
    only_opt_in = bool(selected_skills) and all(s["manifest"].get("optInOnly") for s in selected_skills)
    manage_rules = not args.no_rules and (not only_opt_in or args.uninstall)
    if args.only and not (args.verify or args.rules_only or only_opt_in):
        for client, (root, _) in CLIENTS.items():
            if args.agent in ("all", client) and root.is_dir():
                if any(p.name not in selected_names and is_managed_mount(p) for p in root.iterdir()):
                    parser.error("--only would prune existing mounts. Use --update or include all installed names.")
    if args.verify:
        result = run_verify(
            selected_skills, agent=args.agent, user_mode=not include_maintainer_rules
        )
        if args.agent in ("all", "codex"):
            status = descriptions(CODEX_DIR)
            result["codexSkillDescriptions"] = status
            if status != "included":
                result["warnings"].append(f"Codex skill descriptions: {status}. Optional: [features] omit_skill_descriptions = false")
            if manage_rules:
                body = codex_body(include_maintainer_rules, web)
                content = CODEX_AGENTS_MD.read_text(encoding="utf-8") if CODEX_AGENTS_MD.is_file() else ""
                if body and f"{MANAGED_BLOCK_START}\n{body}\n{MANAGED_BLOCK_END}" not in content:
                    result["errors"].append("Codex global rules missing or outdated")
        if manage_rules and args.agent in ("all", "antigravity"):
            for name, src in collect_antigravity_rule_sources(selected_skills, include_maintainer_rules=include_maintainer_rules):
                dst = ANTIGRAVITY_RULES_DIR / name
                if not dst.is_file() or dst.read_bytes() != src.read_bytes():
                    result["errors"].append(f"Antigravity rule missing or outdated: {name}")
        if web:
            add_browser_mcp_report(result, (c for c in CLIENTS if args.agent in ("all", c)),
                                   probe=args.probe_browser_mcp)
        result["ok"] = not result["errors"]
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"Verify mode: {result['mode']} ({len(result['skills'])} skill(s))")
            print("Frontmatter validation:", result["frontmatterValidation"])
            for item in result["skills"]:
                mounts = ", ".join(f"{k}={v}" for k, v in item["mounts"].items())
                print(f"  - {item['skill']}: {mounts}")
            print_browser_mcp_report(result)
            if result["warnings"]:
                print(f"\nWarnings ({len(result['warnings'])}):")
                for w in result["warnings"]:
                    print(f"  WARN  {w}")
            other_actions = [a for a in result["onboardingActions"] if a["kind"] != "browser_mcp"]
            if other_actions:
                print(f"\nSetup actions ({len(other_actions)}):")
                for act in other_actions:
                    opt = " (optional)" if act.get("optional") else ""
                    cmd_hint = f" | cmd: {act['command']}" if act.get("command") else ""
                    print(f"  TODO  [{act['skill']}] {act['action']}{opt}{cmd_hint}")
            if result["errors"]:
                print(f"\nErrors ({len(result['errors'])}):")
                for e in result["errors"]:
                    print(f"  FAIL  {e}")
            else:
                print("\nVerify PASSED.")
        return 0 if result["ok"] else 1

    quiet = args.json
    summary: dict[str, Any] = {
        "mode": "maintainer" if include_maintainer_rules else "user",
        "dryRun": args.dry_run,
        "selectedSkills": [s["name"] for s in selected_skills],
        "excludedSkills": excluded_names,
    }

    def for_target(target):
        if args.only or args.uninstall:
            return selected_skills
        return selected_skills + [
            skill for skill in all_skills
            if skill["manifest"].get("optInOnly", False)
            and is_managed_mount(target / skill["name"])
        ]

    if not args.dry_run and not only_opt_in and not args.uninstall:
        for client in ("codex", "antigravity"):
            if args.agent in ("all", client):
                rule_preference(client)  # Validate the state file before mutating mounts.

    if not args.rules_only:
        if args.agent in ("all", "antigravity"):
            summary["antigravitySkills"] = mount_antigravity_skills(
                for_target(ANTIGRAVITY_SKILLS_DIR),
                excluded_names,
                dry_run=args.dry_run,
                force=args.force,
                uninstall=args.uninstall,
                quiet=quiet,
            )
        if args.agent in ("all", "codex"):
            summary["codexSkills"] = mount_link_based_agent(
                "codex",
                CODEX_SKILLS_DIR,
                for_target(CODEX_SKILLS_DIR),
                dry_run=args.dry_run,
                force=args.force,
                uninstall=args.uninstall,
                quiet=quiet,
            )
        if args.agent == "claude" or (args.agent == "all" and CLAUDE_DIR.exists()):
            summary["claudeSkills"] = mount_link_based_agent(
                "claude",
                CLAUDE_SKILLS_DIR,
                for_target(CLAUDE_SKILLS_DIR),
                dry_run=args.dry_run,
                force=args.force,
                uninstall=args.uninstall,
                quiet=quiet,
            )

    if manage_rules:
        def web_conflict(client):
            skipped = summary.get(client + "Skills", {}).get("skippedConflicts", [])
            return any(Path(item).name == "web-access" for item in skipped)

        if args.agent in ("all", "antigravity") and not web_conflict("antigravity"):
            summary["antigravityRules"] = sync_antigravity_rules(
                selected_skills,
                include_maintainer_rules=include_maintainer_rules,
                dry_run=args.dry_run,
                uninstall=args.uninstall,
                quiet=quiet,
            )
        if args.agent in ("all", "codex") and not web_conflict("codex"):
            summary["codexRule"] = sync_codex_rule(
                dry_run=args.dry_run, uninstall=args.uninstall, quiet=quiet,
                maintainer=include_maintainer_rules, web=web
            )
            action = "restore" if args.uninstall else ("apply" if maintainer_mode else "check")
            status = descriptions(CODEX_DIR, action, args.dry_run)
            summary["codexSkillDescriptions"] = status
            if not quiet:
                print(f"  Codex skill descriptions: {status}")
                if status in ("default", "omitted"):
                    print("  Optional: set [features] omit_skill_descriptions = false in config.toml")
                if status in ("manual-review", "changed-since-install", "requires-python-3.11"):
                    print("  Configuration unchanged. Check config.toml and local backups.")

    if not args.dry_run and not only_opt_in:
        for client in ("codex", "antigravity"):
            if args.agent not in ("all", client):
                continue
            if summary.get(client + "Skills", {}).get("skippedConflicts"):
                continue
            if args.uninstall and not args.rules_only:
                continue
            # Rules-only operations must not create a missing client profile.
            if not CLIENTS[client][1].is_dir() and not any(
                summary.get(client + "Skills", {}).get(key) for key in ("mounted", "updated", "ok")
            ):
                continue
            if not args.rules_only or manage_rules:
                rule_preference(client, (manage_rules and not args.uninstall, include_maintainer_rules))

    if args.init_secrets and not args.uninstall:
        summary["secretsInit"] = init_missing_secrets(
            selected_skills, dry_run=args.dry_run, quiet=quiet
        )

    if not args.uninstall and not args.rules_only:
        report_dependencies(summary, selected_names, quiet)
    if web and not args.uninstall and not args.rules_only:
        add_browser_mcp_report(summary, (c for c in CLIENTS if args.agent in ("all", c)))
        summary["searchApis"] = inspect_search_api_config(Path.home() / ".web-access" / "config.env")
        if args.agent in ("all", "codex"):
            context_check = inspect_codex_context_window(CODEX_DIR / "config.toml")
            summary["codexContextWindow"] = context_check
            if not quiet:
                print(f"  Codex context-window configuration: {context_check['status']}")
                print(f"    {context_check['action']}")
    summary["ok"] = not any(
        isinstance(v, dict) and (v.get("skippedConflicts") or v.get("conflicts"))
        for v in summary.values()
    )
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print_browser_mcp_report(summary)
        print("\nDone." if summary["ok"] else "\nMount or rule conflicts. Review and back up conflicting paths before retrying.")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
