#!/usr/bin/env python3
"""Unit tests for skills/skill-auditor/scripts/auditor.py (macOS, Windows, Linux)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

AUDITOR_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "auditor.py"


def run_auditor(*args: str, repo: Path, ledger: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(AUDITOR_SCRIPT), "--repo", str(repo), "--ledger", str(ledger), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def create_synthetic_repo(root: Path) -> Path:
    (root / ".git").mkdir(parents=True, exist_ok=True)
    skill = root / "skills" / "demo-skill"
    (skill / "scripts").mkdir(parents=True, exist_ok=True)
    (skill / "references" / "site-patterns").mkdir(parents=True, exist_ok=True)
    (skill / "agents" / "antigravity" / "references").mkdir(parents=True, exist_ok=True)
    (skill / "tests").mkdir(parents=True, exist_ok=True)

    (skill / "SKILL.md").write_text(
        "---\n"
        "name: demo-skill\n"
        "description: Demo skill for testing auditor.\n"
        "---\n\n"
        "# Demo Skill\n\n"
        "See [core rules](references/core.md) and [missing](references/missing.md).\n"
        "Run `scripts/engine.py` with `--real-flag` and `--ghost-flag`.\n",
        encoding="utf-8",
    )
    (skill / "references" / "core.md").write_text(
        "# Core Rules\n\n## Validation\nFollow [secondary](secondary.md) strictly.\n"
        "```bash\n# shell comment not a heading\necho ok\n```\n",
        encoding="utf-8",
    )
    (skill / "references" / "secondary.md").write_text(
        "# Secondary Rules\n\n## Priority\nKeep budget safe.\n",
        encoding="utf-8",
    )
    (skill / "references" / "orphan.md").write_text(
        "# Forgotten Rule\n\nNever referenced anywhere.\n",
        encoding="utf-8",
    )
    (skill / "references" / "site-patterns" / "example-site.md").write_text(
        "# Site Pattern\n\nDynamically loaded by domain.\n",
        encoding="utf-8",
    )
    (skill / "agents" / "antigravity" / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: Antigravity override.\n---\n\n# Override\n",
        encoding="utf-8",
    )
    (skill / "agents" / "antigravity" / "references" / "core.md").write_text(
        "# Core Rules (Antigravity)\n\n## Validation\nOverride details.\n",
        encoding="utf-8",
    )

    # Python script with multiple functions, swallowed exception, deep nesting, long function, and TODO
    long_body = "\n".join(f"    total += {i}" for i in range(130))
    py_code = (
        "#!/usr/bin/env python3\n"
        "import argparse\n\n"
        "def tested_helper(x):\n"
        "    return x + 1\n\n"
        "def risky_loader(items):\n"
        "    # TODO: tighten error handling\n"
        "    for a in items:\n"
        "        if a:\n"
        "            for b in a:\n"
        "                if b:\n"
        "                    try:\n"
        "                        if b > 0:\n"
        "                            return b\n"
        "                    except Exception:\n"
        "                        pass\n"
        "    return 0\n\n"
        "def giant_processor(n):\n"
        "    total = n\n"
        f"{long_body}\n"
        "    return total\n\n"
        "def main():\n"
        "    p = argparse.ArgumentParser()\n"
        "    p.add_argument('--real-flag', action='store_true')\n"
        "    return p.parse_args()\n"
    )
    (skill / "scripts" / "engine.py").write_text(py_code, encoding="utf-8")

    js_code = (
        "export async function fetchPage(url) {\n"
        "  try {\n"
        "    return url;\n"
        "  } catch (err) {}\n"
        "}\n\n"
        "export function helperCalc(v) {\n"
        "  // FIXME: check boundary\n"
        "  const a = v + 1;\n"
        "  const b = a + 2;\n"
        "  const c = b + 3;\n"
        "  const d = c + 4;\n"
        "  const e = d + 5;\n"
        "  const f = e + 6;\n"
        "  const g = f + 7;\n"
        "  const h = g + 8;\n"
        "  const i = h + 9;\n"
        "  const j = i + 10;\n"
        "  const k = j + 11;\n"
        "  const l = k + 12;\n"
        "  const m = l + 13;\n"
        "  return m;\n"
        "}\n"
    )
    (skill / "scripts" / "browser.mjs").write_text(js_code, encoding="utf-8")

    (skill / "tests" / "test_engine.py").write_text(
        "def test_smoke():\n    assert tested_helper(1) == 2\n",
        encoding="utf-8",
    )
    return root


class AuditorTests(unittest.TestCase):
    def test_concurrent_record_preserves_all_ids_and_rejects_future_schema(self):
        from concurrent.futures import ThreadPoolExecutor
        def record(i):
            return run_auditor("ledger", "record", "--skill", "demo-skill", "--status", "deferred",
                               "--kind", "lens", "--target", f"D{i}", "--severity", "P1",
                               "--note", "check again", repo=self.repo, ledger=self.ledger)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for result in pool.map(record, range(1, 7)):
                self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(self.ledger.read_bytes())
        self.assertEqual(len({task["id"] for task in data["skills"]["demo-skill"]["deferred"]}), 6)
        data["schemaVersion"] = 999
        self.ledger.write_text(json.dumps(data), encoding="utf-8")
        before = self.ledger.read_bytes()
        self.assertNotEqual(record(7).returncode, 0)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_override_script_and_unicode_line_semantics(self):
        rel = "skills/demo-skill/agents/codex/scripts/extra.py"
        script = self.repo / rel
        script.parent.mkdir(parents=True)
        script.write_text("value = 'x\u2028a'\n", encoding="utf-8")
        def run(*args):
            return run_auditor(*args, repo=self.repo, ledger=self.ledger)
        self.assertIn("extra.py", run("map", "demo-skill", "--json").stdout)
        cmd = ("ledger", "record", "--skill", "demo-skill", "--status", "clean", "--kind", "script-block",
               "--target", "agents/codex/scripts/extra.py:B1", "--files", rel, "--lines", "1-1")
        result = run(*cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        script.write_text("value = 'x\u2028b'\n", encoding="utf-8")
        self.assertTrue(json.loads(run("map", "demo-skill", "--json").stdout)["ledger"]["stale"])
        script.write_bytes(b"# coding: latin-1\nvalue = '\xff'\n")
        self.assertNotEqual(run(*cmd).returncode, 0)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = create_synthetic_repo(Path(self._tmp.name) / "repo")
        self.ledger = Path(self._tmp.name) / "ledger.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_scope_and_nested_scripts(self):
        skill = self.repo / "skills/demo-skill"
        for folder in ("lib", "vendor", "fixtures", "generated"):
            sub = skill / "scripts" / folder
            sub.mkdir()
            (sub / "entry.py").write_text("pass\n", encoding="utf-8")
        def run(*args):
            return run_auditor(*args, repo=self.repo, ledger=self.ledger)
        self.assertEqual(len(json.loads(run("map", "demo-skill", "--json").stdout)["scripts"]), 3)
        cmd = ("ledger", "record", "--skill", "demo-skill", "--status", "clean", "--kind")
        for span in ("1-9999", "9000-9100"):
            self.assertNotEqual(run(*cmd, "script-block", "--target", "scripts/engine.py:B1",
                                    "--files", "skills/demo-skill/scripts/engine.py", "--lines", span).returncode, 0)
        pair = (*cmd, "rule-pair", "--target", "SKILL.md<->references/core.md", "--files")
        self.assertNotEqual(run(*pair, "skills/demo-skill/SKILL.md").returncode, 0)
        self.assertFalse(self.ledger.exists())
        self.assertEqual(run(*pair, "skills/demo-skill/SKILL.md,skills/demo-skill/references/core.md").returncode, 0)
        (skill / "references/core.md").write_text("changed", encoding="utf-8")
        self.assertEqual(len(json.loads(run("map", "demo-skill", "--json").stdout)["ledger"]["stale"]), 1)

    def test_diff_relocation_changes_and_missing(self):
        def run(*args):
            r = run_auditor(*args, repo=self.repo, ledger=self.ledger)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        src = self.repo / "skills/demo-skill/scripts/engine.py"
        src.write_text("def f():\n    return 1\n\ndef g():\n    return 2\n", encoding="utf-8")
        run("ledger", "record", "--skill", "demo-skill", "--kind", "script-block", "--target",
            "scripts/engine.py:B1", "--files", "skills/demo-skill/scripts/engine.py", "--lines", "1-5", "--status", "clean")
        before = self.ledger.read_bytes()
        def diff():
            return next(f for f in json.loads(run("diff", "demo-skill", "--json"))["files"] if f["path"].endswith("engine.py"))
        self.assertEqual(diff()["state"], "fresh")
        src.write_text("\n" + src.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(diff()["state"], "moved")
        src.write_text("LIMIT=3\ndef f():\n    return 1\n\ndef h():\n    return 4\n", encoding="utf-8")
        f = diff()
        self.assertEqual(f["state"], "partial")
        self.assertEqual(f["missingSymbols"], ["g"])
        self.assertEqual([p["state"] for p in f["parts"]], ["unreviewed", "moved", "unreviewed"])
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_legacy_range_without_git(self):
        def run(*args):
            r = run_auditor(*args, repo=self.repo, ledger=self.ledger)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        run("ledger", "record", "--skill", "demo-skill", "--kind", "script-block", "--target",
            "scripts/engine.py:B1", "--files", "skills/demo-skill/scripts/engine.py", "--lines", "4-5", "--status", "clean")
        data = json.loads(self.ledger.read_text(encoding="utf-8"))
        e = next(iter(data["skills"]["demo-skill"]["entries"].values()))
        del e["symbols"], e["anchor"]
        data["schemaVersion"] = 1
        self.ledger.write_text(json.dumps(data), encoding="utf-8")
        src = self.repo / "skills/demo-skill/scripts/engine.py"
        src.write_text("# new\n" + src.read_text(encoding="utf-8"), encoding="utf-8")
        out = json.loads(run("outline", "demo-skill", "scripts/engine.py", "--json"))
        self.assertEqual(out["blocks"][0]["ledgerState"], "partial")
        src.write_text(src.read_text(encoding="utf-8") * 2, encoding="utf-8")
        out = json.loads(run("outline", "demo-skill", "scripts/engine.py", "--json"))
        self.assertEqual(out["blocks"][0]["ledgerState"], "stale")

    def test_budgeted_plan_slice_and_record(self):
        def run(*args):
            return run_auditor(*args, repo=self.repo, ledger=self.ledger)
        def result(*args):
            r = run(*args, "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout)
        for budget, n in (("quick", 1), ("standard", 2), ("deep", 3)):
            plan = result("plan", "demo-skill", "--budget", budget, "--max-tokens", "3000")
            self.assertLessEqual(len(plan["selected"]), n)
            self.assertLessEqual(plan["allocated"], 3000)
            self.assertTrue(plan["selected"])
        cmd = ("slice", "demo-skill", "--symbol", "tested_helper", "--with-callers", "--with-tests")
        small = result(*cmd, "--max-tokens", "2")
        self.assertTrue(small["omitted"])
        self.assertIsNone(small["recordArgs"])
        self.assertLessEqual(small["tokens"], 2)
        src = self.repo / "skills/demo-skill/scripts/engine.py"
        with src.open("a", encoding="utf-8") as fp:
            fp.write("\ndef caller():\n    return tested_helper(2)\n")
        full = result(*cmd, "--file", "scripts\\engine.py")
        self.assertIn("test mention", full["content"])
        self.assertIn("caller scripts/engine.py", full["content"])
        self.assertIn("L4 def tested_helper", full["content"])
        self.assertFalse(self.ledger.exists())
        self.assertNotEqual(run("slice", "demo-skill", "--file", "../other/SKILL.md").returncode, 0)
        rec = [*full["recordArgs"], "--status", "clean"]
        self.assertEqual(run(*rec).returncode, 0)
        src.write_text(src.read_text(encoding="utf-8").replace("return x + 1", "return x + 3"), encoding="utf-8")
        self.assertNotEqual(run(*rec).returncode, 0)
        rule = result("slice", "demo-skill", "--file", "references/core.md")
        self.assertEqual(run(*rule["recordArgs"], "--status", "clean").returncode, 0)

    def test_git_verified_diff_and_deferred_priority(self):
        import shutil
        if not shutil.which("git"):
            self.skipTest("git unavailable")
        def run(*args):
            r = run_auditor(*args, repo=self.repo, ledger=self.ledger)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        src = self.repo / "skills/demo-skill/scripts/engine.py"
        for args in [("init", "-q"), ("add", "skills"), ("commit", "-qm", "fixture")]:
            subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.com",
                            "-c", "commit.gpgsign=false", "-c", "core.hooksPath=disabled-hooks", *args],
                           cwd=self.repo, check=True, capture_output=True)
        rec = ("ledger", "record", "--skill", "demo-skill")
        run(*rec, "--kind", "script-block", "--target", "scripts/engine.py:B1", "--lines", "4-5",
            "--files", "skills/demo-skill/scripts/engine.py", "--status", "clean")
        src.write_text(src.read_text(encoding="utf-8").replace("return x + 1", "return x + 4"), encoding="utf-8")
        data = json.loads(run("slice", "demo-skill", "--symbol", "tested_helper", "--json"))
        self.assertIn("-    return x + 1", data["content"])
        self.assertIn("+    return x + 4", data["content"])
        run(*rec, "--kind", "lens", "--target", "D3", "--status", "deferred", "--severity", "P0")
        plan = json.loads(run("plan", "demo-skill", "--json"))
        self.assertEqual(plan["selected"][0]["state"], "deferred")

    def test_only_comment_markers_and_lean_overview(self):
        root = self.repo / "skills/demo-skill/scripts"
        for name, code in [("demo.py", 'text = "# TODO"\n# FIXME\n'),
                           ("demo.js", 'const text = "// TODO";\n/* FIXME */\n')]:
            (root / name).write_text(code, encoding="utf-8")
            result = run_auditor("outline", "demo-skill", "scripts/" + name, "--json",
                                 repo=self.repo, ledger=self.ledger)
            self.assertEqual([h["line"] for h in json.loads(result.stdout)["hotspots"]], [2])
        def report(cmd, *args):
            r = run_auditor(cmd, *args, "--json", repo=self.repo, ledger=self.ledger)
            return json.loads(r.stdout)
        row = report("overview")["skills"][0]
        detail = report("map", "demo-skill")
        self.assertEqual(row["scriptLines"], detail["totalScriptLines"])
        self.assertEqual(row["l1Warnings"], len(detail["l1Warnings"]))

    def test_invalid_legacy_entries_never_fresh_and_corruption_is_preserved(self):
        def run(*args):
            return run_auditor(*args, repo=self.repo, ledger=self.ledger)
        cmd = ("ledger", "record", "--skill", "demo-skill", "--status", "clean", "--kind", "lens",
               "--target", "D1", "--files", "skills/demo-skill/SKILL.md")
        self.assertEqual(run(*cmd).returncode, 0)
        data = json.loads(self.ledger.read_text(encoding="utf-8"))
        entries = data["skills"]["demo-skill"]["entries"]
        target = "SKILL.md<->references/core.md"
        entries["rule-pair:" + target] = dict(entries.pop("lens:D1"), kind="rule-pair", target=target)
        self.ledger.write_text(json.dumps(data), encoding="utf-8")
        rules = json.loads(run("rules-map", "demo-skill", "--json").stdout)
        self.assertEqual(next(p["ledgerState"] for p in rules["recommendedPairs"]
                              if p["pair"].replace(" ", "") == target), "stale")
        self.ledger.write_text("{", encoding="utf-8")
        self.assertNotEqual(run(*cmd).returncode, 0)
        self.assertEqual(self.ledger.read_text(encoding="utf-8"), "{")

    def optimize(self, *args):
        r = run_auditor("optimize", *args, "--json", repo=self.repo, ledger=self.ledger)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_effective_client_and_marketplace(self):
        skill = self.repo / "skills/demo-skill"
        for client in ("codex", "antigravity"):
            (skill / "agents" / client).mkdir(exist_ok=True)
            (skill / "agents" / client / "SKILL.md").write_text("# Example\n询问输入\n", encoding="utf-8")
            result = self.optimize("demo-skill", "--client", client, "--focus", "O2")
            self.assertEqual(result["selected"][0]["sources"][0]["file"], f"agents/{client}/SKILL.md")
            self.assertEqual(result["candidates"]["O2"], 1)
        for country in ("us", "de"):
            (skill / f"references/native_copy_{country}.md").write_text(
                "请用户选择输入文件。\n" + "A common instruction that exists in both locales but cannot be loaded twice.",
                encoding="utf-8")
        data = self.optimize("demo-skill", "--client", "codex", "--focus", "O2",
                             "--marketplace", "de", "--budget", "deep")
        files = [s["file"] for item in data["selected"] for s in item["sources"]]
        self.assertIn("references/native_copy_de.md", files)
        self.assertNotIn("references/native_copy_us.md", files)
        result = self.optimize("demo-skill", "--focus", "O3", "--budget", "deep")
        self.assertFalse(any("occurrences" in c["metrics"] for c in result["selected"]))

    def test_rules_resolve_active_overlay_and_conditional_branches(self):
        skill = self.repo / "skills/demo-skill"
        client = skill / "agents/antigravity"
        (client / "SKILL.md").write_text("See [core](references/core.md) [CDP](references/cdp-api.md)\n",
                                        encoding="utf-8")
        (client / "references/core.md").write_text("x" * 380, encoding="utf-8")
        (skill / "references/cdp-api.md").write_text("z" * 3800, encoding="utf-8")
        def first(scenario):
            data = self.optimize("demo-skill", "--client", "antigravity", "--focus", "O3",
                                 "--scenario", scenario)
            return data["selected"][0]["metrics"]["referenceTokens"]
        self.assertEqual(first("standard"), 100)
        self.assertEqual(first("browser"), 100)
        self.assertEqual(first("cdp"), 1000)

    def test_protected_gate_and_legacy_routing(self):
        skill = self.repo / "skills/demo-skill"
        (skill / "SKILL.md").write_text("严禁操作，资料缺失请用户提供。", encoding="utf-8")
        for rel in ("legacy_title_highlights.md", "full_listing_rules.md"):
            (skill / "references" / rel).write_text("询问目标商品信息。", encoding="utf-8")
        for scenario, expected in (("standard", "full_listing_rules"), ("migration", "legacy_title_highlights")):
            data = self.optimize("demo-skill", "--focus", "O2", "--scenario", scenario)
            self.assertEqual(data["candidates"]["O2"], 1)
            self.assertEqual(data["selected"][0]["sources"][0]["file"], f"references/{expected}.md")

    def test_scale_and_documented_batch_output_ranking(self):
        skill = self.repo / "skills/demo-skill"
        (skill / "SKILL.md").write_text("询问用户。Run scripts/batch.py cache-diff", encoding="utf-8")
        (skill / "scripts/batch.py").write_text(
            "def build(rows):\n    links=[]\n    fresh=[]\n    for row in rows:\n"
            "        links.append(row)\n        fresh.extend(row)\n    return {'links': links, 'fresh': fresh}\n"
            "def cmd_cache_diff(args):\n    out=build(args.rows)\n    print(json.dumps(out))\n", encoding="utf-8")
        data = self.optimize("demo-skill", "--changed-percent", "0", "--matches", "2")
        self.assertEqual(data["selected"][0]["metrics"]["emitter"], "cmd_cache_diff")
        self.assertTrue(data["selected"][0]["metrics"]["documented"])
        rows = data["scale"]["samples"]
        self.assertEqual([r["records"] for r in rows], [10, 100, 1000, 10000])
        self.assertEqual(len({r["filtered"]["bytes"] for r in rows}), 1)
        self.assertEqual(rows[-1]["incrementalReads"], 0)
        self.assertGreater(rows[-1]["full"]["estimatedTokens"], rows[0]["full"]["estimatedTokens"])
        self.assertEqual(self.optimize("demo-skill")["scale"]["kind"], "synthetic")

    def test_scale_edges_and_invalid_args(self):
        data = self.optimize("demo-skill", "--scale", "--changed-percent", "100")
        for row in data["scale"]["samples"]:
            self.assertEqual(row["full"], row["filtered"])
            self.assertEqual(row["incrementalReads"], row["records"])
        for args in (("--matches", "-1"), ("--changed-percent", "101"), ("--scenario", "missing"),
                     ("--focus", "O6", "--scale")):
            r = run_auditor("optimize", "demo-skill", *args, repo=self.repo, ledger=self.ledger)
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(self.ledger.exists())

    def test_optimize_documents_and_budget(self):
        entry = self.repo / "skills/demo-skill/SKILL.md"
        entry.write_text("# Demo\n## Workflow\n询问用户缺少的列名。\n按日期排序并去重。\n"
                         "写入后回读。\n## Sample\n~~~\n请用户确认。上传文件。\n~~~\n",
                         encoding="utf-8")
        for axis in ("O1", "O2", "O4", "O5"):
            result = self.optimize("demo-skill", "--focus", axis.lower())
            self.assertEqual(result["evidence"], "static")
            self.assertEqual(list(result["candidates"]), [axis])
            lead = result["selected"][0]
            self.assertNotIn("grade", lead)
            self.assertEqual(lead["sources"][0]["file"], "SKILL.md")
            if axis != "O1":
                self.assertEqual(lead["metrics"]["matchingLines"], 1)
        tiny = self.optimize("demo-skill", "--max-tokens", "1")
        self.assertEqual(tiny["selected"], [])
        self.assertGreater(tiny["minimumTokens"], 1)
        self.assertFalse(self.ledger.exists())

    def test_optimize_script_locations_and_read_only(self):
        src = self.repo / "skills/demo-skill/scripts/probe.py"
        src.write_text("raise RuntimeError('must not execute')\n"
                       "def export(data, target):\n    a = data.read_text()\n    b = data.read_text()\n"
                       "    for x in (a, b):\n        target.write_text(x)\n", encoding="utf-8")
        self.ledger.write_text('{"schemaVersion":1,"skills":{}}', encoding="utf-8")
        before = (src.read_bytes(), self.ledger.read_bytes())
        for axis, starts in (("O3", [3, 4]), ("O5", [5, 6])):
            result = self.optimize("demo-skill", "--focus", axis)
            item = result["selected"][0]
            self.assertEqual([s["start"] for s in item["sources"]], starts)
            self.assertTrue(all(s["auditState"] == "unreviewed" for s in item["sources"]))
            self.assertEqual(result["allocated"], sum(s["tokens"] for s in item["sources"]))
        self.assertEqual(before, (src.read_bytes(), self.ledger.read_bytes()))

    def test_optimize_duplicate_text_in_same_view_only(self):
        skill = self.repo / "skills/demo-skill"
        text = "Unique detailed instruction about a complicated workflow. " * 2
        (skill / "SKILL.md").write_text(text, encoding="utf-8")
        (skill / "agents/antigravity/SKILL.md").write_text(text, encoding="utf-8")
        self.assertEqual(self.optimize("demo-skill", "--focus", "O3")["candidates"]["O3"], 0)
        (skill / "references/core.md").write_text(text, encoding="utf-8")
        self.assertEqual(self.optimize("demo-skill", "--focus", "O3")["candidates"]["O3"], 1)

    def test_optimize_library_clones_and_handoffs(self):
        peer = self.repo / "skills/peer-skill"
        (peer / "scripts").mkdir(parents=True)
        (peer / "SKILL.md").write_text("Use demo-skill/references/core.md\n", encoding="utf-8")
        code = "def reusable(x):\n" + "    x += 1\n" * 7 + "    return x\n"
        for folder in (peer, self.repo / "skills/demo-skill"):
            (folder / "scripts/shared.py").write_text(code, encoding="utf-8")
        scope = self.optimize("demo-skill")
        self.assertEqual(scope["scannedSkills"], 1)
        self.assertNotIn("O6", scope["candidates"])
        for cmd in [("--library",), ("demo-skill", "--focus", "O6")]:
            result = self.optimize(*cmd, "--budget", "deep")
            self.assertEqual(result["scannedSkills"], 2)
            self.assertEqual(result["candidates"], {"O6": 2})
            self.assertEqual({s["skill"] for s in result["selected"][0]["sources"]}, {"demo-skill", "peer-skill"})
            self.assertEqual(result["selected"][1]["metrics"]["referencedSkill"], "demo-skill")

    def test_optimize_invalid_and_missing_scope(self):
        for args in [(), ("../demo",), ("absent",), ("--library", "--focus", "O1"),
                     ("demo-skill", "--library"), ("demo-skill", "--max-tokens", "0")]:
            r = run_auditor("optimize", *args, repo=self.repo, ledger=self.ledger)
            self.assertNotEqual(r.returncode, 0)
            self.assertNotIn("Traceback", r.stderr)

    def test_optimize_js_and_bad_python_fallback(self):
        root = self.repo / "skills/demo-skill"
        (root / "scripts/bad.py").write_text("def broken(", encoding="utf-8")
        peer = self.repo / "skills/peer"
        (peer / "scripts").mkdir(parents=True)
        (peer / "SKILL.md").write_text("# Peer", encoding="utf-8")
        for folder in (peer, root):
            (folder / "scripts/work.mjs").write_text("export function x() {\n" + "  run();\n" * 8 + "}\n",
                                                     encoding="utf-8")
        result = self.optimize("--library")
        self.assertTrue(result["warnings"])
        self.assertEqual(result["selected"][0]["sources"][0]["file"], "scripts/work.mjs")

    def test_optimize_reference_sizes_and_explicit_budget(self):
        root = self.repo / "skills/demo-skill"
        text = "See `references/core.md`\nSee [other](references/secondary.md)\n"
        (root / "SKILL.md").write_text(text, encoding="utf-8")
        (root / "references/core.md").write_text("Long rule.\n" * 50, encoding="utf-8")
        opt = self.optimize("demo-skill", "--focus", "O3", "--budget", "deep")
        metrics = opt["selected"][0]["metrics"]
        self.assertEqual(metrics["reference"], "references/core.md")
        self.assertEqual(metrics["linkedDocs"], 2)
        for budget, maximum in (("quick", 1), ("standard", 2), ("deep", 3)):
            data = self.optimize("demo-skill", "--budget", budget, "--max-tokens", "200")
            self.assertLessEqual(len(data["selected"]), maximum)
            self.assertLessEqual(data["allocated"], 200)
            self.assertEqual(data["allocated"], sum(c["tokens"] for c in data["selected"]))

    def test_default_audit_does_not_import_optimizer(self):
        import shutil
        scripts = Path(self._tmp.name) / "minimal-audit"
        scripts.mkdir()
        for module in ("auditor.py", "incremental.py", "review.py"):
            shutil.copy2(AUDITOR_SCRIPT.parent / module, scripts / module)
        r = subprocess.run([sys.executable, str(scripts / "auditor.py"), "--repo", str(self.repo),
                            "--ledger", str(self.ledger), "plan", "demo-skill", "--json"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("optimize", json.loads(r.stdout))
        self.assertFalse(self.ledger.exists())

    def test_overview_and_map_detect_l1_warnings(self) -> None:
        ov = run_auditor("overview", "--json", repo=self.repo, ledger=self.ledger)
        self.assertEqual(ov.returncode, 0, ov.stderr)
        ov_data = json.loads(ov.stdout)
        self.assertEqual(len(ov_data["skills"]), 1)
        row = ov_data["skills"][0]
        self.assertEqual(row["skill"], "demo-skill")
        self.assertEqual(row["scripts"], 2)
        self.assertGreaterEqual(row["l1Warnings"], 3)

        mp = run_auditor("map", "demo-skill", "--json", repo=self.repo, ledger=self.ledger)
        self.assertEqual(mp.returncode, 0, mp.stderr)
        mp_data = json.loads(mp.stdout)
        warnings_blob = "\n".join(mp_data["l1Warnings"])
        self.assertIn("references/missing.md", warnings_blob)
        self.assertIn("references/orphan.md", warnings_blob)
        self.assertIn("--ghost-flag", warnings_blob)
        self.assertNotIn("--real-flag", warnings_blob)
        self.assertNotIn("site-patterns/example-site.md", warnings_blob)

    def test_outline_python_ast_blocks_and_hotspots(self) -> None:
        res = run_auditor(
            "outline",
            "demo-skill",
            "scripts/engine.py",
            "--chunk-lines",
            "60",
            "--json",
            repo=self.repo,
            ledger=self.ledger,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)

        # Ensure AST blocks cover entire file contiguously without splitting any function
        blocks = data["blocks"]
        self.assertGreaterEqual(len(blocks), 2)
        self.assertEqual(blocks[0]["start"], 1)
        self.assertEqual(blocks[-1]["end"], data["totalLines"])
        for i in range(len(blocks) - 1):
            self.assertEqual(blocks[i]["end"] + 1, blocks[i + 1]["start"])
        for sym in data["symbols"]:
            containing = [b for b in blocks if b["start"] <= sym["start"] and sym["end"] <= b["end"]]
            self.assertEqual(len(containing), 1, f"Symbol {sym['name']} was split across blocks")

        hotspot_kinds = {h["kind"] for h in data["hotspots"]}
        self.assertIn("swallowed-exception", hotspot_kinds)
        self.assertIn("long-function", hotspot_kinds)
        self.assertIn("deep-nesting", hotspot_kinds)
        self.assertIn("todo-marker", hotspot_kinds)
        self.assertIn("giant_processor", data["untestedFunctionsSample"])
        self.assertNotIn("tested_helper", data["untestedFunctionsSample"])

    def test_outline_js_empty_catch_and_todo(self) -> None:
        res = run_auditor(
            "outline",
            "demo-skill",
            "scripts/browser.mjs",
            "--json",
            repo=self.repo,
            ledger=self.ledger,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        hotspot_kinds = {h["kind"] for h in data["hotspots"]}
        self.assertIn("empty-catch", hotspot_kinds)
        self.assertIn("todo-marker", hotspot_kinds)
        self.assertIn("helperCalc", data["untestedFunctionsSample"])

    def test_rules_map_pairs_and_orphans(self) -> None:
        res = run_auditor("rules-map", "demo-skill", "--json", repo=self.repo, ledger=self.ledger)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)

        self.assertEqual(data["orphans"], ["references/orphan.md"])
        self.assertEqual(
            data["brokenReferences"],
            [{"source": "SKILL.md", "brokenRef": "references/missing.md"}],
        )
        pairs = {p["pair"] for p in data["recommendedPairs"]}
        self.assertIn("SKILL.md <-> references/core.md", pairs)
        self.assertIn("SKILL.md <-> agents/antigravity/SKILL.md", pairs)
        self.assertIn("references/core.md <-> agents/antigravity/references/core.md", pairs)
        self.assertIn("references/core.md <-> references/secondary.md", pairs)
        core_doc = next(d for d in data["docs"] if d["path"] == "references/core.md")
        heading_titles = [h["title"] for h in core_doc["headings"]]
        self.assertNotIn("shell comment not a heading", heading_titles)

    def test_ledger_hash_fresh_to_stale_and_deferred_resolve(self) -> None:
        out_before = json.loads(
            run_auditor("outline", "demo-skill", "scripts/engine.py", "--chunk-lines", "60", "--json", repo=self.repo, ledger=self.ledger).stdout
        )
        b1 = out_before["blocks"][0]
        line_range = f"{b1['start']}-{b1['end']}"

        rec = run_auditor(
            "ledger",
            "record",
            "--skill",
            "demo-skill",
            "--kind",
            "script-block",
            "--target",
            "scripts/engine.py:B1",
            "--status",
            "fixed",
            "--files",
            "skills/demo-skill/scripts/engine.py",
            "--lines",
            line_range,
            "--note",
            "Tightened exception handling in B1",
            repo=self.repo,
            ledger=self.ledger,
        )
        self.assertEqual(rec.returncode, 0, rec.stderr)

        # Immediately fresh in outline and ledger show
        out_fresh = json.loads(
            run_auditor("outline", "demo-skill", "scripts/engine.py", "--chunk-lines", "60", "--json", repo=self.repo, ledger=self.ledger).stdout
        )
        self.assertEqual(out_fresh["blocks"][0]["ledgerState"], "fresh")

        # Edit line inside B1 -> automatically turns stale
        engine_path = self.repo / "skills" / "demo-skill" / "scripts" / "engine.py"
        original = engine_path.read_text(encoding="utf-8")
        engine_path.write_text(original.replace("return x + 1", "return x + 2"), encoding="utf-8")

        out_stale = json.loads(
            run_auditor("outline", "demo-skill", "scripts/engine.py", "--chunk-lines", "60", "--json", repo=self.repo, ledger=self.ledger).stdout
        )
        self.assertEqual(out_stale["blocks"][0]["ledgerState"], "stale")

        # Deferred item lifecycle
        rec_def = run_auditor(
            "ledger",
            "record",
            "--skill",
            "demo-skill",
            "--kind",
            "lens",
            "--target",
            "D3",
            "--status",
            "deferred",
            "--severity",
            "P1",
            "--deferred-id",
            "D-99",
            "--note",
            "Follow up on retry backoff",
            repo=self.repo,
            ledger=self.ledger,
        )
        self.assertEqual(rec_def.returncode, 0, rec_def.stderr)
        shown = json.loads(run_auditor("ledger", "show", "demo-skill", "--json", repo=self.repo, ledger=self.ledger).stdout)
        self.assertEqual(len(shown["demo-skill"]["openDeferred"]), 1)
        self.assertEqual(shown["demo-skill"]["openDeferred"][0]["id"], "D-99")

        resolved = run_auditor(
            "ledger", "resolve", "--skill", "demo-skill", "--id", "D-99", repo=self.repo, ledger=self.ledger
        )
        self.assertEqual(resolved.returncode, 0, resolved.stderr)
        shown_after = json.loads(run_auditor("ledger", "show", "demo-skill", "--json", repo=self.repo, ledger=self.ledger).stdout)
        self.assertEqual(len(shown_after["demo-skill"]["openDeferred"]), 0)

    def test_ledger_privacy_guardrail_blocks_sensitive_notes(self) -> None:
        bad_notes = [
            "/Users/" + "alice/private/file.py",
            "C:\\Users\\" + "alice\\Documents\\secret.txt",
            "leaked " + "ghp_" + "synthetic12345",
            "contact " + "person" + "@corp-private.invalid",
        ]
        for bad in bad_notes:
            res = run_auditor(
                "ledger",
                "record",
                "--skill",
                "demo-skill",
                "--kind",
                "lens",
                "--target",
                "D4",
                "--status",
                "clean",
                "--note",
                bad,
                repo=self.repo,
                ledger=self.ledger,
            )
            self.assertNotEqual(res.returncode, 0, f"Expected privacy guardrail to block: {bad}")
            self.assertIn("blocked for public repo safety", res.stderr)

    def test_cross_skill_trigger_overlap_and_negative_clause_exclusion(self) -> None:
        # Add two colliding auto skills and one manual skill whose negative clause mentions their keywords
        auto_a = self.repo / "skills" / "pdf-writer"
        auto_a.mkdir(parents=True)
        (auto_a / "SKILL.md").write_text(
            "---\n"
            "name: pdf-writer\n"
            "description: Generate, format, and merge invoice PDF documents with custom typography and layout.\n"
            "---\n# PDF Writer\n",
            encoding="utf-8",
        )
        auto_b = self.repo / "skills" / "pdf-builder"
        auto_b.mkdir(parents=True)
        (auto_b / "SKILL.md").write_text(
            "---\n"
            "name: pdf-builder\n"
            "description: Build and merge invoice PDF documents with layout verification and typography checks.\n"
            "---\n# PDF Builder\n",
            encoding="utf-8",
        )
        manual_c = self.repo / "skills" / "sql-helper"
        (manual_c / "agents").mkdir(parents=True)
        (manual_c / "agents" / "openai.yaml").write_text(
            "policy:\n  allow_implicit_invocation: false\n",
            encoding="utf-8",
        )
        (manual_c / "SKILL.md").write_text(
            "---\n"
            "name: sql-helper\n"
            "description: Optimize Postgres SQL queries and indexes. Do not invoke implicitly for invoice PDF documents, typography, or layout requests.\n"
            "---\n# SQL Helper\n",
            encoding="utf-8",
        )

        ov = run_auditor("overview", "--json", repo=self.repo, ledger=self.ledger)
        self.assertEqual(ov.returncode, 0, ov.stderr)
        data = json.loads(ov.stdout)
        overlaps = data["triggerOverlaps"]

        pdf_overlap = next(
            (o for o in overlaps if set(o["skills"]) == {"pdf-writer", "pdf-builder"}),
            None,
        )
        self.assertIsNotNone(pdf_overlap, overlaps)
        assert pdf_overlap is not None
        self.assertEqual(pdf_overlap["risk"], "high")
        self.assertIn("invoice", pdf_overlap["sharedTerms"])
        self.assertIn("pdf", pdf_overlap["sharedTerms"])

        # Anti-trigger clause in sql-helper must NOT cause a false collision with pdf-writer/pdf-builder
        sql_overlaps = [o for o in overlaps if "sql-helper" in o["skills"]]
        self.assertEqual(sql_overlaps, [], sql_overlaps)

    def test_rules_map_directive_specificity_and_code_ratio(self) -> None:
        vague_doc = self.repo / "skills" / "demo-skill" / "references" / "vague.md"
        vague_doc.write_text(
            "# Loose Guidelines\n\n"
            "You may consider trying this optional approach if possible.\n"
            "建议可以酌情参考，尽量按需处理，也可以推荐其他做法。\n"
            "```python\n"
            "# must never always forbidden inside code block should not inflate prose strong count\n"
            "x = 1\n"
            "```\n",
            encoding="utf-8",
        )
        strict_doc = self.repo / "skills" / "demo-skill" / "references" / "strict.md"
        strict_doc.write_text(
            "# Hard Contract\n\n"
            "You must always validate input. Never skip checks. 必须校验，严禁跳过，不得泄露。\n",
            encoding="utf-8",
        )

        res = run_auditor("rules-map", "demo-skill", "--json", repo=self.repo, ledger=self.ledger)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        by_path = {d["path"]: d for d in data["docs"]}

        vague = by_path["references/vague.md"]
        self.assertEqual(vague["strongMarkers"], 0)
        self.assertGreaterEqual(vague["weakMarkers"], 8)
        self.assertTrue(vague["vagueSignal"])
        self.assertGreater(vague["codeRatio"], 0.3)

        strict = by_path["references/strict.md"]
        self.assertGreaterEqual(strict["strongMarkers"], 5)
        self.assertEqual(strict["weakMarkers"], 0)
        self.assertEqual(strict["directiveSpecificity"], 1.0)
        self.assertFalse(strict["vagueSignal"])

    def test_managed_copy_resolves_real_repo_and_repo_ledger(self) -> None:
        # Simulate Windows managed real-directory copy placed outside the Git repo
        import shutil

        copied_skill = Path(self._tmp.name) / "external-mount" / "skill-auditor"
        (copied_skill / "scripts").mkdir(parents=True)
        for module in AUDITOR_SCRIPT.parent.glob("*.py"):
            shutil.copy2(module, copied_skill / "scripts" / module.name)
        (copied_skill / ".agent-skills-managed.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "managedBy": "agent-skills",
                    "repoRoot": str(self.repo.resolve()),
                    "skill": "skill-auditor",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        # Ensure repo has skills/skill-auditor directory so default ledger resolves inside repo
        repo_auditor_dir = self.repo / "skills" / "skill-auditor"
        repo_auditor_dir.mkdir(parents=True, exist_ok=True)

        proc = subprocess.run(
            [sys.executable, str(copied_skill / "scripts" / "auditor.py"), "overview", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ov = json.loads(proc.stdout)
        self.assertEqual(Path(ov["repo"]).resolve(), self.repo.resolve())

        rec = subprocess.run(
            [
                sys.executable,
                str(copied_skill / "scripts" / "auditor.py"),
                "ledger",
                "record",
                "--skill",
                "demo-skill",
                "--kind",
                "lens",
                "--target",
                "D1",
                "--status",
                "clean",
                "--files",
                "skills/demo-skill/SKILL.md",
                "--note",
                "Verified from Windows managed copy",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(rec.returncode, 0, rec.stderr)
        self.assertTrue((repo_auditor_dir / "ledger.json").is_file())
        self.assertFalse((copied_skill / "ledger.json").exists())

        shown = subprocess.run(
            [sys.executable, str(copied_skill / "scripts" / "auditor.py"), "ledger", "show", "demo-skill", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(len(json.loads(shown.stdout)["demo-skill"]["fresh"]), 1)

    def test_ledger_validates_files_privacy_and_line_ranges(self) -> None:
        # Clean/fixed without --files must fail instead of writing a permanently stale empty-hash entry
        no_files = run_auditor(
            "ledger", "record", "--skill", "demo-skill", "--kind", "lens", "--target", "D1",
            "--status", "clean", "--note", "missing files",
            repo=self.repo, ledger=self.ledger,
        )
        self.assertNotEqual(no_files.returncode, 0)
        self.assertIn("--files is required", no_files.stderr)

        # Nonexistent or skill-relative --files must fail instead of hashing MISSING as forever-fresh
        missing_file = run_auditor(
            "ledger", "record", "--skill", "demo-skill", "--kind", "script-block", "--target", "scripts/engine.py:B1",
            "--status", "clean", "--files", "scripts/engine.py", "--note", "wrong relative path",
            repo=self.repo, ledger=self.ledger,
        )
        self.assertNotEqual(missing_file.returncode, 0)
        self.assertIn("Tracked file not found", missing_file.stderr)

        # Privacy guardrail must also block user paths passed via --files (macOS, Linux, Windows)
        for bad_file in (
            "/Users/" + "alice/agent-skills/skills/demo-skill/SKILL.md",
            "/home/" + "alice/agent-skills/skills/demo-skill/SKILL.md",
            "C:\\Users\\" + "alice\\agent-skills\\skills\\demo-skill\\SKILL.md",
        ):
            bad_res = run_auditor(
                "ledger", "record", "--skill", "demo-skill", "--kind", "lens", "--target", "D4",
                "--status", "clean", "--files", bad_file, "--note", "clean",
                repo=self.repo, ledger=self.ledger,
            )
            self.assertNotEqual(bad_res.returncode, 0, f"Expected privacy block for --files={bad_file}")
            self.assertIn("blocked for public repo safety", bad_res.stderr)

        # Traversal outside repo via --files must be blocked
        escape_res = run_auditor(
            "ledger", "record", "--skill", "demo-skill", "--kind", "lens", "--target", "D4",
            "--status", "clean", "--files", "../outside.txt", "--note", "escape",
            repo=self.repo, ledger=self.ledger,
        )
        self.assertNotEqual(escape_res.returncode, 0)
        self.assertIn("escapes repository root", escape_res.stderr)

        # Invalid --lines must fail instead of silently hashing full file
        for bad_lines in ("abc", "50-10", "0-10"):
            bad_ln = run_auditor(
                "ledger", "record", "--skill", "demo-skill", "--kind", "script-block",
                "--target", "scripts/engine.py:B1", "--status", "clean",
                "--files", "skills/demo-skill/scripts/engine.py", "--lines", bad_lines, "--note", "bad range",
                repo=self.repo, ledger=self.ledger,
            )
            self.assertNotEqual(bad_ln.returncode, 0, f"Expected invalid --lines rejection: {bad_lines}")
            self.assertIn("Invalid --lines range", bad_ln.stderr)

        # Optional L-prefix in --lines and Windows backslash in --target should normalize and match outline
        out_before = json.loads(
            run_auditor("outline", "demo-skill", "scripts/engine.py", "--chunk-lines", "60", "--json", repo=self.repo, ledger=self.ledger).stdout
        )
        b1 = out_before["blocks"][0]
        rec_win = run_auditor(
            "ledger", "record", "--skill", "demo-skill", "--kind", "script-block",
            "--target", "scripts\\engine.py:B1", "--status", "clean",
            "--files", "skills\\demo-skill\\scripts\\engine.py",
            "--lines", f"L{b1['start']}-L{b1['end']}", "--note", "Normalized Windows target and L-prefix",
            repo=self.repo, ledger=self.ledger,
        )
        self.assertEqual(rec_win.returncode, 0, rec_win.stderr)

        out_win = run_auditor(
            "outline", "demo-skill", "scripts\\engine.py", "--chunk-lines", "60", "--json",
            repo=self.repo, ledger=self.ledger,
        )
        self.assertEqual(out_win.returncode, 0, out_win.stderr)
        out_data = json.loads(out_win.stdout)
        self.assertEqual(out_data["script"], "scripts/engine.py")
        self.assertEqual(out_data["blocks"][0]["ledgerState"], "fresh")

    def test_outline_rejects_traversal_and_non_positive_chunk_lines(self) -> None:
        (self.repo / "README.md").write_text("# Root readme\n", encoding="utf-8")
        trav = run_auditor("outline", "demo-skill", "../../README.md", repo=self.repo, ledger=self.ledger)
        self.assertNotEqual(trav.returncode, 0)
        self.assertIn("escapes skills/demo-skill/", trav.stderr)

        bad_chunk = run_auditor(
            "outline", "demo-skill", "scripts/engine.py", "--chunk-lines", "0",
            repo=self.repo, ledger=self.ledger,
        )
        self.assertNotEqual(bad_chunk.returncode, 0)
        self.assertIn("--chunk-lines must be a positive integer", bad_chunk.stderr)


if __name__ == "__main__":
    unittest.main()
