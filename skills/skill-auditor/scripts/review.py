"""Budgeted review planning and numbered excerpts. Neither command writes to disk."""
from __future__ import annotations

import ast
import difflib
import json
import re

from incremental import git, segments, read_lines

BUDGETS = {"quick": (1, 2500), "standard": (2, 6000), "deep": (3, 12000)}


def arguments(sub):
    for command in ("plan", "slice"):
        p = sub.add_parser(command, help="Rank review candidates" if command == "plan" else "Extract bounded source and context")
        p.add_argument("skill")
        p.add_argument("--budget", choices=BUDGETS, default="quick")
        p.add_argument("--max-tokens", type=int)
        p.add_argument("--json", action="store_true")
        if command == "plan":
            p.add_argument("--focus", choices=["all", "scripts", "rules"], default="all")
        else:
            p.add_argument("--file", help="Skill-relative source or rule path")
            q = p.add_mutually_exclusive_group()
            q.add_argument("--symbol", help="Unique top-level symbol")
            q.add_argument("--lines", help="Inclusive START-END")
            p.add_argument("--with-callers", action="store_true")
            p.add_argument("--with-tests", action="store_true")


def plan(api, repo, folder, ledger, args, limit):
    count = BUDGETS[args.budget][0]
    choices = []
    status = api.evaluate_ledger_entries(repo, ledger, args.skill)
    pending = sorted(status["openDeferred"], key=lambda e: e.get("severity", "P1"))
    def offer(priority, target, cost, reason, **extra):
        choices.append(dict(priority=priority, target=target, tokens=cost, reason=reason, **extra))

    for e in pending:
        is_rule = ".md" in e["target"]
        if (args.focus == "rules" and not is_rule) or (args.focus == "scripts" and is_rule):
            continue
        cost = api.estimate_tokens(e["summary"])
        offer(-2 if e["severity"] == "P0" else -1, e["target"], cost,
              f"{e['severity']} {e['id']} check deferred condition before review",
              state="deferred", files=e["files"], summaryOnly=True)

    if args.focus != "rules":
        changes = api.script_diff(repo, args.skill, ledger)
        corpus = api.collect_test_corpus(folder)
        for path in changes["missingFiles"]:
            offer(1, path, 0, "previously reviewed script missing or excluded")
        for f in changes["files"]:
            path = folder / f["path"]
            analyze = api.analyze_python_script if path.suffix == ".py" else api.analyze_js_script
            analysis = analyze(path, corpus)
            if f["missingSymbols"]:
                offer(1, f["path"], 0, "removed or renamed: " + ", ".join(f["missingSymbols"][:8]))
            for p in f["parts"]:
                if p["state"] == "fresh":
                    continue
                hits = {h["kind"] for h in analysis["hotspots"] if p["start"] <= h["line"] <= p["end"]}
                critical = hits & {"syntax-error", "empty-catch", "swallowed-exception"}
                changed = p["state"] == "stale"
                rank = 1 if critical else 2 if changed else 4 if hits else 7
                reasons = [p["reason"], *sorted(hits)]
                if p["end"] - p["start"] >= 14 and p["name"] != "<module>" and not re.search(r"\b" + re.escape(p["name"]) + r"\b", corpus):
                    reasons.append("no direct test mention")
                    rank -= 0.25
                if p["state"] == "moved":
                    rank = 9
                span = f"{p['start']}-{p['end']}"
                offer(rank, f"{f['path']}:L{span}", p["tokens"], ", ".join(reasons),
                      symbol=p["name"], state=p["state"], files=[f["path"]], lines=span)
    if args.focus != "scripts":
        rules = api.build_rules_map(repo, folder, ledger, ledger_eval=status, pair_limit=None)
        costs = {d["repoPath"]: d["estTokens"] for d in rules["docs"]}
        paired = set()
        for pair in rules["recommendedPairs"]:
            if any(f not in costs for f in pair["files"]):
                continue
            paired.update(pair["files"])
            state = pair["ledgerState"]
            if state == "fresh":
                continue
            rank = 2 if state == "stale" else 3 if "override" in pair["reason"] else 6
            offer(rank, pair["pair"], sum(costs[f] for f in pair["files"]), pair["reason"],
                  state=state, files=[f.split("/", 2)[-1] for f in pair["files"]],
                  recordArgs=["ledger", "record", "--skill", args.skill, "--kind", "rule-pair",
                              "--target", pair["pair"].replace(" ", ""), "--files", ",".join(pair["files"]),
                              "--expect-hash", pair["hash"]])
        done = {e["target"] for e in status["fresh"] if e["kind"] == "rule-file" and not e["lines"]}
        for doc in rules["docs"]:
            intervals = sorted(tuple(map(int, e["lines"].split("-"))) for e in status["fresh"]
                               if e["kind"] == "rule-file" and e["target"] == doc["path"] and e["lines"])
            if intervals:
                contents = read(repo / doc["repoPath"])
                remaining = [i for i, line in enumerate(contents, 1)
                             if line.strip() and not any(a <= i <= b for a,b in intervals)]
                if not remaining:
                    done.add(doc["path"])
                elif doc["path"] not in done and doc["repoPath"] not in paired:
                    lo = remaining[0]
                    hi = min((a-1 for a,b in intervals if a > lo), default=len(contents))
                    offer(6, doc["path"], api.estimate_tokens("\n".join(contents[lo-1:hi])),
                          "unreviewed lines", files=[doc["path"]], lines=f"{lo}-{hi}")
                    continue
            if doc["repoPath"] not in paired and doc["path"] not in done and not doc.get("dynamicLoaded"):
                offer(6, doc["path"], doc["estTokens"], "standalone rule", files=[doc["path"]])
        for item in rules["brokenReferences"]:
            offer(1, item["source"], 0, "broken reference: " + item["brokenRef"])
    choices.sort(key=lambda x: (x["priority"], x["tokens"] > limit, x["target"]))
    selected = []
    left = limit
    for item in choices:
        if len(selected) == count or left <= 0:
            break
        allowed = min(left, item["tokens"])
        if allowed < item["tokens"]:
            item.pop("recordArgs", None)
        selected.append(dict(item, allocated=allowed, partial=allowed < item["tokens"]))
        left -= allowed
    return dict(skill=args.skill, budget=args.budget, limit=limit, allocated=limit-left,
                pending=pending, selected=selected, remaining=len(choices)-len(selected))


def safe_files(api, folder):
    for p in api.production_scripts(folder):
        yield p
    for p in [folder / "SKILL.md", *folder.glob("agents/*/SKILL.md"),
              *folder.glob("references/**/*.md"), *folder.glob("agents/*/references/**/*.md")]:
        if p.is_file() and p.resolve().is_relative_to(folder.resolve()):
            yield p


def read(path):
    return read_lines(path)


def select(api, folder, args):
    requested = (args.file or "").replace("\\", "/")
    if not requested and not args.symbol:
        raise SystemExit("ERROR: provide --file or --symbol")
    matches = []
    for path in safe_files(api, folder):
        if requested and path.relative_to(folder).as_posix() != requested:
            continue
        lines = read(path)
        if args.symbol:
            if path.suffix == ".md":
                continue
            for p in segments(lines, path.suffix, api.JS_DECL_RE):
                if p["name"] == args.symbol:
                    matches.append((path, lines, p["start"], p["end"]))
        else:
            span = api.normalize_line_range(args.lines)
            lo, hi = map(int, span.split("-")) if span else (1, len(lines))
            if hi > len(lines) or not any(x.strip() for x in lines[lo-1:hi]):
                raise SystemExit("ERROR: Invalid or empty source range")
            matches.append((path, lines, lo, hi))
    if len(matches) != 1:
        raise SystemExit("ERROR: Need one matching source. Specify a valid --file and unique symbol or --lines.")
    return matches[0]


def references(path, name):
    lines = read(path)
    if path.suffix == ".py":
        try:
            tree = ast.parse("\n".join(lines).lstrip("\ufeff"))
        except SyntaxError:
            return
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == name:
                yield node.lineno, lines[node.lineno-1]
    else:
        for i, line in enumerate(lines, 1):
            if re.search(r"(?<![\w$])" + re.escape(name) + r"\s*\(", line) and not re.search(r"\bfunction\s+", line):
                yield i, line


def context(api, folder, path, lines, lo, hi, name, args):
    calls = set(re.findall(r"\b([A-Za-z_]\w*)\s*\(", "\n".join(lines[lo-1:hi])))
    for p in segments(lines, path.suffix, api.JS_DECL_RE):
        if p["name"] in calls and not lo <= p["start"] <= hi:
            yield f"signature L{p['start']} {lines[p['start']-1]}"
    if args.with_callers:
        for src in api.production_scripts(folder):
            for n, line in references(src, name):
                if src != path or not lo <= n <= hi:
                    yield f"caller {src.relative_to(folder).as_posix()}:L{n} {line.strip()}"
    if args.with_tests:
        for src in sorted(folder.rglob("*")):
            if (src.is_file() and api.is_test_script(src) and src.resolve().is_relative_to(folder.resolve())
                    and src.suffix in {".py", ".js", ".mjs"}):
                for n, line in enumerate(read(src), 1):
                    if re.search(r"(?<![\w$])" + re.escape(name) + r"(?![\w$])", line):
                        yield f"test mention {src.relative_to(folder).as_posix()}:L{n} {line.strip()}"


def history(api, repo, path, ledger, args, name, current):
    rel = path.relative_to(repo).as_posix()
    from incremental import legacy
    entries = ledger.get("skills", {}).get(args.skill, {}).get("entries", {}).values()
    for entry in sorted(entries, key=lambda e: e.get("auditedAt", ""), reverse=True):
        if entry.get("kind") != "script-block" or entry.get("files") != [rel] or not entry.get("lines"):
            continue
        data, rev = entry.get("symbols"), entry.get("baseRevision")
        if not rev:
            data, rev = legacy(repo, rel, entry, api.JS_DECL_RE)
        if not rev or not re.fullmatch("[0-9a-f]{40,64}", rev):
            continue
        candidates = [s for s in data or [] if s["name"] == name]
        if len(candidates) != 1:
            continue
        p = candidates[0]
        old = api.source_lines(git(repo, "show", rev + ":" + rel))[p["start"]-1:p["end"]]
        if api.sha256_short("\n".join(old).encode()) == p["hash"]:
            return rev, list(difflib.unified_diff(old, current, fromfile=rev[:8], tofile="current", n=1, lineterm=""))
    return None, []


def excerpt(api, repo, folder, ledger, args, limit):
    path, lines, lo, hi = select(api, folder, args)
    rel = path.relative_to(folder).as_posix()
    source = path.suffix != ".md"
    names = [p["name"] for p in segments(lines, path.suffix, api.JS_DECL_RE)
             if p["start"] == lo and p["end"] == hi and p["name"] != "<module>"] if source else []
    name = names[0] if names else None
    output = []
    omitted = []
    used = 0

    def append(line):
        nonlocal used
        cost = api.estimate_tokens(line + "\n") + 1
        if used + cost > limit:
            return False
        used += cost
        output.append(line)
        return True

    for i in range(lo, hi+1):
        if not append(f"L{i} {lines[i-1]}"):
            omitted.append(f"source L{i}-{hi}")
            break
    complete = not omitted
    rev = None
    if name and complete:
        rev, delta = history(api, repo, path, ledger, args, name, lines[lo-1:hi])
        for label, rows in (("diff", delta), ("context", context(api, folder, path, lines, lo, hi, name, args))):
            for row in rows:
                if not append(row):
                    omitted.append(label)
                    break
    elif args.with_callers or args.with_tests:
        omitted.append("context requires a complete single symbol")
    record = None
    if complete and not omitted:
        span = f"{lo}-{hi}"
        target = f"{rel}:L{span}" if source else rel
        file = path.relative_to(repo).as_posix()
        track = span if source or args.lines else None
        record = ["ledger", "record", "--skill", args.skill, "--kind", "script-block" if source else "rule-file",
                  "--target", target, "--files", file]
        if track:
            record.extend(["--lines", track])
        checksum = api.compute_target_hash(repo, [file], track)
        if read(path) != lines:
            raise SystemExit("Source changed during extraction")
        if read(path) != lines:
            raise SystemExit("ERROR: Source changed while extracting. Retry.")
        record.extend(["--expect-hash", checksum])
    return dict(file=rel, lines=f"{lo}-{hi}", symbol=name, baseRevision=rev, tokens=used, limit=limit,
                omitted=omitted, content="\n".join(output), recordArgs=record)


def run(api, repo, ledger, args):
    folder = repo / "skills" / args.skill
    if not folder.is_dir():
        raise SystemExit("ERROR: Skill not found")
    limit = args.max_tokens if args.max_tokens is not None else BUDGETS[args.budget][1]
    if limit < 1:
        raise SystemExit("ERROR: --max-tokens must be positive")
    fn = plan if args.command == "plan" else excerpt
    result = fn(api, repo, folder, ledger, args, limit)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "plan":
        print(f"{args.skill} {args.budget} ~{result['allocated']}/{limit} tokens, {result['remaining']} other candidates")
        for e in result["pending"][:5]:
            print(f"Pending {e['severity']} {e['id']} {e['target']}: {e['summary']}")
        if len(result["pending"]) > 5:
            print("Additional pending items:", len(result["pending"]) - 5)
        for e in result["selected"]:
            print(f"{e['target']} {e.get('symbol', '')} {e['reason']} ~{e['allocated']}/{e['tokens']} tokens")
    else:
        print(f"{result['file']} L{result['lines']} ~{result['tokens']}/{limit} tokens, base={result['baseRevision'] or 'unavailable'}")
        print(result["content"])
        if result["omitted"]:
            print("Omitted:", ", ".join(result["omitted"]))
        if result["recordArgs"]:
            print("Record after review (add --status):", json.dumps(result["recordArgs"], ensure_ascii=False))
    return 0
