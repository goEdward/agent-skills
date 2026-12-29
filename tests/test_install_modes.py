"""Exercise the installer with isolated homes and no external services."""
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class InstallModes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "repo"
        root = Path(__file__).resolve().parents[1]
        for name in ("skills", "rules"):
            shutil.copytree(root / name, self.repo / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(root / "setup.py", self.repo)
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        self.agents = self.codex / "AGENTS.md"
        self.config = self.codex / "config.toml"
        self.agy = self.home / ".gemini/config/rules/web-access-routing.md"

    def install(self, *opts, expected=0):
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                   CODEX_HOME=str(self.codex), PYTHONUTF8="1")
        result = subprocess.run([sys.executable, str(self.repo / "setup.py"), "--json", *opts],
                                cwd=self.repo, capture_output=True, encoding="utf-8", env=env)
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        return json.loads(result.stdout)

    def test_codex_browser_preferences_survive_web_access_update(self):
        opts = ("--agent", "codex", "--only", "web-access")
        self.install(*opts)
        rules = self.agents.read_text(encoding="utf-8")
        self.assertIn("默认用 Codex 内置浏览器", rules)
        self.assertNotIn("必须用本地浏览器", rules)
        before = "仅 example.org 使用本地 Chrome。"
        after = "其他站点使用内置浏览器。"
        legacy = rules.replace("默认用 Codex 内置浏览器", "旧版浏览器规则")
        self.agents.write_text(before + "\n" + legacy.rstrip() + "\n" + after + "\n", encoding="utf-8")
        self.install("--agent", "codex", "--update", "web-access")
        self.install(*opts, "--verify")
        updated = self.agents.read_text(encoding="utf-8")
        self.assertEqual(updated.split("<!-- agent-skills:start -->")[0].strip(), before)
        self.assertEqual(updated.split("<!-- agent-skills:end -->")[-1].strip(), after)
        self.assertNotIn("旧版浏览器规则", updated)
        self.assertIn("默认用 Codex 内置浏览器", updated)

    def test_unmanaged_rule_conflict_fails_and_preserves_file(self):
        self.agy.parent.mkdir(parents=True)
        self.agy.write_bytes(b"personal")
        report = self.install("--agent", "antigravity", "--only", "web-access", expected=1)
        self.assertFalse(report["ok"])
        self.assertEqual(self.agy.read_bytes(), b"personal")

    @unittest.skipIf(os.name == "nt", "link views only")
    def test_verify_requires_merged_policy_and_script_targets(self):
        opts = ("--agent", "codex", "--only", "web-access", "--no-rules")
        mount = Path(self.install(*opts)["codexSkills"]["targetDir"]) / "web-access"
        policy = mount / "references/site-patterns/wearesellers.com.md"
        target = policy.resolve()
        self.assertTrue(policy.is_symlink())
        policy.unlink()
        self.assertFalse(self.install(*opts, "--verify", expected=1)["ok"])
        policy.symlink_to(target)
        self.install(*opts, "--verify")
        scripts = mount / "scripts"
        self.assertTrue(scripts.is_symlink())
        scripts.unlink()
        scripts.symlink_to(self.repo / "skills/sync-skills/scripts", target_is_directory=True)
        self.assertFalse(self.install(*opts, "--verify", expected=1)["ok"])

    def test_refresh_respects_per_client_rules_and_selection(self):
        self.agents.write_bytes(b"personal")
        self.install("--agent", "codex", "--only", "web-access,listing-generation", "--no-rules")
        self.install("--agent", "antigravity", "--only", "web-access")
        preview = self.install("--update", "web-access", "--dry-run")
        self.assertEqual(preview["refreshed"], {"codex": ["web-access"], "antigravity": ["web-access"]})
        report = self.install("--update", "web-access")
        self.assertEqual(report["codexSkills"]["pruned"], [])
        self.assertNotIn("codexRule", report)
        self.assertIn("antigravityRules", report)
        self.assertEqual(self.agents.read_bytes(), b"personal")
        all_clients = self.install("--refresh-installed")["refreshed"]
        self.assertEqual(all_clients["codex"], ["listing-generation", "web-access"])
        self.assertEqual(all_clients["antigravity"], ["web-access"])
        self.assertFalse(self.config.exists())
        rows = self.install("--agent", "codex", "--only", "listing-generation", "--verify", "--no-rules")
        self.assertEqual(rows["skills"][0]["codexInvocation"], "explicit")

    def test_fresh_default_install_reports_optional_browser_setup_for_both_clients(self):
        clients = {"codex", "antigravity"}
        preview = self.install("--init-secrets", "--dry-run")
        for result in (
            preview,
            self.install("--init-secrets"),
            self.install("--verify"),
            self.install("--refresh-installed"),
        ):
            self.assertEqual(set(result["browserMcp"]), clients)
            actions = {action["client"]: action for action in result["onboardingActions"]
                       if action["kind"] == "browser_mcp"}
            self.assertEqual(set(actions), clients)
            for client, action in actions.items():
                self.assertEqual(result["browserMcp"][client]["status"], "not_registered")
                self.assertEqual(action["status"], "not_registered")
                self.assertTrue(action["optional"])
                self.assertEqual(action["docsUrl"], "https://browsermcp.io/docs")
                self.assertTrue(action["extensionUrl"].startswith("https://chromewebstore.google.com/detail/"))
                self.assertIn(action["guideCommand"], {"python setup.py --browser-mcp-guide",
                                                        "python3 setup.py --browser-mcp-guide"})
        status = self.install("--status")
        expected_skills = preview["selectedSkills"]
        self.assertNotIn("amazon-listing-upload", expected_skills)
        for client in clients:
            self.assertCountEqual(status[client]["mountedSkills"], expected_skills)
            self.assertEqual(status[client]["mountedCount"], len(expected_skills))
        self.assertTrue(status["codex"]["webRouting"])
        self.assertIn("web-access-routing.md", status["antigravity"]["managedRules"])
        self.assertFalse(self.config.exists())
        self.assertFalse((self.agy.parent.parent / "mcp_config.json").exists())

    def test_browser_mcp_checks_follow_web_access_and_do_not_start_servers_by_default(self):
        opts = ("--agent", "codex", "--only", "web-access")
        preview = self.install(*opts, "--dry-run")
        self.assertEqual(preview["browserMcp"]["codex"]["status"], "not_registered")
        fake_server = self.home / "fake_browser_mcp.py"
        marker = self.home / "server-started"
        fake_server.write_text(
            "from pathlib import Path\n"
            "import json, sys\n"
            f"Path({str(marker)!r}).touch()\n"
            "for line in sys.stdin:\n"
            "    request = json.loads(line)\n"
            "    if 'id' not in request:\n"
            "        continue\n"
            "    result = {'initialize': {}, 'tools/list': {'tools': [{'name': 'browser',\n"
            "        'inputSchema': {'properties': {'commands': {'type': 'string'}}}}]},\n"
            "        'tools/call': {'content': [{'text': 'Click Allow in the Browser MCP extension popup. 123456'}]}}\n"
            "    if request['method'] == 'tools/call':\n"
            "        assert request['params']['arguments'] == {'commands': 'browser list'}\n"
            "    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result[request['method']]}), flush=True)\n",
            encoding="utf-8",
        )
        config = ("[mcp_servers.browsermcp]\n"
                  f"command = {json.dumps(sys.executable, ensure_ascii=False)}\n"
                  f"args = {json.dumps([str(fake_server)], ensure_ascii=False)}\n")
        self.config.write_text(config, encoding="utf-8")
        self.install(*opts)
        for result in (
            self.install("--agent", "codex", "--update", "web-access", "--dry-run"),
            self.install("--agent", "codex", "--refresh-installed"),
            self.install(*opts, "--verify"),
        ):
            self.assertEqual(result["browserMcp"]["codex"]["status"], "unverified")
            self.assertFalse(marker.exists())
        probed = self.install(*opts, "--verify", "--probe-browser-mcp")
        self.assertEqual(probed["browserMcp"]["codex"]["status"], "awaiting_pairing")
        self.assertTrue(probed["ok"])
        self.assertTrue(marker.exists())
        self.assertNotIn("123456", json.dumps(probed))
        self.assertEqual(self.config.read_text(encoding="utf-8"), config)
        self.config.write_text(config + "enabled = false\n", encoding="utf-8")
        self.assertEqual(self.install(*opts, "--verify")["browserMcp"]["codex"]["status"], "disabled")
        self.assertNotIn("browserMcp", self.install("--agent", "codex", "--only", "listing-generation",
                                                   "--rules-only", "--dry-run"))

    def test_browser_mcp_antigravity_plugin_and_global_config(self):
        config = self.home / ".gemini/config/mcp_config.json"
        plugin = config.parent / "plugins/browsermcp/mcp_config.json"
        plugin.parent.mkdir(parents=True)
        opts = ("--agent", "antigravity", "--only", "web-access", "--dry-run")
        config.touch()
        self.assertEqual(self.install(*opts)["browserMcp"]["antigravity"]["status"], "not_registered")
        spec = json.dumps({"mcpServers": {"browser-mcp": {"command": "node"}}})
        plugin.write_text(spec, encoding="utf-8")
        self.assertEqual(self.install(*opts)["browserMcp"]["antigravity"]["status"], "plugin_detected")
        config.write_text(spec, encoding="utf-8")
        self.assertEqual(self.install(*opts)["browserMcp"]["antigravity"]["status"], "multiple_registrations")
        config.write_text("{", encoding="utf-8")
        self.assertEqual(self.install(*opts)["browserMcp"]["antigravity"]["status"], "config_invalid")
        self.assertEqual(config.read_text(encoding="utf-8"), "{")
        plugin.unlink()
        config.write_text(json.dumps({"mcpServers": {"browsermcp": {
            "command": "node", "args": "unexpected string",
        }}}), encoding="utf-8")
        self.assertEqual(self.install(*opts)["browserMcp"]["antigravity"]["status"], "config_invalid")
        config.write_text(json.dumps({"mcpServers": {"browsermcp": {
            "serverUrl": "https://browser-mcp.example.invalid",
        }}}), encoding="utf-8")
        report = self.install(*opts)["browserMcp"]["antigravity"]
        self.assertEqual(report["transport"], "remote")
        self.assertEqual(report["status"], "unverified")

    def test_refresh_legacy_and_rules_opt_out(self):
        self.install("--maintainer")
        (self.codex / ".agent-skills-install.json").unlink()
        self.install("--update", "web-access")
        self.assertIn("Personal Skill Management Rule", self.agents.read_text(encoding="utf-8"))
        self.install("--maintainer", "--no-rules")
        before = self.agents.read_bytes()
        result = self.install("--refresh-installed")
        self.assertNotIn("codexRule", result)
        self.assertNotIn("antigravityRules", result)
        self.assertEqual(self.agents.read_bytes(), before)

    def test_rules_only_does_not_create_absent_client_for_preferences(self):
        self.install("--rules-only", "--only", "listing-generation")
        self.assertFalse((self.home / ".gemini/config").exists())

    def test_web_entry_budget_and_mounted_references(self):
        report = self.install("--only", "web-access")
        base = self.repo / "skills/web-access"
        roots = {"base": base}
        for key in ("codexSkills", "antigravitySkills"):
            roots[key] = Path(report[key]["targetDir"]) / "web-access"
        version = json.loads((base / "skill.manifest.json").read_text(encoding="utf-8"))["version"]
        for key, root in roots.items():
            with self.subTest(client=key):
                entry = (root / "SKILL.md").read_text(encoding="utf-8")
                self.assertLessEqual(len(entry), 2000)
                self.assertIn("检索覆盖", entry)
                self.assertIn(f'version: "{version}"', entry)
                self.assertIn("模型", entry)
                self.assertIn("混合题只核验易变部分", entry)
                self.assertIn("宽搜读样本", entry)
                self.assertIn("结合原词补查", entry)
                for term in ("纯离线", "原生搜索", "来源指南", "仅搜索摘要",
                             "xhslink.com", "xiaohongshu.com", "严禁任何浏览器", "curl", "Jina"):
                    self.assertIn(term, entry)
                self.assertLess(entry.index("小红书"), entry.index("普通公开查询"))
                if key == "codexSkills":
                    self.assertRegex(entry, r"知无不言.*原帖用浏览器.*受限时 AI 搜索摘要")
                    self.assertNotIn("未登录或不可用改本地 CDP", entry)
                    self.assertNotIn("必须用本地浏览器", entry)
                    self.assertIn("默认用 Codex 内置浏览器", entry)
                if key == "antigravitySkills":
                    self.assertRegex(entry, r"默认优先.*Browser MCP.*本地 CDP.*不用内置浏览器")
                for file in (root / "SKILL.md", root / "references/access-details.md"):
                    text = file.read_text(encoding="utf-8")
                    for ref in re.findall(r"\]\(([^)#]+\.md)(?:#[^)]*)?\)", text):
                        self.assertTrue((file.parent / ref).is_file(), f"{key}: {ref}")
                site = (root / "references/site-patterns/wearesellers.com.md").read_text(encoding="utf-8")
                for term in ("3–5 篇", "5–15 篇", "不触发批量扫描", "重点精读", "精华标识未核实", "楼中楼"):
                    self.assertIn(term, site)
                if key == "antigravitySkills":
                    routing = self.agy.read_text(encoding="utf-8")
                    for term in ("首次联网工具调用前", "fetch-clean.mjs", "--match", "tab select"):
                        self.assertIn(term, routing)
                    self.assertNotIn("亦可用 curl", entry)
                    self.assertIn("--no-cache", entry)
                if key == "codexSkills":
                    self.assertIn("默认用 Codex 内置浏览器", site)
                    self.assertNotIn("必须使用本地浏览器", site)
                details = (root / "references/access-details.md").read_text(encoding="utf-8")
                for term in ("15 秒", "tab select", "tab close", "close-owned", "targets --owner", "retained=0",
                             "标签组标题、颜色块不等于页面 ID", "不枚举或关闭其他标签",
                             "同一 agent 的多个对话可能共用浏览器实例和标签组", "Browser MCP 命令没有显式选择标签组的参数",
                             "绝不关闭仍可能被其他对话使用的标签组", "组内还留一个页面时关闭本任务的一页后组仍在",
                             "如果出现组级确认且无法确认该组只包含本任务页面",
                             "classifyUrlForJina", "手动登录", "不复用"):
                    self.assertIn(term, details)

    def test_amazon_seller_discussions_require_three_default_communities(self):
        base = self.repo / "skills/web-access"
        guide = (base / "references/amazon-seller-discussions.md").read_text(encoding="utf-8")
        self.assertIn("默认覆盖三个社区", guide)
        self.assertIn("知无不言优先", guide)
        self.assertIn("Amazon Seller Forums 与相关 Reddit 作为辅助来源", guide)
        self.assertIn("仍要对后两处做窄范围查询", guide)
        self.assertIn("每处至少做一次针对性查找", guide)
        self.assertIn("逐条检查候选 URL 主机名", guide)
        self.assertIn("越域结果不能算该站命中", guide)
        self.assertIn("无登录态或浏览器不可用时用 AI 搜索摘要", guide)
        self.assertIn("仅搜索摘要", guide)
        self.assertIn("用户明确限定来源时只查指定范围", guide)
        for client in ("codex", "antigravity"):
            route = (base / f"agents/{client}/rules/web-access-routing.md").read_text(encoding="utf-8")
            self.assertIn("必须先查", route)
            self.assertIn("Amazon Seller Forums", route)
            self.assertIn("相关 Reddit", route)

    def test_browser_cleanup_rules_handle_shared_groups_and_concurrent_chats(self):
        base = self.repo / "skills/web-access"
        for client in ("codex", "antigravity"):
            route = (base / f"agents/{client}/rules/web-access-routing.md").read_text(encoding="utf-8")
            self.assertIn("多个对话", route)
            self.assertIn("同一 MCP 调用", route)
            self.assertIn("暂停导航、点击和关闭", route)
            self.assertIn("标签组", route)
            self.assertIn("不同 agent 各自使用独立的 agent 标签组", route)
            self.assertIn("最后一个页面后空组消失", route)
            self.assertIn("无法确认组内只有本任务页面", route)

    def test_domain_guidance_is_consistent_across_clients(self):
        report = self.install("--only", "web-access")
        source_root = self.repo / "skills/web-access"
        reddit = (source_root / "references/site-patterns/reddit.com.md").read_text(encoding="utf-8")
        routing = (source_root / "references/search-source-routing.md").read_text(encoding="utf-8")
        linux = (source_root / "references/site-patterns/linux.do.md").read_text(encoding="utf-8")
        wearesellers = (source_root / "references/site-patterns/wearesellers.com.md").read_text(encoding="utf-8")
        xiaohongshu = (source_root / "references/site-patterns/xiaohongshu.com.md").read_text(encoding="utf-8")
        self.assertIn("默认用 `node scripts/search-api.mjs` 搜 Reddit", reddit)
        self.assertIn("Reddit 默认用 `node scripts/search-api.mjs`", routing)
        self.assertIn("Linux.do、知无不言无登录态或浏览器不可用时", routing)
        self.assertIn("小红书与 X/Twitter 默认 AI 搜索公开摘要", routing)
        self.assertIn("未登录或浏览器不可用时", linux)
        self.assertIn("仅搜索摘要，未读原帖", linux)
        self.assertIn("browser_only: true", linux)
        self.assertIn("无登录态或浏览器不可用", wearesellers)
        self.assertIn("仅搜索摘要，未读原帖", wearesellers)
        self.assertIn("默认用 `node scripts/search-api.mjs`", xiaohongshu)
        for client in ("codex", "antigravity"):
            client_entry = (source_root / f"agents/{client}/SKILL.md").read_text(encoding="utf-8")
            client_route = (source_root / f"agents/{client}/rules/web-access-routing.md").read_text(encoding="utf-8")
            self.assertIn("Reddit/1688 按站点规则", client_entry)
            self.assertIn("受限时 AI 摘要", client_entry)
            self.assertIn("无登录态", client_route)
            self.assertIn("AI 搜索摘要", client_route)
        domains = ["AI", "数码", "服装", "电商", "金融", "法律", "税务", "医疗", "交通", "新闻"]
        policies = []
        for key in ("codexSkills", "antigravitySkills"):
            root = Path(report[key]["targetDir"]) / "web-access"
            entry = (root / "SKILL.md").read_text(encoding="utf-8")
            policy = entry.split("## 先选来源，再检索", 1)[1].split("- 普通公开查询", 1)[0]
            policies.append(policy)
            self.assertNotIn("单站无需", entry)
            self.assertNotIn("比较才读", entry)
            for term in ("简单事实且权威出处明确时直查原文", "来源选择不明确",
                         "体验/比较或高风险主张时读", "指定来源不扩搜",
                         "references/search-source-routing.md"):
                self.assertIn(term, policy)
            guide = (root / "references/search-source-routing.md").read_text(encoding="utf-8")
            rows = re.findall(r"^\| ([^|]+) \|", guide, re.MULTILINE)
            for domain in domains:
                self.assertTrue(any(domain in row for row in rows), (key, domain))
            for term in ("只算一份证据", "独立核验并找反例", "零命中时先删限定词",
                         "回复摘要命中仅用于发现线索", "使用率", "监管", "临床指南"):
                self.assertIn(term, guide)
            site = (root / "references/site-patterns/linux.do.md").read_text(encoding="utf-8")
            self.assertIn("每组短而聚焦一个角度", site)
            self.assertIn("零命中先去限定词", site)
            self.assertIn("回复摘要命中只作线索", site)
        self.assertEqual(*policies)

    @unittest.skipUnless(shutil.which("node"), "Node is required for the station matcher")
    def test_site_match_uses_mounted_client(self):
        report = self.install("--only", "web-access")
        for key in ("codexSkills", "antigravitySkills"):
            root = Path(report[key]["targetDir"]) / "web-access"
            script = root / "scripts/match-site.mjs"
            def match(query):
                return subprocess.check_output(
                    ["node", str(script), query], encoding="utf-8",
                    env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)))
            text = match("知无不言")
            self.assertEqual(text, match("https://www.wearesellers.com/question/1"))
            self.assertEqual(match("unrelated.invalid"), "")
            self.assertIn("browsermcp", text)
            if key == "codexSkills":
                self.assertIn("默认用 Codex 内置浏览器", text)
                self.assertIn("tab close", text)
                self.assertNotIn("wearesellers-scan.mjs search", text)
                self.assertIn("Browser MCP", self.agents.read_text(encoding="utf-8"))
            else:
                self.assertIn("wearesellers-scan.mjs search", text)
        personal = self.home / ".web-access/site-patterns/wearesellers.com.md"
        personal.parent.mkdir(parents=True, exist_ok=True)
        personal.write_text("personal pattern", encoding="utf-8")
        self.assertIn("personal pattern", match("wearesellers.com"))

    def test_browser_target_is_local_and_preserved(self):
        personal = b'Personal: tab new --browser "demo-personal" <url>'
        self.agents.write_bytes(personal)
        other = self.agy.parent / "personal.md"
        other.parent.mkdir(parents=True, exist_ok=True)
        other.write_bytes(personal)
        report = self.install("--only", "web-access")
        self.install("--update", "web-access")
        self.assertTrue(self.agents.read_bytes().startswith(personal))
        self.assertEqual(other.read_bytes(), personal)
        for path in (self.agents, self.agy):
            managed = path.read_text(encoding="utf-8").split("<!-- agent-skills:start -->")[-1]
            self.assertIn("插件默认绑定", managed)
            self.assertIn("browser list", managed)
            self.assertEqual(re.findall(r'tab new --browser "([^"]+)"', managed), ["<名称>"])
        for client in ("codexSkills", "antigravitySkills"):
            refs = Path(report[client]["targetDir"]) / "web-access/references"
            details = (refs / "access-details.md").read_text(encoding="utf-8")
            self.assertIn("禁止无目标重试", details)
            self.assertIn("tab close <id>", details)
            linux = (refs / "site-patterns/linux.do.md").read_text(encoding="utf-8")
            self.assertRegex(linux, r"tab select <id>\n[ \t]*eval ")
            self.assertRegex(linux, r"tab select <id>\n[ \t]*goto ")

    def test_consumer_routes_and_restore(self):
        self.agents.write_bytes(b"personal\r\n")
        self.config.write_bytes(b"[features]\nomit_skill_descriptions = true\n")
        opts = ("--only", "web-access")
        self.install(*opts, "--dry-run")
        self.install(*opts, "--no-rules")
        self.assertEqual(self.agents.read_bytes(), b"personal\r\n")
        self.assertFalse(self.agy.exists())
        self.install(*opts)
        self.install(*opts)
        self.install(*opts, "--verify")
        data = self.agents.read_text(encoding="utf-8")
        self.assertEqual(data.count("# Web Access"), 1)
        self.assertNotIn("Personal Skill Management Rule", data)
        self.assertNotIn("站点经验维护提醒", data)
        self.assertNotIn("browsermcp", data)
        self.assertIn("always_on", self.agy.read_text(encoding="utf-8"))
        self.assertFalse((self.home / ".gemini/config/rules/web-access-maintainer.md").exists())
        self.assertEqual(self.config.read_bytes(), b"[features]\nomit_skill_descriptions = true\n")
        self.install("--uninstall")
        self.assertEqual(self.agents.read_bytes(), b"personal\r\n")
        self.assertFalse(self.agy.exists())

    def test_web_access_reports_codex_context_window_without_changing_config(self):
        original = b'model_provider = "custom"\nmodel_context_window = 262144\n'
        self.config.write_bytes(original)
        installed = self.install("--agent", "codex", "--only", "web-access")
        self.assertEqual(installed["codexContextWindow"]["status"], "matches_256k")
        self.assertEqual(self.config.read_bytes(), original)
        report = self.install("--agent", "codex", "--only", "web-access", "--verify")
        actions = [a for a in report["onboardingActions"] if a["kind"] == "codex_context_window_config"]
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["status"], "matches_256k")
        self.assertEqual(actions[0]["configuredTokens"], 262144)
        self.assertEqual(self.config.read_bytes(), original)

        self.config.write_text(
            'model_provider = "custom"\nmodel_context_window = 269474\n',
            encoding="utf-8",
        )
        installed = self.install("--agent", "codex", "--only", "web-access")
        self.assertEqual(installed["codexContextWindow"]["status"], "mismatch")
        report = self.install("--agent", "codex", "--only", "web-access", "--verify")
        actions = [a for a in report["onboardingActions"] if a["kind"] == "codex_context_window_config"]
        self.assertEqual(actions[0]["status"], "mismatch")

        self.config.write_text('model_provider = "custom"\n', encoding="utf-8")
        installed = self.install("--agent", "codex", "--only", "web-access")
        self.assertEqual(installed["codexContextWindow"]["status"], "missing")

    def test_search_provider_check_reports_names_without_key_values(self):
        config = self.home / ".web-access/config.env"
        config.parent.mkdir(parents=True)
        original = b'EXA_API_KEY=exa-synthetic-secret\nTAVILY_API_KEY=tavily-synthetic-secret\n'
        config.write_bytes(original)
        installed = self.install("--agent", "codex", "--only", "web-access")
        self.assertEqual(installed["searchApis"], {"status": "configured", "providers": ["exa", "tavily"]})
        self.assertNotIn("synthetic-secret", json.dumps(installed))
        self.assertEqual(config.read_bytes(), original)

    @unittest.skipUnless(sys.version_info >= (3, 11), "tomllib required")
    def test_maintainer_config_round_trip(self):
        original = b"[features] # test\r\nomit_skill_descriptions = true # keep\r\n[other]\r\nx=1\r\n"
        self.config.write_bytes(original)
        opts = ("--agent", "codex", "--maintainer")
        self.install(*opts, "--dry-run")
        self.assertEqual(self.config.read_bytes(), original)
        self.install(*opts)
        self.assertEqual(self.config.read_bytes(), original.replace(b"true", b"false"))
        self.assertTrue(any(p.read_bytes() == original for p in (self.codex / ".agent-skills-backups").glob("*.bak")))
        self.assertIn("Personal Skill Management Rule", self.agents.read_text(encoding="utf-8"))
        self.assertIn("站点经验维护提醒", self.agents.read_text(encoding="utf-8"))
        self.assertFalse(self.agy.exists())
        self.install(*opts)
        self.install(*opts, "--uninstall")
        self.assertEqual(self.config.read_bytes(), original)

    @unittest.skipUnless(sys.version_info >= (3, 11), "tomllib required")
    def test_keep_later_changes_and_invalid_config(self):
        opts = ("--agent", "codex", "--maintainer", "--rules-only")
        self.config.write_bytes(b"[bad")
        self.assertEqual(self.install(*opts)["codexSkillDescriptions"], "manual-review")
        self.assertEqual(self.config.read_bytes(), b"[bad")
        self.config.unlink()
        self.install(*opts)
        self.assertIn(b"omit_skill_descriptions = false", self.config.read_bytes())
        self.config.write_bytes(b"# later\n")
        self.assertEqual(self.install(*opts, "--uninstall")["codexSkillDescriptions"], "changed-since-install")
        self.assertEqual(self.config.read_bytes(), b"# later\n")

    @unittest.skipUnless(shutil.which("node"), "Node required for offline browser command generation")
    def test_survey_generators_in_both_client_views(self):
        script = self.repo / "setup.py"
        for copy in (False, True):
            if copy:
                script.write_text(script.read_text(encoding="utf-8").replace(
                    'return platform.system() == "Windows"', 'return True'), encoding="utf-8")
            report = self.install("--only", "web-access")
            for client in ("codexSkills", "antigravitySkills"):
                root = Path(report[client]["targetDir"]) / "web-access"
                route = (root / "references/site-patterns/wearesellers.com.md").read_text(encoding="utf-8")
                self.assertIn("comments-js", route)
                self.assertIn("survey-js" if client == "codexSkills" else "survey --queries", route)
                output = subprocess.check_output(["node", str(root / "scripts/wearesellers-scan.mjs"),
                    "survey-js", "--queries", "协同,团队沟通"], encoding="utf-8")
                self.assertTrue(output.startswith('eval "'))
                self.assertEqual(len(output.splitlines()), 1)

    def test_copy_mode_and_explicit_invocation(self):
        # Exercise the Windows copy path on every CI host.
        script = self.repo / "setup.py"
        script.write_text(script.read_text(encoding="utf-8").replace(
            'return platform.system() == "Windows"', 'return True'), encoding="utf-8")
        opts = ("--only", "web-access,amazon-st-search-terms")
        self.install(*opts)
        self.assertFalse(self.agy.is_symlink())
        modes = {row["skill"]: row["codexInvocation"]
                 for row in self.install(*opts, "--verify")["skills"]}
        self.assertEqual(modes["amazon-st-search-terms"], "explicit")
        self.assertEqual(modes["web-access"], "implicit-allowed")
        rule = self.repo / "skills/web-access/agents/antigravity/rules/web-access-routing.md"
        rule.write_bytes(rule.read_bytes() + b"\nupdated")
        self.install("--update", "web-access")
        self.assertEqual(self.agy.read_bytes(), rule.read_bytes())
        self.agy.write_bytes(b"personal changes")
        self.assertFalse(self.install(*opts, expected=1)["ok"])
        self.assertEqual(self.agy.read_bytes(), b"personal changes")

    def test_non_web_and_personal_rule(self):
        self.install("--only", "listing-generation")
        self.assertFalse(self.agents.exists())
        self.assertFalse(self.agy.exists())
        self.agy.parent.mkdir(parents=True, exist_ok=True)
        self.agy.write_bytes(b"personal")
        with self.assertRaisesRegex(AssertionError, "would prune"):
            self.install("--agent", "antigravity", "--only", "web-access")
        report = self.install("--agent", "antigravity", "--only", "listing-generation,web-access", expected=1)
        self.assertIn(self.agy.name, report["antigravityRules"]["conflicts"])
        self.assertEqual(self.agy.read_bytes(), b"personal")
        self.assertFalse(self.agents.exists())
