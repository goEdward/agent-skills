"""Static scenario filtering and bounded synthetic data-volume probes."""
from __future__ import annotations

import ast
import json
import re

# Positive opt-ins for conditional documents. Unknown paths remain visible.
CONDITIONAL = {
    "references/cdp-api.md": {"cdp"},
    "references/access-details.md": {"browser", "cdp"},
    "references/full_audit.md": {"full-audit"},
    "references/report_contract.md": {"full-audit"},
    "references/legacy_title_highlights.md": {"migration"},
    "references/fba-pricing.md": {"pricing"},
    "references/listing-card.md": {"notion"},
}
SCENARIOS = ("standard", "browser", "cdp", "full-audit", "migration", "pricing", "links-only", "notion", "all")
MARKET = re.compile(r"[_-](us|de)\.md$", re.I)
PROTECTED = re.compile(r"严禁|禁令|账号保护|登录墙|未授权|未经.{0,6}确认|禁止.{0,8}(?:操作|写入|推送)|"
                       r"不得.{0,6}自动|安全红线|without (?:approval|permission)|never (?:write|push)", re.I)


def allows(rel, args):
    country = MARKET.search(rel)
    if country and args.marketplace and country[1].upper() != args.marketplace:
        return False
    if args.scenario == "all":
        return True
    if rel == "references/full_listing_rules.md" and args.scenario == "migration":
        return False
    if rel.startswith("references/site-patterns/"):
        return False
    return rel not in CONDITIONAL or args.scenario in CONDITIONAL[rel]


def view(root, files, args):
    """Overlay only the selected client's files, preserving shared fallback."""
    selected = {}
    for path in files:
        if path.suffix != ".md":
            continue
        rel = path.relative_to(root).as_posix()
        if rel.startswith("agents/"):
            if not rel.startswith(f"agents/{args.client}/"):
                continue
            rel = rel.split("/", 2)[2]
            selected[rel] = path
        else:
            selected.setdefault(rel, path)
    return {rel: path for rel, path in selected.items() if allows(rel, args)}


def applicable(text, args):
    if args.scenario == "all":
        return True
    if args.scenario == "links-only" and re.match(r"^(?:[-*]\s*)?(?:启用定价时|定价结果|仅测算)", text.strip("* ")):
        return False
    if args.scenario != "full-audit" and re.match(r"^(?:\d+\.\s*)?(?:Development/audit contract|Read .*full_audit\.md)", text.lstrip("- ")):
        return False
    return True


def stdout_sources(tree):
    """Trace list growth to JSON stdout through local bindings and one helper return."""
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    bindings = {}
    emitters = []
    growth = {}
    for name, fn in functions.items():
        assigned = bindings[name] = {}
        for node in ast.walk(fn):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name) and node.value:
                        assigned[target.id] = node.value
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                for call in ast.walk(node):
                    if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                            and call.func.attr in {"extend", "append"} and isinstance(call.func.value, ast.Name)):
                        growth.setdefault((name, call.func.value.id), call.lineno)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
                for arg in node.args:
                    if (isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute)
                            and arg.func.attr == "dumps" and arg.args):
                        emitters.append((name, arg.args[0], node.lineno))

    def trace(name, value, seen, depth):
        if isinstance(value, ast.Name):
            key = (name, value.id)
            if key in seen:
                return
            seen.add(key)
            if key in growth:
                yield growth[key], value.id
            bound = bindings[name].get(value.id)
            if bound is not None:
                yield from trace(name, bound, seen, depth)
        elif isinstance(value, ast.Dict):
            for child in value.values:
                yield from trace(name, child, seen, depth)
        elif isinstance(value, (ast.ListComp, ast.DictComp)):
            yield value.lineno, "comprehension"
        elif (depth == 0 and isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
              and value.func.id in functions):
            callee = value.func.id
            for ret in ast.walk(functions[callee]):
                if isinstance(ret, ast.Return):
                    yield from trace(callee, ret.value, seen, depth+1)

    for name, value, line in emitters:
        sources = sorted(set(trace(name, value, set(), 0)))
        if sources:
            yield name, line, sources


def simulate(estimate, matches, change_percent):
    """Synthetic JSON only. No target code, private data or model calls."""
    results = []
    for n in (10, 100, 1000, 10000):
        changed = n * change_percent // 100
        warm = n - changed
        retained = min(matches, warm)
        rows = [{"id": f"{i:08d}", "url": f"https://example.org/item/{i:08d}"} for i in range(n)]
        def measure(data):
            text = json.dumps(data, ensure_ascii=False)
            return {"bytes": len(text.encode("utf-8")), "estimatedTokens": estimate(text)}
        stale = rows[warm:]
        results.append(dict(records=n, changed=changed, matched=retained,
                            input=measure(rows), full=measure({"links": rows[:warm], "stale": stale}),
                            filtered=measure({"links": rows[:retained], "stale": stale}),
                            fullReads=n, incrementalReads=changed))
    return dict(kind="synthetic", matches=matches, changePercent=change_percent,
                assumptions="One fixed-width row per record, one body read per changed record. No target execution.",
                samples=results)
