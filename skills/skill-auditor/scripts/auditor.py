#!/usr/bin/env python3
"""Zero-token skill auditor helper: repo overview, skill map, AST script slicer,
rule-file dependency/pair map, hotspot radar, and hash-tracked audit ledger.

Pure Python 3 standard library implementation for macOS, Windows, and Linux.
"""

from __future__ import annotations

import argparse
import os
import tempfile
from contextlib import contextmanager
import ast
import hashlib
import io
import tokenize
from functools import lru_cache
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER_PATH = SKILL_ROOT / "ledger.json"
MANAGED_COPY_MARKER = ".agent-skills-managed.json"

MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
BACKTICK_PATH_RE = re.compile(
    r"`((?:scripts|references|templates|platforms|agents)/[A-Za-z0-9_./-]+)`"
)
CLI_FLAG_RE = re.compile(r"`(--[a-z][a-z0-9-]{2,})`")
HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
JS_DECL_RE = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\s+([A-Za-z_$][A-Za-z0-9_$]*)|class\s+([A-Za-z_$][A-Za-z0-9_$]*))\b"
)
JS_EMPTY_CATCH_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?:/\*[^*]*\*/\s*)?\}")
TODO_RE = re.compile(r"\b(?:TODO|FIXME|HACK|XXX)\b")

# Privacy guardrail for ledger notes (public repo safety)
LEDGER_FORBIDDEN_PATTERNS = [
    ("hardcoded macOS user path", re.compile(r"/Users/[A-Za-z0-9._-]+/")),
    ("hardcoded Linux user path", re.compile(r"/home/[A-Za-z0-9._-]+/")),
    ("hardcoded Windows user path", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9._-]+[\\/]")),
    ("secret token pattern", re.compile(r"\b(?:sk-|ghp_|gho_|github_pat_|AKIA|AIza)")),
    ("possible personal email", re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
]

EXAMPLE_PATH_MARKERS = ("<", ">", "*", "foo", "bar", "example", "demo", "...")

# Bilingual directive specificity markers (inspired by agent-ecosystem/skill-validator)
STRONG_DIRECTIVE_EN_RE = re.compile(
    r"\b(?:must(?:\s+not)?|never|always|strictly|required|forbidden|prohibited|do\s+not|don't|hard\s+stop|critical)\b",
    re.IGNORECASE,
)
STRONG_DIRECTIVE_ZH_RE = re.compile(r"(?:必须|严禁|禁止|不得|绝不|务必|硬性|一律|强制|不可|不要)")
WEAK_ADVISORY_EN_RE = re.compile(
    r"\b(?:may|might|could|consider|optional(?:ly)?|recommended|suggested|prefer|try\s+to|if\s+possible)\b",
    re.IGNORECASE,
)
WEAK_ADVISORY_ZH_RE = re.compile(r"(?:可以|建议|可选|尽量|酌情|推荐|一般|通常|按需)")

MANUAL_ONLY_DESC_RE = re.compile(
    r"(?:manually\s+selected\s+only|use\s+only\s+when\s+the\s+user\s+explicitly|never\s+invoke\s+implicitly|"
    r"do\s+not\s+invoke\s+implicitly|仅在用户明确调用|仅手动触发)",
    re.IGNORECASE,
)
NEGATIVE_TRIGGER_CLAUSE_RE = re.compile(
    r"(?:do\s+not\s+invoke|never\s+invoke|纯离线处理不自动触发|不自动触发)",
    re.IGNORECASE,
)
SLASH_DOLLAR_CMD_RE = re.compile(r"[/$][a-z0-9][a-z0-9_-]*", re.IGNORECASE)
EN_TERM_RE = re.compile(r"[a-z][a-z0-9-]{2,}", re.IGNORECASE)
ZH_SEGMENT_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
ZH_PARTICLE_SPLIT_RE = re.compile(r"[的和与或时在为对等将把被仅只也不及并]")

TRIGGER_STOP_EN = {
    "the", "and", "for", "with", "when", "use", "only", "user", "asks", "ask",
    "explicitly", "invokes", "invoke", "selects", "select", "names", "manually",
    "selected", "skill", "skills", "from", "that", "this", "into", "file", "files",
    "data", "including", "strict", "control", "first", "run", "multi", "new", "via",
    "more", "less", "also", "other", "specified", "through", "local", "all", "any",
    "not", "never", "always", "based", "using", "tool", "tools", "mode", "modes",
    "trigger", "check", "checks", "checking", "rules", "rule",
}
TRIGGER_STOP_ZH = {
    "用户", "明确", "调用", "要求", "执行", "支持", "生成", "处理", "使用", "相关",
    "模式", "低频", "完整", "规则", "需要", "直接", "选择", "自动", "触发", "手动",
    "检查", "文件", "内容", "操作",
}


def configure_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def resolve_repo_dir(cli_repo: str | None) -> Path:
    if cli_repo:
        return Path(cli_repo).expanduser().resolve()
    cur = Path(__file__).resolve().parent
    for parent in [cur, *cur.parents]:
        if (parent / ".git").exists() and (parent / "skills").is_dir():
            return parent
    marker = SKILL_ROOT / MANAGED_COPY_MARKER
    if marker.is_file():
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
            raw = data.get("repoRoot") if isinstance(data, dict) else None
            if isinstance(raw, str) and raw.strip():
                cand = Path(raw.strip()).expanduser().resolve()
                if (cand / "skills").is_dir():
                    return cand
        except (OSError, json.JSONDecodeError):
            pass
    return SKILL_ROOT.parent.parent


def estimate_tokens(text: str) -> int:
    """Rough cross-lingual (CJK + English) token estimate without external tokenizers."""
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(cjk * 0.75 + other / 3.8))


def detect_manual_only(skill_dir: Path, description: str) -> bool:
    """Detect whether a skill is guarded against implicit auto-triggering."""
    openai_yaml = skill_dir / "agents" / "openai.yaml"
    if openai_yaml.is_file():
        ytext = openai_yaml.read_text(encoding="utf-8", errors="replace")
        if re.search(r"allow_implicit_invocation\s*:\s*false\b", ytext, re.IGNORECASE):
            return True
    manifest_path = skill_dir / "skill.manifest.json"
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8", errors="replace"))
            if manifest.get("manualInvocationOnly") is True:
                return True
        except (OSError, json.JSONDecodeError):
            pass
    return bool(MANUAL_ONLY_DESC_RE.search(description or ""))


def extract_trigger_terms(description: str) -> set[str]:
    """Extract normalized bilingual trigger keywords from a skill description, excluding anti-trigger clauses."""
    if not description:
        return set()
    kept_clauses: list[str] = []
    for clause in re.split(r"[.。;；\n]+", description):
        c = clause.strip()
        if not c or NEGATIVE_TRIGGER_CLAUSE_RE.search(c):
            continue
        kept_clauses.append(c)
    cleaned = SLASH_DOLLAR_CMD_RE.sub(" ", " ".join(kept_clauses))

    terms: set[str] = set()
    for raw in EN_TERM_RE.findall(cleaned.lower()):
        parts = [p for p in raw.split("-") if len(p) >= 3]
        for tok in ([raw] if "-" in raw else []) + parts:
            if tok not in TRIGGER_STOP_EN and not tok.isdigit():
                terms.add(tok)
    for seg in ZH_SEGMENT_RE.findall(cleaned):
        for chunk in ZH_PARTICLE_SPLIT_RE.split(seg):
            chunk = chunk.strip()
            if len(chunk) < 2:
                continue
            if len(chunk) <= 4:
                if chunk not in TRIGGER_STOP_ZH:
                    terms.add(chunk)
            else:
                for i in range(0, len(chunk) - 1):
                    bg = chunk[i : i + 2]
                    if bg not in TRIGGER_STOP_ZH:
                        terms.add(bg)
    return terms


def detect_trigger_overlaps(skill_maps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect cross-skill description overlap (action-at-a-distance / trigger hijacking risk)."""
    term_sets = {m["skill"]: extract_trigger_terms(m.get("description", "")) for m in skill_maps}
    manual_flags = {m["skill"]: bool(m.get("manualOnly", False)) for m in skill_maps}
    names = [m["skill"] for m in skill_maps]
    overlaps: list[dict[str, Any]] = []

    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            ta, tb = term_sets[a], term_sets[b]
            if not ta or not tb:
                continue
            shared = sorted(ta & tb)
            union_len = len(ta | tb)
            jaccard = round(len(shared) / union_len, 2) if union_len else 0.0
            if len(shared) < 3 and not (len(shared) >= 2 and jaccard >= 0.15):
                continue
            ma, mb = manual_flags[a], manual_flags[b]
            if not ma and not mb:
                risk = "high"
            elif ma and mb:
                risk = "low-manual"
            else:
                risk = "medium"
            overlaps.append(
                {
                    "pair": f"{a} <-> {b}",
                    "skills": [a, b],
                    "modes": [
                        "manual" if ma else "auto",
                        "manual" if mb else "auto",
                    ],
                    "risk": risk,
                    "jaccard": jaccard,
                    "sharedTerms": shared[:10],
                    "sharedCount": len(shared),
                }
            )

    risk_order = {"high": 0, "medium": 1, "low-manual": 2}
    overlaps.sort(key=lambda x: (risk_order.get(x["risk"], 9), -x["sharedCount"], -x["jaccard"]))
    return overlaps


def analyze_rule_specificity(text: str) -> dict[str, Any]:
    """Compute bilingual directive specificity (strong vs weak wording) and fenced-code ratio."""
    lines = source_lines(text)
    start_idx = 0
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                start_idx = idx + 1
                break
    body_lines = lines[start_idx:]
    total_body = max(1, len(body_lines))
    in_fence = False
    code_lines = 0
    prose_lines: list[str] = []

    for ln in body_lines:
        if ln.strip().startswith("```"):
            in_fence = not in_fence
            code_lines += 1
            continue
        if in_fence:
            code_lines += 1
        else:
            prose_lines.append(ln)

    prose = "\n".join(prose_lines)
    strong = len(STRONG_DIRECTIVE_EN_RE.findall(prose)) + len(STRONG_DIRECTIVE_ZH_RE.findall(prose))
    weak = len(WEAK_ADVISORY_EN_RE.findall(prose)) + len(WEAK_ADVISORY_ZH_RE.findall(prose))
    total_markers = strong + weak
    specificity = round(strong / total_markers, 2) if total_markers > 0 else None
    code_ratio = round(code_lines / total_body, 2)
    vague_signal = bool(total_markers >= 6 and specificity is not None and specificity < 0.45)
    return {
        "strongMarkers": strong,
        "weakMarkers": weak,
        "directiveSpecificity": specificity,
        "codeRatio": code_ratio,
        "vagueSignal": vague_signal,
    }


def sha256_short(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def normalize_line_range(line_range: str | None) -> str | None:
    if line_range is None or not line_range.strip():
        return None
    m = re.fullmatch(r"[Ll]?(\d+)\s*-\s*[Ll]?(\d+)", line_range.strip())
    if not m:
        raise SystemExit(
            f"ERROR: Invalid --lines range '{line_range}'. Use START-END (e.g. 1-480)."
        )
    start, end = int(m.group(1)), int(m.group(2))
    if start < 1 or end < start:
        raise SystemExit(
            f"ERROR: Invalid --lines range '{line_range}'. Expected 1 <= START <= END."
        )
    return f"{start}-{end}"


def hash_file_or_range(file_path: Path, line_range: str | None = None) -> str | None:
    if not file_path.is_file():
        return None
    try:
        text = file_path.read_text(encoding="utf-8")
    except UnicodeError as exc:
        raise SystemExit("ERROR: Non-UTF-8 audit input. Convert it before reviewing.") from exc
    return hash_source(text, line_range)


def source_lines(text):
    return text.removesuffix("\n").split("\n") if text else []


def hash_source(text, line_range):
    if line_range:
        m = re.fullmatch(r"[Ll]?(\d+)\s*-\s*[Ll]?(\d+)", line_range.strip())
        if not m:
            return None
        start, end = int(m.group(1)), int(m.group(2))
        lines = source_lines(text)
        if not 1 <= start <= end <= len(lines):
            return None
        snippet = "\n".join(lines[start - 1:end])
        return sha256_short(snippet.encode("utf-8")) if snippet.strip() else None
    return sha256_short(text.encode("utf-8"))


def normalize_repo_file_path(repo: Path, raw_path: str) -> str:
    """Validate and normalize a repo-relative file path for ledger hash tracking."""
    validate_public_note(raw_path)
    norm = raw_path.strip().replace("\\", "/")
    if not norm:
        raise SystemExit("ERROR: Empty file path in --files.")
    if norm.startswith("/") or norm.startswith("//") or re.match(r"^[A-Za-z]:", norm):
        raise SystemExit(
            f"ERROR: --files must use repo-relative paths (e.g. skills/<skill>/...), got absolute path: {raw_path}"
        )
    repo_resolved = repo.resolve()
    full = (repo_resolved / norm).resolve()
    try:
        rel = full.relative_to(repo_resolved).as_posix()
    except ValueError:
        raise SystemExit(f"ERROR: --files path escapes repository root: {raw_path}")
    if not full.is_file():
        raise SystemExit(
            f"ERROR: Tracked file not found in repository: {rel} "
            f"(use repo-relative path like skills/<skill>/...)"
        )
    return rel


def compute_target_hash(repo: Path, files: list[str], line_range: str | None = None) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        full = repo / rel
        digest = hash_file_or_range(full, line_range if len(files) == 1 else None) or "MISSING"
        h.update(f"{rel}:{digest}\n".encode("utf-8"))
    return h.hexdigest()[:12]


def parse_frontmatter(md_text: str) -> dict[str, str]:
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}
    result: dict[str, str] = {}
    cur_key: str | None = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal cur_key, buf
        if cur_key is not None and buf:
            result[cur_key] = " ".join(x.strip() for x in buf if x.strip())
        cur_key = None
        buf = []

    for line in lines[1:end_idx]:
        if cur_key is not None and (line.startswith(" ") or line.startswith("\t")):
            buf.append(line)
            continue
        flush()
        if line.startswith((" ", "\t")):
            continue
        if not line.strip() or line.strip().startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if v in (">", ">-", "|", "|-"):
            cur_key = k
            result[k] = ""
        else:
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            result[k] = v
    flush()
    return result


def is_test_script(path: Path) -> bool:
    name = path.name
    return (".test." in name or ".spec." in name or name.startswith("test_")
            or name.endswith("_test.py") or name == "selftest.py")


def production_scripts(skill: Path):
    for root in [skill / "scripts", *sorted(skill.glob("agents/*/scripts"))]:
        yield from scripts_in(skill, root)


def scripts_in(skill, root):
    ignored = {"tests", "test", "fixtures", "vendor", "node_modules", "dist", "build", "generated", "__pycache__"}
    for p in sorted(root.rglob("*")):
        if any(x in ignored or x.startswith(".") for x in p.relative_to(root).parts):
            continue
        if (p.suffix.lower() in {".py", ".js", ".mjs"} and p.is_file()
                and not is_test_script(p) and p.resolve().is_relative_to(skill.resolve())):
            yield p


def valid_scope(repo, skill, kind, target, files, span):
    if not files or any(not (repo / f).resolve().is_relative_to(repo.resolve()) for f in files):
        return False
    if span and (len(files) != 1 or not hash_file_or_range(repo / files[0], span)):
        return False
    prefix = f"skills/{skill}/"
    if kind == "rule-pair":
        parts = [x.strip() for x in target.split("<->")]
        return (not span and len(parts) == len(set(parts)) == 2
                and sorted(files) == sorted(prefix + x for x in parts))
    if kind == "rule-file":
        return files == [prefix + target]
    if kind == "script-block":
        path, _, block = target.rpartition(":")
        return bool(span and re.fullmatch(r"B[1-9]\d*|L\d+-\d+", block)
                    and files == [prefix + path] and (block.startswith("B") or block == "L" + span))
    return kind == "lens"


def load_ledger(ledger_path: Path) -> dict[str, Any]:
    if not ledger_path.is_file():
        return {"schemaVersion": 1, "skills": {}}
    try:
        data = json.loads(ledger_path.read_text(encoding="utf-8"))
        if (isinstance(data, dict) and isinstance(data.get("skills"), dict)
                and type(data.get("schemaVersion", 1)) is int and data.get("schemaVersion", 1) in (1, 2)):
            for bucket in data["skills"].values():
                if (not isinstance(bucket, dict) or not isinstance(bucket.get("entries", {}), dict)
                        or not isinstance(bucket.get("deferred", []), list)):
                    raise ValueError("Invalid ledger bucket")
                for item in bucket.get("entries", {}).values():
                    if (not isinstance(item, dict) or not isinstance(item.get("files"), list)
                            or not all(isinstance(f, str) for f in item["files"])
                            or not all(isinstance(item.get(k), str) for k in ("kind", "target", "hash"))
                            or (item.get("lines") is not None and (not isinstance(item["lines"], str)
                                or not re.fullmatch(r"[1-9]\d*-[1-9]\d*", item["lines"])))
                            or any(not isinstance(item.get(k, ""), str)
                                   for k in ("auditedAt", "baseRevision", "anchor"))
                            or not isinstance(item.get("symbols", []), list)
                            or any(not isinstance(sym, dict) or not isinstance(sym.get("name"), str)
                                   or not isinstance(sym.get("hash"), str)
                                   or not all(type(sym.get(k)) is int for k in ("start", "end"))
                                   for sym in item.get("symbols", []))):
                        raise ValueError("Invalid ledger entry")
                seen = set()
                for task in bucket.get("deferred", []):
                    if (not isinstance(task, dict)
                            or not all(isinstance(task.get(k), str) and task[k].strip()
                                       for k in ("id", "severity", "summary", "target"))
                            or not isinstance(task.get("files"), list)
                            or any(not isinstance(f, str) for f in task["files"])
                            or task["id"] in seen):
                        raise ValueError("Invalid deferred item or duplicate ID")
                    seen.add(task["id"])
            return data
    except (OSError, ValueError) as exc:
        raise SystemExit(f"ERROR: Cannot load ledger: {exc}") from exc
    raise SystemExit("ERROR: Invalid ledger structure, refusing to overwrite.")


def save_ledger(ledger_path: Path, data: dict[str, Any]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=ledger_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(name, ledger_path)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def ledger_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise SystemExit("Refusing to write through a ledger link")
    lock = path.with_name(path.name + ".local.lock")
    with lock.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def evaluate_ledger_entries(repo: Path, ledger: dict[str, Any], skill_name: str) -> dict[str, Any]:
    skill_data = ledger.get("skills", {}).get(skill_name, {})
    entries = skill_data.get("entries", {})
    deferred = skill_data.get("deferred", [])
    fresh: list[dict[str, Any]] = []
    stale: list[dict[str, Any]] = []
    for key, entry in sorted(entries.items()):
        files = entry.get("files", [])
        line_range = entry.get("lines")
        recorded_hash = entry.get("hash", "")
        all_exist = valid_scope(repo, skill_name, entry.get("kind"), entry.get("target", ""), files, line_range)
        all_exist = all_exist and all((repo / rel).is_file() for rel in files)
        current_hash = compute_target_hash(repo, files, line_range) if all_exist else ""
        item = {
            "key": key,
            "kind": entry.get("kind"),
            "target": entry.get("target"),
            "status": entry.get("status"),
            "auditedAt": entry.get("auditedAt"),
            "files": files,
            "lines": line_range,
            "note": entry.get("note", ""),
            "recordedHash": recorded_hash,
            "hash": recorded_hash,
            "symbols": entry.get("symbols"),
            "baseRevision": entry.get("baseRevision"),
            "anchor": entry.get("anchor"),
            "currentHash": current_hash,
            "fresh": all_exist and bool(recorded_hash) and recorded_hash == current_hash,
        }
        if item["fresh"]:
            fresh.append(item)
        else:
            stale.append(item)
    open_deferred = [d for d in deferred if d.get("status", "open") == "open"]
    return {"fresh": fresh, "stale": stale, "openDeferred": open_deferred}


def extract_doc_references(skill_dir: Path, doc_path: Path) -> tuple[list[str], list[str]]:
    """Extract (resolved_relative_refs, broken_refs) from a Markdown file inside skill_dir."""
    text = doc_path.read_text(encoding="utf-8", errors="replace")
    resolved: set[str] = set()
    broken: set[str] = set()
    doc_dir = doc_path.parent

    # An overlay is mounted over the shared tree at the same relative path.
    parts = doc_dir.relative_to(skill_dir).parts
    # Targets are resolved below. Compare against the same canonical path form
    # even when the caller supplies a Windows short path or a parent segment.
    canonical_root = skill_dir.resolve()
    roots = [doc_dir]
    if len(parts) >= 2 and parts[0] == "agents":
        roots.append(skill_dir.joinpath(*parts[2:]))
    roots.append(skill_dir)

    # Strip fenced code blocks to avoid false positives from example snippets
    in_fence = False
    clean_lines: list[str] = []
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            clean_lines.append(line)
    clean_text = "\n".join(clean_lines)

    candidates: list[tuple[str, bool]] = []
    # Inline examples of rendered links are not repository references.
    prose = re.sub(r"`[^`\n]*`", "", clean_text)
    for m in MD_LINK_RE.finditer(prose):
        raw = m.group(1).split("#", 1)[0].split("?", 1)[0].strip()
        if raw and not raw.startswith(("http://", "https://", "mailto:", "customization://")):
            candidates.append((raw, True))
    for m in BACKTICK_PATH_RE.finditer(clean_text):
        raw = m.group(1).rstrip(".,:;")
        candidates.append((raw, False))

    for raw, is_md_link in candidates:
        if any(marker in raw for marker in ("<", ">", "*", "...")) or (not is_md_link and Path(raw).stem in {"foo", "bar", "example", "demo"}):
            continue
        if raw.endswith("/"):
            target_dir = (doc_dir / raw).resolve() if is_md_link else (skill_dir / raw).resolve()
            if target_dir.is_dir():
                try:
                    resolved.add(target_dir.relative_to(canonical_root).as_posix() + "/")
                except ValueError:
                    pass
            elif is_md_link:
                broken.add(raw)
            continue

        target = None
        for root in roots:
            cand = (root / raw).resolve()
            if cand.exists():
                target = cand
                break
        if target is not None:
            try:
                resolved.add(target.relative_to(canonical_root).as_posix())
            except ValueError:
                pass
        else:
            if is_md_link or "/" in raw:
                broken.add(raw)

    return sorted(resolved), sorted(broken)


def collect_test_corpus(skill_dir: Path) -> str:
    parts: list[str] = []
    for p in skill_dir.rglob("*"):
        if (p.is_file() and is_test_script(p) and "__pycache__" not in p.parts
                and p.resolve().is_relative_to(skill_dir.resolve())):
            parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def max_ast_nesting(node: ast.AST, depth: int = 0) -> int:
    nest_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)
    cur = depth + 1 if isinstance(node, nest_types) else depth
    best = cur
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        best = max(best, max_ast_nesting(child, cur))
    return best


@lru_cache(maxsize=24)
def parse_python(text: str):
    return ast.parse(text)


def js_markers(text):
    """Conservative JS comment scanner. Ignore quoted strings and template literals."""
    pattern = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?\*/""", re.S)
    for match in pattern.finditer(text):
        if match[0].startswith("/"):
            for offset, line in enumerate(match[0].splitlines()):
                if TODO_RE.search(line):
                    yield 1 + text.count("\n", 0, match.start()) + offset, line.strip()[:80]


def analyze_python_script(script_path: Path, test_corpus: str, chunk_lines: int = 500) -> dict[str, Any]:
    text = script_path.read_text(encoding="utf-8-sig", errors="replace")
    lines = source_lines(text)
    total_lines = len(lines)
    hotspots: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []

    try:
        tree = parse_python(text)
    except SyntaxError as exc:
        return {
            "totalLines": total_lines,
            "parseError": f"SyntaxError at line {exc.lineno}: {exc.msg}",
            "symbols": [],
            "blocks": [],
            "hotspots": [{"kind": "syntax-error", "line": exc.lineno or 1, "detail": str(exc.msg)}],
        }

    # Find swallowed exceptions across entire AST
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            is_bare_or_broad = node.type is None or (
                isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}
            )
            is_pass_only = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
            if is_pass_only and is_bare_or_broad:
                hotspots.append(
                    {
                        "kind": "swallowed-exception",
                        "line": node.lineno,
                        "detail": "broad except ...: pass",
                    }
                )

    if TODO_RE.search(text):
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT and TODO_RE.search(token.string):
                hotspots.append({"kind": "todo-marker", "line": token.start[0], "detail": token.string[:80]})

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = min([node.lineno] + [d.lineno for d in node.decorator_list])
            end = getattr(node, "end_lineno", start)
            length = end - start + 1
            nesting = max_ast_nesting(node) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else 0
            kind = "class" if isinstance(node, ast.ClassDef) else "func"
            in_tests = bool(test_corpus) and (node.name in test_corpus)
            sym = {
                "name": node.name,
                "kind": kind,
                "start": start,
                "end": end,
                "lines": length,
                "nesting": nesting,
                "mentionedInTests": in_tests,
            }
            symbols.append(sym)
            if length > 120:
                hotspots.append(
                    {
                        "kind": "long-function",
                        "line": start,
                        "detail": f"{node.name}() is {length} lines (L{start}-L{end})",
                    }
                )
            if nesting >= 5:
                hotspots.append(
                    {
                        "kind": "deep-nesting",
                        "line": start,
                        "detail": f"{node.name}() nesting depth={nesting}",
                    }
                )

    blocks = build_blocks_from_symbols(lines, symbols, hotspots, chunk_lines=chunk_lines)
    untested_funcs = [
        s["name"]
        for s in symbols
        if s["kind"] == "func"
        and not s["name"].startswith("_")
        and s["name"] != "main"
        and not s["mentionedInTests"]
        and s["lines"] >= 15
    ]
    return {
        "totalLines": total_lines,
        "symbolCount": len(symbols),
        "symbols": symbols,
        "blocks": blocks,
        "hotspots": sorted(hotspots, key=lambda x: x["line"]),
        "untestedFunctionsSample": untested_funcs[:20],
        "untestedFunctionCount": len(untested_funcs),
    }


def analyze_js_script(script_path: Path, test_corpus: str, chunk_lines: int = 500) -> dict[str, Any]:
    text = script_path.read_text(encoding="utf-8", errors="replace")
    lines = source_lines(text)
    total_lines = len(lines)
    hotspots: list[dict[str, Any]] = []
    starts: list[tuple[str, str, int]] = []

    for idx, line in enumerate(lines, start=1):
        m = JS_DECL_RE.match(line)
        if m:
            name = m.group(1) or m.group(2)
            kind = "class" if m.group(2) else "func"
            starts.append((name, kind, idx))
        if JS_EMPTY_CATCH_RE.search(line):
            hotspots.append({"kind": "empty-catch", "line": idx, "detail": line.strip()[:80]})
    if TODO_RE.search(text):
        for idx, detail in js_markers(text):
            hotspots.append({"kind": "todo-marker", "line": idx, "detail": detail})

    symbols: list[dict[str, Any]] = []
    for i, (name, kind, start) in enumerate(starts):
        end = (starts[i + 1][2] - 1) if i + 1 < len(starts) else total_lines
        length = max(1, end - start + 1)
        symbols.append(
            {
                "name": name,
                "kind": kind,
                "start": start,
                "end": end,
                "lines": length,
                "nesting": 0,
                "mentionedInTests": bool(test_corpus) and (name in test_corpus),
            }
        )
        if length > 140:
            hotspots.append(
                {
                    "kind": "long-function",
                    "line": start,
                    "detail": f"{name}() spans ~{length} lines (L{start}-L{end})",
                }
            )

    blocks = build_blocks_from_symbols(lines, symbols, hotspots, chunk_lines=chunk_lines)
    untested = [
        s["name"]
        for s in symbols
        if s["kind"] == "func" and s["name"] != "main" and not s["mentionedInTests"] and s["lines"] >= 15
    ]
    return {
        "totalLines": total_lines,
        "symbolCount": len(symbols),
        "symbols": symbols,
        "blocks": blocks,
        "hotspots": sorted(hotspots, key=lambda x: x["line"]),
        "untestedFunctionsSample": untested[:20],
        "untestedFunctionCount": len(untested),
    }


def build_blocks_from_symbols(
    lines: list[str],
    symbols: list[dict[str, Any]],
    hotspots: list[dict[str, Any]],
    *,
    chunk_lines: int = 500,
) -> list[dict[str, Any]]:
    """Group consecutive top-level symbols into reviewable blocks without splitting a symbol."""
    total_lines = len(lines)
    if total_lines == 0:
        return []

    if not symbols:
        blocks: list[dict[str, Any]] = []
        idx = 1
        for start in range(1, total_lines + 1, chunk_lines):
            end = min(total_lines, start + chunk_lines - 1)
            snippet = "\n".join(lines[start - 1 : end])
            block_hotspots = [h for h in hotspots if start <= h["line"] <= end]
            blocks.append(
                {
                    "id": f"B{idx}",
                    "start": start,
                    "end": end,
                    "lines": end - start + 1,
                    "symbols": [],
                    "hotspotCount": len(block_hotspots),
                    "hash": sha256_short(snippet.encode("utf-8")),
                }
            )
            idx += 1
        return blocks

    blocks = []
    cur_start = 1
    cur_end = 0
    cur_syms: list[str] = []

    def emit(b_start: int, b_end: int, b_syms: list[str]) -> None:
        snippet = "\n".join(lines[b_start - 1 : b_end])
        b_hot = [h for h in hotspots if b_start <= h["line"] <= b_end]
        blocks.append(
            {
                "id": f"B{len(blocks) + 1}",
                "start": b_start,
                "end": b_end,
                "lines": b_end - b_start + 1,
                "symbols": b_syms,
                "hotspotCount": len(b_hot),
                "hash": sha256_short(snippet.encode("utf-8")),
            }
        )

    for sym in symbols:
        sym_end = sym["end"]
        proposed_len = sym_end - cur_start + 1
        if cur_syms and proposed_len > chunk_lines and (cur_end - cur_start + 1) >= int(chunk_lines * 0.45):
            emit(cur_start, cur_end, cur_syms)
            cur_start = cur_end + 1
            cur_syms = []
        cur_end = max(cur_end, sym_end)
        cur_syms.append(sym["name"])

    if cur_end < total_lines:
        cur_end = total_lines
    if cur_start <= total_lines:
        emit(cur_start, cur_end, cur_syms)

    return blocks


def build_rules_map(repo: Path, skill_dir: Path, ledger: dict[str, Any], *, ledger_eval=None, pair_limit=16) -> dict[str, Any]:
    """Analyze SKILL.md and all references/**/*.md for structure, orphans, broken refs, drift, and conflict pairs."""
    skill_name = skill_dir.name
    doc_files: list[Path] = []
    main_md = skill_dir / "SKILL.md"
    if main_md.is_file():
        doc_files.append(main_md)
    refs_dir = skill_dir / "references"
    if refs_dir.is_dir():
        doc_files.extend(sorted(p for p in refs_dir.rglob("*.md") if p.is_file()))
    agents_dir = skill_dir / "agents"
    if agents_dir.is_dir():
        for ag in sorted(agents_dir.iterdir()):
            if not ag.is_dir():
                continue
            ov_md = ag / "SKILL.md"
            if ov_md.is_file():
                doc_files.append(ov_md)
            ov_refs = ag / "references"
            if ov_refs.is_dir():
                doc_files.extend(sorted(p for p in ov_refs.rglob("*.md") if p.is_file()))

    # Build code/json corpus for flag drift checks
    code_corpus_parts: list[str] = []
    for sub in ("scripts", "references"):
        d = skill_dir / sub
        if not d.is_dir():
            continue
        for p in d.rglob("*"):
            if p.is_file() and p.suffix.lower() in {".py", ".mjs", ".js", ".json"} and "__pycache__" not in p.parts:
                if p.resolve().is_relative_to(skill_dir.resolve()):
                    code_corpus_parts.append(p.read_text(encoding="utf-8", errors="replace"))
    code_corpus = "\n".join(code_corpus_parts)

    docs_info: list[dict[str, Any]] = []
    referenced_by: dict[str, set[str]] = {}
    all_broken: list[dict[str, str]] = []
    suspected_flag_drift: list[dict[str, str]] = []

    for doc in doc_files:
        if not doc.resolve().is_relative_to(skill_dir.resolve()):
            continue
        rel = doc.relative_to(skill_dir).as_posix()
        repo_rel = doc.relative_to(repo).as_posix()
        text = doc.read_text(encoding="utf-8", errors="replace")
        lines = source_lines(text)
        headings = []
        in_fence = False
        for idx, ln in enumerate(lines, start=1):
            if ln.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            hm = HEADING_RE.match(ln)
            if hm and len(hm.group(1)) <= 2:
                headings.append({"line": idx, "level": len(hm.group(1)), "title": hm.group(2)})
        resolved_refs, broken_refs = extract_doc_references(skill_dir, doc)
        for target in resolved_refs:
            referenced_by.setdefault(target, set()).add(rel)
        for b in broken_refs:
            all_broken.append({"source": rel, "brokenRef": b})

        if code_corpus:
            flags = sorted(set(CLI_FLAG_RE.findall(text)))
            for fl in flags:
                if fl not in code_corpus and fl not in {"--help", "--version", "--json", "--all", "--only", "--user", "--maintainer", "--verify", "--init-secrets", "--force", "--dry-run", "--flag", "--option", "--example"}:
                    suspected_flag_drift.append({"doc": rel, "flag": fl})

        spec = analyze_rule_specificity(text)
        docs_info.append(
            {
                "path": rel,
                "repoPath": repo_rel,
                "lines": len(lines),
                "estTokens": estimate_tokens(text),
                "hash": sha256_short(text.encode("utf-8")),
                "headings": headings[:15],
                "references": resolved_refs,
                **spec,
            }
        )

    # Identify orphan reference files (exclude dynamic site-patterns/)
    orphans: list[str] = []
    for info in docs_info:
        rel = info["path"]
        if not rel.startswith("references/"):
            continue
        if rel.startswith("references/site-patterns/"):
            info["dynamicLoaded"] = True
            continue
        if rel not in referenced_by and not any(rel.startswith(r) for r in referenced_by if r.endswith("/")):
            orphans.append(rel)
            info["orphan"] = True

    # Recommend high-value pairs to audit for contradictions / duplication
    ledger_eval = ledger_eval or evaluate_ledger_entries(repo, ledger, skill_name)
    fresh_keys = {e["key"] for e in ledger_eval["fresh"]}
    stale_keys = {e["key"] for e in ledger_eval["stale"]}

    pairs: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()

    def add_pair(a_rel: str, b_rel: str, reason: str) -> None:
        key_tuple = tuple(sorted((a_rel, b_rel)))
        if key_tuple in seen_pairs or a_rel == b_rel:
            return
        seen_pairs.add(key_tuple)
        a_repo = (skill_dir / a_rel).relative_to(repo).as_posix()
        b_repo = (skill_dir / b_rel).relative_to(repo).as_posix()
        pair_key = f"rule-pair:{a_rel}<->{b_rel}"
        pair_key_spaced = f"rule-pair:{a_rel} <-> {b_rel}"
        pair_key_rev = f"rule-pair:{b_rel}<->{a_rel}"
        pair_key_rev_spaced = f"rule-pair:{b_rel} <-> {a_rel}"
        candidate_keys = {pair_key, pair_key_spaced, pair_key_rev, pair_key_rev_spaced}
        pair_hash = compute_target_hash(repo, [a_repo, b_repo])
        if any(e["key"] in candidate_keys and e["recordedHash"] == pair_hash
               for e in ledger_eval["fresh"]):
            state = "fresh"
        elif candidate_keys & (stale_keys | fresh_keys):
            state = "stale"
        else:
            state = "unreviewed"
        pairs.append(
            {
                "pair": f"{a_rel} <-> {b_rel}",
                "files": [a_repo, b_repo],
                "reason": reason,
                "hash": pair_hash,
                "ledgerState": state,
            }
        )

    # Pair 1: Shared SKILL.md <-> each agent override SKILL.md (highest drift risk)
    for info in docs_info:
        rel = info["path"]
        if rel.startswith("agents/") and rel.endswith("/SKILL.md"):
            if (skill_dir / "SKILL.md").is_file():
                add_pair("SKILL.md", rel, "shared-vs-agent-override sync")

    # Pair 2: SKILL.md <-> each directly referenced core reference doc (excluding dynamic site-patterns/)
    main_info = next((d for d in docs_info if d["path"] == "SKILL.md"), None)
    if main_info:
        for ref in main_info["references"]:
            if ref.startswith("references/") and not ref.startswith("references/site-patterns/") and ref.endswith(".md"):
                add_pair("SKILL.md", ref, "entrypoint-to-reference consistency")

    # Pair 3: Shared reference doc <-> agent override reference counterpart
    for info in docs_info:
        rel = info["path"]
        if rel.startswith("agents/") and "/references/" in rel and "/site-patterns/" not in rel:
            parts = Path(rel).parts
            if len(parts) >= 3:
                base_rel = Path(*parts[2:]).as_posix()
                if (skill_dir / base_rel).is_file():
                    add_pair(base_rel, rel, "shared-vs-agent-override sync")

    # Pair 4: Peer reference docs that cross-reference each other
    ref_docs = [d for d in docs_info if d["path"].startswith("references/") and not d.get("dynamicLoaded")]
    for info in ref_docs:
        for ref in info["references"]:
            if ref.startswith("references/") and not ref.startswith("references/site-patterns/") and ref.endswith(".md"):
                add_pair(info["path"], ref, "cross-referenced rule pair")

    pairs.sort(key=lambda p: ({"stale": 0, "unreviewed": 1, "fresh": 2}[p["ledgerState"]],
                              "override" not in p["reason"]))
    return {
        "skill": skill_name,
        "docCount": len(docs_info),
        "totalEstTokens": sum(d["estTokens"] for d in docs_info),
        "docs": docs_info,
        "orphans": orphans,
        "brokenReferences": all_broken,
        "suspectedFlagDrift": suspected_flag_drift,
        "recommendedPairs": pairs[:pair_limit],
    }


def portability_warnings(skill_dir: Path) -> list[str]:
    warnings = []
    for entry in [skill_dir / "SKILL.md", *skill_dir.glob("agents/*/SKILL.md")]:
        if not entry.is_file():
            continue
        text = entry.read_text(encoding="utf-8")
        rel = entry.relative_to(skill_dir)
        if skill_dir.name == "web-access" and len(text) > 2000:
            warnings.append(f"{rel}: web-access exceeds 2000 characters")
        if re.search(r"(?m)^\s*(?:python3?|py -3)\s+", text) and not re.search(
                r"Windows|PowerShell|macOS|find-python", text, re.I):
            warnings.append(f"{rel}: verify interpreter discovery on both platforms")
    for script in sorted((skill_dir / "scripts").rglob("*.py")):
        if not script.resolve().is_relative_to(skill_dir.resolve()):
            continue
        try:
            tree = parse_python(script.read_text(encoding="utf-8-sig"))
        except (UnicodeError, SyntaxError):
            warnings.append(f"{script.name}: invalid Python source or encoding")
            continue
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                continue
            required = {"read_text": 0, "write_text": 1}.get(call.func.attr)
            if required == len(call.args) and not any(k.arg == "encoding" for k in call.keywords):
                warnings.append(f"{script.name}:{call.lineno}: implicit text encoding may vary by OS")
    return warnings


def build_skill_map(repo: Path, skill_name: str, ledger: dict[str, Any], *, summary=False) -> dict[str, Any]:
    skill_dir = repo / "skills" / skill_name
    if not skill_dir.is_dir():
        raise SystemExit(f"ERROR: Skill not found: skills/{skill_name}")

    test_corpus = "" if summary else collect_test_corpus(skill_dir)
    main_md = skill_dir / "SKILL.md"
    main_text = main_md.read_text(encoding="utf-8", errors="replace") if main_md.is_file() and main_md.resolve().is_relative_to(skill_dir.resolve()) else ""
    fm = parse_frontmatter(main_text)

    scripts_info: list[dict[str, Any]] = []
    for p in production_scripts(skill_dir):
        if summary:
            scripts_info.append({"lines": len(source_lines(p.read_text(encoding="utf-8", errors="replace")))})
            continue
        analysis = (
            analyze_python_script(p, test_corpus)
            if p.suffix.lower() == ".py"
            else analyze_js_script(p, test_corpus)
        )
        scripts_info.append(
            {
                "path": p.relative_to(skill_dir).as_posix(),
                "repoPath": p.relative_to(repo).as_posix(),
                "lines": analysis["totalLines"],
                "blocks": len(analysis["blocks"]),
                "hotspots": len(analysis["hotspots"]),
                "untestedFunctions": analysis.get("untestedFunctionCount", 0),
            }
        )

    ledger_state = evaluate_ledger_entries(repo, ledger, skill_name)
    rules_summary = build_rules_map(repo, skill_dir, ledger, ledger_eval=ledger_state)

    l1_warnings = portability_warnings(skill_dir)
    if len(main_text.splitlines()) > 180:
        l1_warnings.append(
            f"SKILL.md is {len(main_text.splitlines())} lines (~{estimate_tokens(main_text)} tokens); check D6 for offloading to references/"
        )
    for b in rules_summary["brokenReferences"]:
        l1_warnings.append(f"Broken reference in {b['source']}: {b['brokenRef']}")
    for o in rules_summary["orphans"]:
        l1_warnings.append(f"Orphan reference doc (unreferenced by SKILL.md/docs): {o}")
    for d in rules_summary["suspectedFlagDrift"][:5]:
        l1_warnings.append(f"CLI flag {d['flag']} in {d['doc']} not found in scripts/json (verify D1)")

    return {
        "skill": skill_name,
        "description": fm.get("description", ""),
        "manualOnly": detect_manual_only(skill_dir, fm.get("description", "")),
        "skillMdLines": len(main_text.splitlines()),
        "skillMdEstTokens": estimate_tokens(main_text),
        "scripts": scripts_info,
        "totalScriptLines": sum(s["lines"] for s in scripts_info),
        "rulesDocCount": rules_summary["docCount"],
        "rulesTotalEstTokens": rules_summary["totalEstTokens"],
        "recommendedRulePairs": [p["pair"] for p in rules_summary["recommendedPairs"][:6]],
        "l1Warnings": l1_warnings,
        "ledger": ledger_state,
    }


def cmd_overview(repo: Path, ledger: dict[str, Any], as_json: bool) -> int:
    skills_root = repo / "skills"
    skill_maps: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for sub in sorted(skills_root.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        m = build_skill_map(repo, sub.name, ledger, summary=True)
        skill_maps.append(m)
        rows.append(
            {
                "skill": sub.name,
                "triggerMode": "manual" if m["manualOnly"] else "auto",
                "scripts": len(m["scripts"]),
                "scriptLines": m["totalScriptLines"],
                "ruleDocs": m["rulesDocCount"],
                "ruleTokens": m["rulesTotalEstTokens"],
                "l1Warnings": len(m["l1Warnings"]),
                "freshAudits": len(m["ledger"]["fresh"]),
                "staleAudits": len(m["ledger"]["stale"]),
                "openDeferred": len(m["ledger"]["openDeferred"]),
            }
        )

    overlaps = detect_trigger_overlaps(skill_maps)
    if as_json:
        print(
            json.dumps(
                {"repo": str(repo), "skills": rows, "triggerOverlaps": overlaps},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"Skill Auditor Overview ({repo})")
    print(f"{'Skill':<26} {'Mode':<8} {'Scripts(L)':<14} {'Rules(Tok)':<14} {'L1Warn':<8} {'Fresh/Stale/Def'}")
    print("-" * 90)
    for r in rows:
        scripts_col = f"{r['scripts']}({r['scriptLines']})"
        rules_col = f"{r['ruleDocs']}(~{r['ruleTokens']})"
        print(
            f"{r['skill']:<26} {r['triggerMode']:<8} {scripts_col:<14} "
            f"{rules_col:<14} {r['l1Warnings']:<8} "
            f"{r['freshAudits']}/{r['staleAudits']}/{r['openDeferred']}"
        )
    if overlaps:
        print(f"\nCross-Skill Trigger Overlaps ({len(overlaps)}):")
        for ov in overlaps:
            mode_pair = f"{ov['modes'][0]}/{ov['modes'][1]}"
            shared_preview = ", ".join(ov["sharedTerms"][:6])
            print(
                f"  [{ov['risk'].upper():<10}] {ov['pair']} ({mode_pair}, jaccard={ov['jaccard']:.2f}) "
                f"shared: {shared_preview}"
            )
    else:
        print("\nCross-Skill Trigger Overlaps: None detected.")
    return 0


def cmd_map(repo: Path, skill_name: str, ledger: dict[str, Any], as_json: bool) -> int:
    m = build_skill_map(repo, skill_name, ledger)
    if as_json:
        print(json.dumps(m, ensure_ascii=False, indent=2))
        return 0

    print(f"=== Skill Map: {m['skill']} ===")
    print(f"Trigger:  {'manual-only' if m['manualOnly'] else 'auto-discoverable'}")
    print(f"SKILL.md: {m['skillMdLines']} lines (~{m['skillMdEstTokens']} tokens)")
    print(f"Rules:    {m['rulesDocCount']} doc(s), ~{m['rulesTotalEstTokens']} tokens total")
    print(f"Scripts:  {len(m['scripts'])} production script(s), {m['totalScriptLines']} lines total")

    if m["scripts"]:
        print("\nScripts (use `outline` on large files):")
        for s in m["scripts"]:
            print(
                f"  - {s['path']:<40} {s['lines']:>5} lines | {s['blocks']} block(s) | "
                f"{s['hotspots']} hotspot(s) | {s['untestedFunctions']} without direct test mention"
            )

    if m["recommendedRulePairs"]:
        print("\nTop rule pairs to audit for contradictions:")
        for pair in m["recommendedRulePairs"]:
            print(f"  - {pair}")

    print(f"\nL1 Static Alerts ({len(m['l1Warnings'])}):")
    if m["l1Warnings"]:
        for w in m["l1Warnings"]:
            print(f"  WARN  {w}")
    else:
        print("  None (no broken links, orphan rules, or obvious flag drift).")

    led = m["ledger"]
    print(
        f"\nLedger: {len(led['fresh'])} fresh, {len(led['stale'])} stale (changed since audit), "
        f"{len(led['openDeferred'])} open deferred"
    )
    for item in led["stale"]:
        print(f"  STALE    [{item['kind']}] {item['target']} (audited {item['auditedAt']})")
    for d in led["openDeferred"]:
        print(f"  DEFERRED [{d.get('id')}] {d.get('severity', 'P1')} {d.get('target')}: {d.get('summary')}")
    return 0


def cmd_outline(
    repo: Path, skill_name: str, script_rel: str, chunk_lines: int, ledger: dict[str, Any], as_json: bool
) -> int:
    if chunk_lines < 1:
        raise SystemExit("ERROR: --chunk-lines must be a positive integer (>= 1).")
    skill_dir = (repo / "skills" / skill_name).resolve()
    if not skill_dir.is_dir():
        raise SystemExit(f"ERROR: Skill not found: skills/{skill_name}")
    raw_rel = script_rel.strip().replace("\\", "/")
    if raw_rel.startswith("/") or raw_rel.startswith("//") or re.match(r"^[A-Za-z]:", raw_rel):
        raise SystemExit(f"ERROR: Script path must be relative to skills/{skill_name}/: {script_rel}")
    script_path = (skill_dir / raw_rel).resolve()
    try:
        norm_script_rel = script_path.relative_to(skill_dir).as_posix()
    except ValueError:
        raise SystemExit(f"ERROR: Script path escapes skills/{skill_name}/: {script_rel}")
    if not script_path.is_file():
        raise SystemExit(f"ERROR: Script not found: skills/{skill_name}/{norm_script_rel}")

    test_corpus = collect_test_corpus(skill_dir)
    analysis = (
        analyze_python_script(script_path, test_corpus, chunk_lines=chunk_lines)
        if script_path.suffix.lower() == ".py"
        else analyze_js_script(script_path, test_corpus, chunk_lines=chunk_lines)
    )

    repo_rel = f"skills/{skill_name}/{norm_script_rel}"
    ledger_eval = evaluate_ledger_entries(repo, ledger, skill_name)
    fresh_hashes = {e["target"]: e["recordedHash"] for e in ledger_eval["fresh"] if e["kind"] == "script-block"}
    stale_targets = {e["target"] for e in ledger_eval["stale"] if e["kind"] == "script-block"}

    covered = []
    if any(e["kind"] == "script-block" and e["files"] == [repo_rel] and e["lines"]
           for e in ledger_eval["fresh"] + ledger_eval["stale"]):
        from incremental import compare
        entries = [e for e in ledger_eval["fresh"] + ledger_eval["stale"]
                   if e["kind"] == "script-block" and e["files"] == [repo_rel]
                   and re.fullmatch(r"[1-9]\d*-[1-9]\d*", e["lines"] or "")
                   and e["target"].rpartition(":")[0] == norm_script_rel]
        covered = compare(repo, script_path, entries, JS_DECL_RE, estimate_tokens)["verifiedRanges"]
    for b in analysis["blocks"]:
        target_id = f"{norm_script_rel}:{b['id']}"
        block_target_hash = compute_target_hash(repo, [repo_rel], f"{b['start']}-{b['end']}")
        b["targetHash"] = block_target_hash
        if fresh_hashes.get(target_id) in {b["hash"], block_target_hash}:
            b["ledgerState"] = "fresh"
        elif any(lo <= b["start"] and b["end"] <= hi for lo, hi, _ in covered):
            b["ledgerState"] = next(st for lo, hi, st in covered if lo <= b["start"] and b["end"] <= hi)
        elif any(lo <= b["end"] and hi >= b["start"] for lo, hi, _ in covered):
            b["ledgerState"] = "partial"
        elif target_id in stale_targets or target_id in fresh_hashes:
            b["ledgerState"] = "stale"
        else:
            b["ledgerState"] = "unreviewed"

    payload = {
        "skill": skill_name,
        "script": norm_script_rel,
        "repoPath": repo_rel,
        **analysis,
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(
        f"=== Script Outline: skills/{skill_name}/{norm_script_rel} "
        f"({analysis['totalLines']} lines, {len(analysis['blocks'])} blocks, {len(analysis['hotspots'])} hotspots) ==="
    )
    for b in analysis["blocks"]:
        syms = ", ".join(b["symbols"][:5]) + (f" (+{len(b['symbols']) - 5})" if len(b["symbols"]) > 5 else "")
        print(
            f"  {b['id']:<4} L{b['start']:<5}-L{b['end']:<5} ({b['lines']:>4}L) "
            f"hotspots={b['hotspotCount']:<2} [{b['ledgerState']:<10}] hash={b['hash']} | {syms}"
        )
    if analysis["hotspots"]:
        print(f"\nHotspots ({len(analysis['hotspots'])}):")
        for h in analysis["hotspots"][:25]:
            print(f"  L{h['line']:<5} [{h['kind']}] {h['detail']}")
        if len(analysis["hotspots"]) > 25:
            print(f"  ... ({len(analysis['hotspots']) - 25} more; use --json for full list)")
    if analysis.get("untestedFunctionsSample"):
        print(
            f"\nFunctions not mentioned in tests ({analysis['untestedFunctionCount']}): "
            + ", ".join(analysis["untestedFunctionsSample"][:12])
        )
    return 0


def cmd_rules_map(repo: Path, skill_name: str, ledger: dict[str, Any], as_json: bool) -> int:
    skill_dir = repo / "skills" / skill_name
    if not skill_dir.is_dir():
        raise SystemExit(f"ERROR: Skill not found: skills/{skill_name}")
    rmap = build_rules_map(repo, skill_dir, ledger)
    if as_json:
        print(json.dumps(rmap, ensure_ascii=False, indent=2))
        return 0

    print(
        f"=== Rules Map: {skill_name} ({rmap['docCount']} docs, ~{rmap['totalEstTokens']} tokens) ==="
    )
    for d in rmap["docs"]:
        tags: list[str] = []
        if d.get("orphan"):
            tags.append("[ORPHAN]")
        elif d.get("dynamicLoaded"):
            tags.append("[dynamic]")
        if d.get("vagueSignal"):
            tags.append("[vague?]")
        if d.get("codeRatio", 0) >= 0.45:
            tags.append(f"[code={int(d['codeRatio'] * 100)}%]")
        tag_str = (" " + " ".join(tags)) if tags else ""
        spec = d.get("directiveSpecificity")
        spec_str = (
            f"dir={int(spec * 100):>3}%({d['strongMarkers']}S/{d['weakMarkers']}W)"
            if spec is not None
            else "dir= n/a      "
        )
        print(
            f"  - {d['path']:<48} {d['lines']:>4}L (~{d['estTokens']:>4} tok) "
            f"{spec_str} hash={d['hash']}{tag_str}"
        )
        for h in d["headings"][:6]:
            indent = "    " + ("  " * (h["level"] - 1))
            print(f"{indent}L{h['line']}: {h['title']}")
    if rmap["brokenReferences"]:
        print("\nBroken References:")
        for b in rmap["brokenReferences"]:
            print(f"  FAIL  {b['source']} -> {b['brokenRef']}")
    if rmap["suspectedFlagDrift"]:
        print("\nSuspected CLI Flag Drift (in docs, not found in scripts/json):")
        for item in rmap["suspectedFlagDrift"]:
            print(f"  WARN  {item['doc']}: {item['flag']}")
    if rmap["recommendedPairs"]:
        print("\nRecommended Rule Pairs (check for contradictions / duplication):")
        for p in rmap["recommendedPairs"]:
            print(f"  - {p['pair']} [{p['ledgerState']}] ({p['reason']})")
    return 0


def validate_public_note(note: str) -> None:
    for label, pat in LEDGER_FORBIDDEN_PATTERNS:
        if pat.search(note):
            raise SystemExit(
                f"ERROR: Ledger note blocked for public repo safety ({label}). Keep notes strictly technical."
            )


def cmd_ledger_show(repo: Path, ledger: dict[str, Any], skill_name: str | None, as_json: bool) -> int:
    skills = [skill_name] if skill_name else sorted(ledger.get("skills", {}).keys())
    out = {s: evaluate_ledger_entries(repo, ledger, s) for s in skills}
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if not skills:
        print("Audit ledger is currently empty.")
        return 0
    for s in skills:
        st = out[s]
        print(
            f"=== {s}: {len(st['fresh'])} fresh, {len(st['stale'])} stale, "
            f"{len(st['openDeferred'])} open deferred ==="
        )
        for e in st["fresh"]:
            print(f"  FRESH    [{e['kind']}] {e['target']} ({e['status']}, {e['auditedAt']}) {e['note']}")
        for e in st["stale"]:
            print(f"  STALE    [{e['kind']}] {e['target']} ({e['status']}, {e['auditedAt']}) {e['note']}")
        for d in st["openDeferred"]:
            print(f"  DEFERRED [{d.get('id')}] {d.get('severity', 'P1')} {d.get('target')}: {d.get('summary')}")
    return 0


def cmd_ledger_record(repo: Path, ledger_path: Path, args: argparse.Namespace) -> int:
    with ledger_lock(ledger_path):
        return record_locked(repo, ledger_path, args)


def record_locked(repo, ledger_path, args):
    validate_public_note(args.note or "")
    validate_public_note(args.target or "")
    validate_public_note(args.files or "")
    validate_public_note(args.deferred_id or "")
    validate_public_note(args.skill or "")

    skill_dir = repo / "skills" / args.skill
    if not skill_dir.is_dir():
        raise SystemExit(f"ERROR: Skill not found: skills/{args.skill}")

    target = (args.target or "").strip()
    if args.kind in {"script-block", "rule-file", "rule-pair"}:
        target = target.replace("\\", "/")

    norm_lines = normalize_line_range(args.lines)
    raw_files = [f.strip() for f in (args.files or "").split(",") if f.strip()]
    files = [normalize_repo_file_path(repo, f) for f in raw_files]

    if args.status != "deferred" and not files:
        raise SystemExit(
            "ERROR: --files is required for 'clean'/'fixed' ledger entries so SHA-256 staleness tracking works "
            "(e.g. --files skills/<skill>/SKILL.md)."
        )
    if norm_lines and len(files) > 1:
        raise SystemExit("ERROR: --lines can only be used with a single tracked file in --files.")

    if norm_lines and (not files or not hash_file_or_range(repo / files[0], norm_lines)):
        raise SystemExit("ERROR: Invalid --lines range: empty or outside tracked file.")
    if args.status != "deferred" and not valid_scope(repo, args.skill, args.kind, target, files, norm_lines):
        raise SystemExit("ERROR: Invalid --lines range or --files do not match target scope.")
    ledger = load_ledger(ledger_path)
    skill_bucket = ledger.setdefault("skills", {}).setdefault(args.skill, {"entries": {}, "deferred": []})

    if len(files) == 1 and args.status != "deferred":
        source = (repo / files[0]).read_text(encoding="utf-8")
        token = hash_source(source, norm_lines)
        if token is None:
            raise SystemExit("Invalid source range")
        digest = sha256_short(f"{files[0]}:{token}\n".encode())
    else:
        digest = compute_target_hash(repo, files, norm_lines) if files else ""
    if args.expect_hash and args.expect_hash != digest:
        raise SystemExit("ERROR: Source changed since review. Extract and review the current slice.")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if args.status == "deferred":
        deferred_list = skill_bucket.setdefault("deferred", [])
        used = {e["id"] for e in deferred_list}
        item_id = args.deferred_id or next(f"D-{i}" for i in range(1, len(used)+2) if f"D-{i}" not in used)
        if item_id in used:
            raise SystemExit("Duplicate deferred ID")
        deferred_list.append(
            {
                "id": item_id,
                "severity": args.severity,
                "target": target,
                "files": files,
                "lines": norm_lines,
                "summary": args.note or "deferred finding",
                "recordedAt": now,
                "status": "open",
            }
        )
        save_ledger(ledger_path, ledger)
        print(f"Recorded deferred item {item_id} for {args.skill}.")
        return 0

    entry_key = f"{args.kind}:{target}"
    if args.kind == "rule-file" and norm_lines:
        entry_key += ":L" + norm_lines
    skill_bucket.setdefault("entries", {})[entry_key] = {
        "kind": args.kind,
        "target": target,
        "status": args.status,
        "files": files,
        "lines": norm_lines,
        "hash": digest,
        "auditedAt": now,
        "note": args.note or "",
    }
    if args.kind == "script-block":
        from incremental import digest as fingerprint, git, snapshot
        path = repo / files[0]
        lines = source_lines(source)
        lo, hi = map(int, norm_lines.split("-"))
        symbols = snapshot(lines, path.suffix, JS_DECL_RE, lo, hi)
        for symbol in symbols:
            validate_public_note(symbol["name"])
        entry = skill_bucket["entries"][entry_key]
        entry.update(symbols=symbols, anchor=fingerprint(lines[lo-1]))
        revision = git(repo, "rev-parse", "--verify", "HEAD").strip()
        if re.fullmatch("[0-9a-f]{40,64}", revision) and source_lines(git(repo, "show", revision + ":" + files[0])) == lines:
            entry["baseRevision"] = revision
        ledger["schemaVersion"] = max(2, ledger.get("schemaVersion", 1))
    if digest != compute_target_hash(repo, files, norm_lines):
        raise SystemExit("Source changed during ledger update")
    save_ledger(ledger_path, ledger)
    print(f"Recorded [{entry_key}] for {args.skill} (status={args.status}, hash={digest or 'none'}).")
    return 0


def cmd_ledger_resolve(ledger_path: Path, skill_name: str, item_id: str) -> int:
    with ledger_lock(ledger_path):
        return resolve_locked(ledger_path, skill_name, item_id)


def resolve_locked(ledger_path, skill_name, item_id):
    ledger = load_ledger(ledger_path)
    deferred = ledger.get("skills", {}).get(skill_name, {}).get("deferred", [])
    found = False
    for d in deferred:
        if d.get("id") == item_id:
            d["status"] = "resolved"
            d["resolvedAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            found = True
            break
    if not found:
        raise SystemExit(f"ERROR: Deferred item '{item_id}' not found under skill '{skill_name}'.")
    save_ledger(ledger_path, ledger)
    print(f"Marked deferred item {item_id} under {skill_name} as resolved.")
    return 0


def script_diff(repo, skill, ledger):
    from incremental import compare
    folder = repo / "skills" / skill
    if not folder.is_dir():
        raise SystemExit("ERROR: Skill not found")
    status = evaluate_ledger_entries(repo, ledger, skill)
    grouped = {}
    for e in status["fresh"] + status["stale"]:
        if e["kind"] == "script-block" and e["lines"] and len(e["files"]) == 1:
            if re.fullmatch(r"[1-9]\d*-[1-9]\d*", e["lines"]) and e["target"].rpartition(":")[0] == e["files"][0].removeprefix(f"skills/{skill}/"):
                grouped.setdefault(e["files"][0], []).append(e)
    files = [compare(repo, p, grouped.pop(p.relative_to(repo).as_posix(), []), JS_DECL_RE, estimate_tokens)
             for p in production_scripts(folder)]
    return {"skill": skill, "files": files, "missingFiles": sorted(grouped),
            "reviewTokens": sum(f["reviewTokens"] for f in files)}


def print_diff(result):
    print(f"{result['skill']} | priority source ~{result['reviewTokens']} tokens (check moved context separately)")
    for f in result["files"]:
        counts = {st: sum(p["state"] == st for p in f["parts"]) for st in ("fresh", "moved", "stale", "unreviewed")}
        print(f"{f['path']} [{f['state']}] ~{f['reviewTokens']} tokens {counts} bases={','.join(x[:8] for x in f['bases'])}")
        changes = [p for p in f["parts"] if p["state"] in ("stale", "unreviewed") and f["state"] != "unreviewed"]
        changes.sort(key=lambda p: p["state"] != "stale")
        for p in changes[:10]:
            print(f"  L{p['start']}-{p['end']} {p['name']} ({p['reason']})")
        if len(changes) > 10:
            print(f"  ... {len(changes)-10} more. Use --json for full ranges.")
        if f["missingSymbols"]:
            print("  Missing:", ", ".join(f["missingSymbols"]))
    for path in result["missingFiles"]:
        print("Missing file:", path)


def main() -> int:
    configure_utf8_output()
    parser = argparse.ArgumentParser(
        description="Read-only skill audit and optimization tools with explicit ledger writes"
    )
    parser.add_argument("--repo", help="Path to agent-skills repository")
    parser.add_argument("--ledger", type=Path, default=None, help="Path to audit ledger JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    import review
    review.arguments(sub)
    opt = sub.add_parser("optimize", help="Read-only optimization evidence, separate from defect audits")
    scope = opt.add_mutually_exclusive_group(required=True)
    scope.add_argument("skill", nargs="?")
    scope.add_argument("--library", action="store_true", help="O6 cross-skill inventory only")
    opt.add_argument("--focus", type=str.upper, choices=["ALL", "O1", "O2", "O3", "O4", "O5", "O6"], default="ALL")
    opt.add_argument("--client", choices=["shared", "codex", "antigravity", "claude"], default="shared")
    opt.add_argument("--marketplace", type=str.upper, choices=["US", "DE"])
    opt.add_argument("--scenario", default="standard", help="Workflow branch. See optimize guide for values.")
    opt.add_argument("--scale", action="store_true", help="Include synthetic data-volume comparison")
    opt.add_argument("--matches", type=int, help="Retained warm rows in the simulation (default 5)")
    opt.add_argument("--changed-percent", type=int, help="Percentage of changed records (default 10)")
    opt.add_argument("--budget", choices=review.BUDGETS, default="quick")
    opt.add_argument("--max-tokens", type=int)
    opt.add_argument("--json", action="store_true")

    p_diff = sub.add_parser("diff", help="Compare reviewed source with live functions and module code")
    p_diff.add_argument("skill")
    p_diff.add_argument("--json", action="store_true")

    p_ov = sub.add_parser("overview", help="Overview of all skills, sizes, L1 warnings, and audit coverage")
    p_ov.add_argument("--json", action="store_true")

    p_map = sub.add_parser("map", help="Zero-token map, L1 check, and ledger state for one skill")
    p_map.add_argument("skill", help="Skill folder name under skills/")
    p_map.add_argument("--json", action="store_true")

    p_out = sub.add_parser("outline", help="Slice a script into reviewable AST blocks + hotspot radar")
    p_out.add_argument("skill", help="Skill folder name")
    p_out.add_argument("script", help="Script path relative to skill dir (e.g., scripts/prepare_amazon_analysis.py)")
    p_out.add_argument("--chunk-lines", type=int, default=500, help="Target lines per block (default: 500)")
    p_out.add_argument("--json", action="store_true")

    p_rm = sub.add_parser("rules-map", help="Map Markdown rules, detect orphans/broken links, recommend conflict pairs")
    p_rm.add_argument("skill", help="Skill folder name")
    p_rm.add_argument("--json", action="store_true")

    p_led = sub.add_parser("ledger", help="View or update the hash-tracked audit ledger")
    led_sub = p_led.add_subparsers(dest="ledger_cmd", required=True)

    p_ls = led_sub.add_parser("show", help="Show ledger entries with live fresh/stale evaluation")
    p_ls.add_argument("skill", nargs="?")
    p_ls.add_argument("--json", action="store_true")

    p_lr = led_sub.add_parser("record", help="Record an audited lens/block/rule/pair or deferred finding")
    p_lr.add_argument("--skill", required=True)
    p_lr.add_argument("--kind", choices=["lens", "script-block", "rule-file", "rule-pair"], required=True)
    p_lr.add_argument("--target", required=True, help="Target ID, e.g., D2, scripts/foo.py:B1, SKILL.md<->references/a.md")
    p_lr.add_argument("--status", choices=["clean", "fixed", "deferred"], required=True)
    p_lr.add_argument("--files", help="Comma-separated repo-relative file paths for hash tracking")
    p_lr.add_argument("--lines", help="Optional line range like 1-480 (when tracking a single script block)")
    p_lr.add_argument("--expect-hash", help="Refuse recording when source differs from slice")
    p_lr.add_argument("--severity", choices=["P0", "P1"], default="P1")
    p_lr.add_argument("--deferred-id", help="Optional custom deferred ID")
    p_lr.add_argument("--note", default="", help="Brief strictly technical note (no private data)")

    p_lres = led_sub.add_parser("resolve", help="Mark a deferred item as resolved")
    p_lres.add_argument("--skill", required=True)
    p_lres.add_argument("--id", required=True)

    args = parser.parse_args()
    repo = resolve_repo_dir(args.repo)
    repo_ledger = repo / "skills" / "skill-auditor" / "ledger.json"
    ledger_path = args.ledger if args.ledger is not None else (repo_ledger if repo_ledger.parent.is_dir() else DEFAULT_LEDGER_PATH)
    ledger = load_ledger(ledger_path)

    if getattr(args, "skill", None):
        root = repo / "skills"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.skill) or (root / args.skill).resolve().parent != root.resolve():
            parser.error("Invalid skill name or path")
    if args.command == "optimize":
        import optimize
        return optimize.run(sys.modules[__name__], repo, ledger, args)
    if args.command in {"plan", "slice"}:
        return review.run(sys.modules[__name__], repo, ledger, args)
    if args.command == "diff":
        result = script_diff(repo, args.skill, ledger)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print_diff(result)
        return 0
    if args.command == "overview":
        return cmd_overview(repo, ledger, as_json=args.json)
    if args.command == "map":
        return cmd_map(repo, args.skill, ledger, as_json=args.json)
    if args.command == "outline":
        return cmd_outline(repo, args.skill, args.script, args.chunk_lines, ledger, as_json=args.json)
    if args.command == "rules-map":
        return cmd_rules_map(repo, args.skill, ledger, as_json=args.json)
    if args.command == "ledger":
        if args.ledger_cmd == "show":
            return cmd_ledger_show(repo, ledger, args.skill, as_json=args.json)
        if args.ledger_cmd == "record":
            return cmd_ledger_record(repo, ledger_path, args)
        if args.ledger_cmd == "resolve":
            return cmd_ledger_resolve(ledger_path, args.skill, args.id)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
