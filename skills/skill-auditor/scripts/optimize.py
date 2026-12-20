"""Static review leads only. No target imports, code execution, writes or automatic grades."""
from __future__ import annotations

import ast
import json
import re
from collections import Counter, defaultdict

import workflow
from incremental import digest, segments
from review import BUDGETS, read, safe_files

CHECKS = {
    "O1": "核对最大的入口章节在常用任务中是否必读，模拟下沉后的加载量。",
    "O2": "按同一路径模拟完整输入和缺一个字段，区分重复询问与必要授权。",
    "O3": "核对同一执行路径的实际读取次数、加载条件和输入变化，比较优化前后开销。",
    "O4": "对照已有脚本，给确定步骤准备正常、边界和反例，核对输出一致性。",
    "O5": "模拟中途失败后重试，检查已完成项能否识别及有无重复副作用。",
    "O6": "对照两端输入输出、权限与独立安装要求，比较维护成本和依赖成本。",
}
PATTERNS = {
    "O2": r"询问|请用户|让用户|等待.{0,8}确认|向用户确认|用户.{0,5}选择|\b(?:ask|prompt|confirm)\b",
    "O4": r"逐项|逐行|手工|手动计算|换算|反推|去重|排序|归一化|校验|合并同|\b(?:calculate|deduplicate|sort|normalize)\b",
    "O5": r"写入|上传|落盘|导入|提交|建卡|批量更新|断点|重试|重跑|续跑|\b(?:upload|retry|resume|persist|upsert)\b",
}


def location(api, root, path, lines, lo, hi):
    # Match slice's numbered source estimate. Metadata and optional context are extra.
    cost = sum(api.estimate_tokens(f"L{i} {lines[i-1]}\n") + 1 for i in range(lo, hi + 1))
    return dict(skill=root.name, file=path.relative_to(root).as_posix(), start=lo, end=hi, tokens=cost)


def lead(axis, signal, sources, priority, **metrics):
    return dict(axis=axis, signal=signal, sources=sources, metrics=metrics, priority=priority,
                check=CHECKS[axis], tokens=sum(s["tokens"] for s in sources))


def prose(lines):
    front = bool(lines and lines[0].strip() == "---")
    fence = ""
    for i, line in enumerate(lines, 1):
        text = line.strip()
        if front:
            if i > 1 and text == "---":
                front = False
            continue
        if fence:
            if text.startswith(fence):
                fence = ""
        elif text.startswith(("```", "~~~")):
            fence = text[:3]
        elif text:
            yield i, text


def linked_rules(api, root, rows, sizes, warnings, args, documents):
    links = []
    for i, text in rows:
        destinations = api.MD_LINK_RE.findall(text) + api.BACKTICK_PATH_RE.findall(text)
        for dest in destinations:
            rel = dest.partition("#")[0]
            if not rel.startswith("references/") or not rel.endswith((".md", ".json")) or ".." in rel.split("/"):
                continue
            if not workflow.allows(rel, args):
                continue
            if rel.endswith(".md"):
                if rel not in documents:
                    continue
                ref = documents[rel]
            else:
                override = root / "agents" / args.client / rel
                ref = override if override.is_file() else root / rel
            if not ref.is_file() or not ref.resolve().is_relative_to(root.resolve()):
                continue
            if ref not in sizes:
                try:
                    sizes[ref] = api.estimate_tokens(ref.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    warnings.append(rel + " unreadable")
                    continue
            links.append((sizes[ref], i, rel))
    return links


def documents(api, root, axes, warnings, args, entry_commands):
    sizes = {}
    duplicate = defaultdict(list)
    effective = workflow.view(root, safe_files(api, root), args)
    for rel, path in effective.items():
        if axes == ["O1"] and path.name != "SKILL.md":
            continue
        try:
            lines = read(path)
        except OSError:
            warnings.append(path.relative_to(root).as_posix() + " unreadable")
            continue
        rows = [(i, text) for i, text in prose(lines) if workflow.applicable(text, args)]
        entry = path.name == "SKILL.md"
        if entry:
            entry_commands.extend(lines)
        if "O1" in axes and entry and rows:
            starts = [i for i, text in rows if re.match(r"^##\s", text)]
            if not starts or starts[0] > rows[0][0]:
                starts.insert(0, rows[0][0])
            spans = [(api.estimate_tokens("\n".join(lines[i-1:j-1])), i, j-1)
                     for i, j in zip(starts, starts[1:] + [len(lines)+1])]
            size, lo, hi = max(spans)
            yield lead("O1", "入口最大章节", [location(api, root, path, lines, lo, hi)],
                       3 if size >= 1000 else 7, sectionTokens=size,
                       entryTokens=api.estimate_tokens("\n".join(lines)), sections=len(starts))
        if "O3" in axes and entry:
            links = linked_rules(api, root, rows, sizes, warnings, args, effective)
            if links:
                size, i, reference = max(links, key=lambda x: x[0])
                yield lead("O3", "入口直链中最大的规则文档", [location(api, root, path, lines, i, i)],
                           5 if size >= 1000 else 8, reference=reference, referenceTokens=size,
                           linkedDocs=len({x[2] for x in links}))
        body = [(i, text) for i, text in rows if not text.startswith("#")]
        for axis, pattern in PATTERNS.items():
            if axis not in axes:
                continue
            hits = [i for i, text in body if re.search(pattern, text, re.I)
                    and not workflow.PROTECTED.search(text)]
            if hits:
                # Limit to two nearby windows, never count occurrences as runtime actions.
                lo, hi = max(1, hits[0]-1), min(len(lines), hits[0]+1)
                sources = [location(api, root, path, lines, lo, hi)]
                if hits[-1] > hi + 1:
                    sources.append(location(api, root, path, lines, hits[-1]-1, min(len(lines), hits[-1]+1)))
                label = {"O2": "交互", "O4": "确定性处理", "O5": "写入或恢复"}[axis]
                yield lead(axis, label + "相关规则行", sources, 4 if entry else 6,
                           matchingLines=len(hits), sampleLines=hits[:6])
        if "O3" in axes:
            for i, text in body:
                if len(text) >= 50 and not workflow.PROTECTED.search(text):
                    duplicate[digest(text)].append(location(api, root, path, lines, i, i))
    for group in duplicate.values():
        if len(group) < 2:
            continue
        # A shared rule may co-load with either locale, but US and DE copies are alternatives.
        for country in ("us", "de"):
            same_route = [s for s in group if not (m := workflow.MARKET.search(s["file"]))
                          or m[1].lower() == country]
            if len(same_route) >= 2:
                yield lead("O3", "相同规则文本，核对是否同路径加载", same_route[:2], 3,
                           occurrences=len(same_route))
                break


def python_calls(api, root, path, lines, tree, axes, entry):
    if "O3" in axes:
        for name, line, fields in workflow.stdout_sources(tree):
            points = sorted({n for n, _ in fields[:3]} | {line})
            sources = [location(api, root, path, lines, n, n) for n in points]
            command = name[4:].replace("_", "-") if name.startswith("cmd_") else ""
            documented = path.name in entry and (not command or f"{path.name} {command}" in entry)
            yield lead("O3", "批量结果进入 JSON 输出，核对返回范围与过滤条件", sources,
                       (0 if len(fields) > 1 else 4) if documented else 8,
                       flow="json-output", emitter=name, documented=documented,
                       collections=len(fields), fields=[field for _, field in fields[:5]])
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        reads = defaultdict(list)
        writes = set()
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            op = getattr(node.func, "attr", "")
            if op in {"read_text", "read_bytes", "read_json", "read_csv"}:
                reads[ast.dump(node)].append(node.lineno)
            if op in {"write_text", "write_bytes", "post", "put", "patch", "upload", "commit", "save"} or (
                    op == "replace" and isinstance(node.func.value, ast.Name) and node.func.value.id == "os"
            ):
                writes.add(node.lineno)
        if "O3" in axes:
            for hits in reads.values():
                if len(hits) > 1:
                    spots = [location(api, root, path, lines, n, n) for n in sorted(set(hits))[:2]]
                    yield lead("O3", "同一函数内相同读取表达式", spots, 1, callSites=len(hits))
        if "O5" in axes and writes:
            for loop in ast.walk(fn):
                if isinstance(loop, (ast.For, ast.While, ast.AsyncFor)):
                    hits = sorted(n for n in writes if loop.lineno <= n <= loop.end_lineno)
                    if hits:
                        sources = [location(api, root, path, lines, loop.lineno, loop.lineno)]
                        if hits[0] != loop.lineno:
                            sources.append(location(api, root, path, lines, hits[0], hits[0]))
                        yield lead("O5", "循环中的潜在副作用", sources, 2, writeLines=len(hits))


def scripts(api, roots, axes, target, warnings, entry):
    clones = defaultdict(list)
    for root in roots:
        for path in api.production_scripts(root):
            if path.suffix != ".py" and "O6" not in axes:
                continue
            try:
                lines = read(path)
                if path.suffix == ".py":
                    tree = api.parse_python("\n".join(lines).lstrip("\ufeff"))
                    if "O6" not in axes:
                        yield from python_calls(api, root, path, lines, tree, axes, entry)
                        continue
                    units = [(n.lineno, n.end_lineno, digest(ast.dump(n))) for n in tree.body
                             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                else:
                    units = [(s["start"], s["end"], s["hash"])
                             for s in segments(lines, path.suffix, api.JS_DECL_RE) if s["name"] != "<module>"]
            except (SyntaxError, ValueError, OSError, RecursionError):
                warnings.append(f"{root.name}/{path.relative_to(root).as_posix()} skipped")
                continue
            for lo, hi, fingerprint in units:
                if hi-lo+1 >= 8:
                    clones[fingerprint].append(location(api, root, path, lines, lo, hi))
    for group in clones.values():
        by_skill = {s["skill"]: s for s in group}
        if len(by_skill) < 2 or (target and target not in by_skill):
            continue
        first = by_skill.pop(target or next(iter(by_skill)))
        yield lead("O6", "跨技能相同 Python 函数结构或 JS 声明段",
                   [first, next(iter(by_skill.values()))], 1, skills=1+len(by_skill))


def handoffs(api, roots, target, warnings):
    """Look for explicit calls or references, not inferred compatibility."""
    for folder in roots:
        path = folder / "SKILL.md"
        try:
            lines = read(path)
        except OSError:
            warnings.append(folder.name + "/SKILL.md unreadable")
            continue
        rows = list(prose(lines))
        for other in roots:
            if other == folder or (target and target not in {folder.name, other.name}):
                continue
            pattern = re.compile(r"(?<![a-z0-9-])" + re.escape(other.name) + r"(?![a-z0-9-])")
            hits = [i for i, text in rows if pattern.search(text)]
            if hits:
                yield lead("O6", "入口显式提及另一技能", [location(api, folder, path, lines, hits[0], hits[0])],
                           2 if any(other.name + "/" in lines[i-1] for i in hits) else 4,
                           referencedSkill=other.name, matchingLines=len(hits))


def inventory(api, repo, ledger, args):
    name = args.skill
    if args.library and args.focus not in {"ALL", "O6"}:
        raise SystemExit("ERROR: --library supports only O6")
    cross = args.library or args.focus == "O6"
    axes = list(CHECKS)[:5] if args.focus == "ALL" else [args.focus]
    if cross:
        axes = ["O6"]
    root = repo / "skills"
    roots = [p for p in sorted(root.iterdir()) if (cross or p.name == name)
             and re.fullmatch("[a-z0-9][a-z0-9-]*", p.name) and not p.is_symlink()
             and (p / "SKILL.md").is_file() and not (p / "SKILL.md").is_symlink()]
    if name and root / name not in roots:
        raise SystemExit("ERROR: Unknown or unsafe skill")
    issues, candidates = [], []
    entry_commands = []
    if cross:
        candidates.extend(handoffs(api, roots, name, issues))
    else:
        candidates.extend(documents(api, roots[0], axes, issues, args, entry_commands))
    if set(axes) & {"O3", "O5", "O6"}:
        candidates.extend(scripts(api, roots, axes, name, issues, "\n".join(entry_commands)))
    if not cross and any(s["file"].startswith("scripts/") for c in candidates for s in c["sources"]):
        entries = ledger.get("skills", {}).get(name, {}).get("entries", {})
        try:
            changes = (api.script_diff(repo, name, ledger)
                       if any(e.get("kind") == "script-block" for e in entries.values()) else {"files": []})
        except (OSError, RecursionError):
            issues.append("Incremental comparison unavailable")
            return axes, roots, candidates, issues
        parts = {f["path"]: f["parts"] for f in changes["files"]}
        for c in candidates:
            for s in c["sources"]:
                if s["file"].startswith("scripts/"):
                    s["auditState"] = "unreviewed"
                if s["file"] in parts:
                    s["auditState"] = next((p["state"] for p in parts[s["file"]]
                                           if p["start"] <= s["start"] <= p["end"]), "unreviewed")
    return axes, roots, candidates, issues


def rank(candidate):
    # Prefer demonstrated output paths and repeated calls over isolated wording.
    metrics = candidate["metrics"]
    states = {s.get("auditState") for s in candidate["sources"]}
    reasons = []
    if metrics.get("flow"):
        reasons.append("入口有对应命令" if metrics["documented"] else "入口未确认该命令，降低优先级")
    if "stale" in states:
        reasons.append("已审内容发生变更")
    if metrics.get("callSites", 0) > 1:
        reasons.append("同表达式多处读取")
    candidate["basis"] = reasons or ["静态位置待核实"]
    return (candidate["priority"], "stale" not in states,
            -metrics.get("collections", 0), -metrics.get("callSites", 0),
            -metrics.get("referenceTokens", 0), -metrics.get("matchingLines", 0), candidate["tokens"])


def run(api, repo, ledger, args):
    if args.scenario not in workflow.SCENARIOS:
        raise SystemExit("ERROR: --scenario must be one of " + ", ".join(workflow.SCENARIOS))
    if (args.library or args.focus == "O6") and (args.scale or args.matches is not None
            or args.changed_percent is not None or args.marketplace or args.scenario != "standard"
            or args.client != "shared"):
        raise SystemExit("ERROR: O6 inventories shared entrypoints only. Use scenario flags with O1–O5.")
    matches = 5 if args.matches is None else args.matches
    changed = 10 if args.changed_percent is None else args.changed_percent
    if matches < 0 or not 0 <= changed <= 100:
        raise SystemExit("ERROR: matches must be nonnegative and changed-percent must be 0..100")
    count, default = BUDGETS[args.budget]
    limit = args.max_tokens if args.max_tokens is not None else default
    if limit < 1:
        raise SystemExit("ERROR: --max-tokens must be positive")
    axes, roots, leads, issues = inventory(api, repo, ledger, args)
    counts = Counter(c["axis"] for c in leads)
    leads.sort(key=rank)
    selected, used, seen, windows = [], 0, set(), set()
    for distinct in (True, False):
        for c in leads:
            if len(selected) >= count:
                break
            if c in selected or (distinct and c["axis"] in seen) or c["tokens"] > limit-used:
                continue
            spans = {(s["skill"], s["file"], s["start"], s["end"]) for s in c["sources"]}
            if spans <= windows:
                continue
            windows.update(spans)
            seen.add(c["axis"])
            selected.append(c)
            used += c["tokens"]
    result = dict(mode="optimize", scope=args.skill or "library", scannedSkills=len(roots),
                  evidence="static", budget=args.budget, limit=limit, allocated=used,
                  candidates={axis: counts[axis] for axis in axes}, selected=selected,
                  remaining=len(leads)-len(selected), warnings=issues)
    result["route"] = dict(client=args.client, marketplace=args.marketplace, scenario=args.scenario)
    if (args.scale or args.matches is not None or args.changed_percent is not None
            or any(c["metrics"].get("flow") and c["metrics"]["documented"] for c in selected)):
        result["scale"] = workflow.simulate(api.estimate_tokens, matches, changed)
    if leads and not selected:
        result["minimumTokens"] = min(c["tokens"] for c in leads)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"静态线索（待核实） {result['scope']} 约 {used}/{limit} Token，候选 {result['candidates']}")
        for c in selected:
            print(f"{c['axis']} {c['signal']} {c['metrics']} 约 {c['tokens']} Token")
            for s in c["sources"]:
                print(f"  {s['skill']}/{s['file']}:L{s['start']}-{s['end']} {s.get('auditState', '')}")
            print("  " + "、".join(c["basis"]) + "。" + c["check"])
        if "scale" in result:
            print(f"合成模型（非目标实测）每条 1 行，命中上限 {matches} 条，变更 {changed}%")
            for row in result["scale"]["samples"]:
                print(f"  {row['records']} 条  输入 {row['input']['bytes']} B  "
                      f"输出 {row['full']['bytes']}→{row['filtered']['bytes']} B  "
                      f"约 {row['full']['estimatedTokens']}→{row['filtered']['estimatedTokens']} Token  "
                      f"正文读取 {row['fullReads']}→{row['incrementalReads']}")
        if "minimumTokens" in result:
            print(f"预算不足，最小完整证据约 {result['minimumTokens']} Token")
        if not leads:
            print("无静态命中，仍需结合实际使用场景验证。")
        for issue in issues[:5]:
            print("WARN", issue)
    return 0
