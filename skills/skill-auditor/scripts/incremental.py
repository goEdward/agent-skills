"""Read-only comparison of reviewed source ranges. Git is optional and local only."""
from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
from collections import Counter
from pathlib import Path


def read_lines(path):
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeError as exc:
        raise SystemExit("ERROR: Convert non-UTF-8 input before reviewing.") from exc
    return text.removesuffix("\n").split("\n") if text else []


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def git(repo, *args):
    try:
        result = subprocess.run(["git", "--no-pager", *args], cwd=repo,
                                env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=5, check=True)
        return result.stdout.decode("utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return ""


def segments(lines, suffix, js_decl):
    """Keep module statements, decorators and comments in the comparison."""
    bounds = []
    if suffix == ".py":
        try:
            tree = ast.parse("\n".join(lines).lstrip("\ufeff"))
        except (SyntaxError, ValueError):
            tree = ast.Module(body=[], type_ignores=[])
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                bounds.append((start, node.end_lineno, node.name))
    else:
        starts = [(n, m[1] or m[2]) for n, line in enumerate(lines, 1) if (m := js_decl.match(line))]
        for i, (start, name) in enumerate(starts):
            end = starts[i+1][0]-1 if i+1 < len(starts) else len(lines)
            bounds.append((start, end, name))

    def part(lo, hi, name):
        return {"name": name, "start": lo, "end": hi, "hash": digest("\n".join(lines[lo-1:hi]))}

    prev = 0
    for start, end, name in bounds + [(len(lines)+1, len(lines), "")]:
        if any(x.strip() for x in lines[prev:start-1]):
            yield part(prev+1, start-1, "<module>")
        if name:
            yield part(start, end, name)
        prev = end


def snapshot(lines, suffix, js_decl, lo, hi):
    return [s for s in segments(lines, suffix, js_decl) if lo <= s["start"] and s["end"] <= hi]


def legacy(repo, path, entry, js_decl):
    """Recover only a version whose reviewed range reproduces the original target hash."""
    expected = entry["hash"]
    if not re.fullmatch("[0-9a-f]{12}", expected) or not (repo / ".git").exists():
        return [], None
    rev = git(repo, "log", "-1", "--format=%H", "-S" + expected, "--",
              "skills/skill-auditor/ledger.json").strip()
    if not re.fullmatch("[0-9a-f]{40,64}", rev):
        return [], None
    old = git(repo, "show", rev + ":" + path).removesuffix("\n").split("\n")
    lo, hi = map(int, entry["lines"].split("-"))
    content = digest("\n".join(old[lo-1:hi]))
    if hi > len(old) or digest(f"{path}:{content}\n") != expected:
        return [], None
    return snapshot(old, Path(path).suffix, js_decl, lo, hi), rev


def locate(lines, path, entry):
    """Find a unique exact match, never a fuzzy or ambiguous one."""
    lo, hi = map(int, entry["lines"].split("-"))
    size = hi - lo + 1
    if not 1 <= size <= len(lines):
        return None
    match = None
    for i in range(len(lines)-size+1):
        if entry.get("anchor") and digest(lines[i]) != entry["anchor"]:
            continue
        h = digest("\n".join(lines[i:i+size]))
        if digest(f"{path}:{h}\n") == entry["hash"]:
            if match is not None:
                return None
            match = i+1
    return match


def compare(repo, file, entries, js_decl, estimate):
    path = file.relative_to(repo).as_posix()
    lines = read_lines(file)
    parts = list(segments(lines, file.suffix, js_decl))
    current = Counter(p["name"] for p in parts)
    prior = {}
    ranges = []
    bases = set()
    unresolved = False
    for e in entries:
        lo, hi = map(int, e["lines"].split("-"))
        part_hash = digest("\n".join(lines[lo-1:hi]))
        current_match = digest(f"{path}:{part_hash}\n") == e["hash"] and hi <= len(lines)
        exact = lo if current_match else locate(lines, path, e)
        data = e.get("symbols")
        base = e.get("baseRevision")
        if data is None and not exact:
            data, base = legacy(repo, path, e, js_decl)
        if not exact and not data:
            unresolved = True
        if base:
            bases.add(base)
        if exact:
            ranges.append((exact, exact+hi-lo, "fresh" if current_match else "moved"))
        for p in data or []:
            if lo <= p["start"] <= p["end"] <= hi:
                prior.setdefault(p["name"], []).append(p)
    merged = []
    for start, end, status in sorted(ranges):
        if merged and start <= merged[-1][1]+1:
            a, b, existing = merged.pop()
            merged.append((a, max(b, end), "moved" if "moved" in (existing, status) else "fresh"))
        else:
            merged.append((start, end, status))
    ranges = merged
    for p in parts:
        name = p["name"]
        state = next((s for a,b,s in ranges if a <= p["start"] and p["end"] <= b), None)
        old = prior.get(name, [])
        if not state and len(old) == current[name] == 1 and old[0]["hash"] == p["hash"]:
            state = "moved" if old[0]["start"] != p["start"] else "fresh"
        p["state"] = state or ("stale" if old or unresolved else "unreviewed")
        p["reason"] = state or ("changed or ambiguous" if old else "new or uncovered")
        p["tokens"] = estimate("\n".join(lines[p["start"]-1:p["end"]]))
    missing = sorted(k for k in prior if k != "<module>" and k not in current)
    states = {p["state"] for p in parts}
    if not entries:
        status = "unreviewed"
    elif (states & {"stale", "unreviewed"}) or missing or not parts:
        status = "partial" if states & {"fresh", "moved"} else "stale"
    elif any(a == 1 and b == len(lines) and st == "fresh" for a,b,st in ranges):
        status = "fresh"
    else:
        status = "moved" if "moved" in states else "fresh"
    return {"path": "/".join(file.relative_to(repo).parts[2:]),
            "state": status, "verifiedRanges": ranges, "bases": sorted(bases), "missingSymbols": missing, "parts": parts,
            "reviewTokens": sum(p["tokens"] for p in parts if p["state"] not in ("fresh", "moved"))}
