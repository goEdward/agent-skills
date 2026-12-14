# ip-infringement-check

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/ip-infringement-check`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `ip-infringement-check`，严禁覆盖本地隐私配置”即可。

零成本、零接入、免 API Key 的跨境/亚马逊产品侵权快速初筛 Skill，一份源码同时适配 **Antigravity / Codex / Claude Code** 及 **macOS / Windows / Linux**。

## 核心能力

- **美国商标实时直查（零 Key）**：动态发现 USPTO 官方 Trademark Search 接口，2ms 级查询有效（`Live`）商标、尼斯分类、持有人与 TSDR 链接，支持自动从 Listing 标题/五点提取高危品牌词批量排雷。
- **全球外观与发明专利检索（零 Key + 并发去重）**：直连 Google Patents 公开接口与官方 USPTO PPUBS 匿名会话（遇 503 自动熔断切换并复用会话），支持 `--aliases` 专利术语同义词并发合并去重、竞品持有人（`assignee`）反查与官方外观缩略图直链。
- **批量选品排雷（`batch` 子命令）**：支持一次性并发初筛多款候选产品（逗号分隔 / CSV / TXT），自动按 `HIGH / MEDIUM / LOW` 风险等级排序输出总表。
- **亚马逊前台信号交叉初判**：支持传入同款真实在售月数、FBA 卖家数与僵尸链接标记，避免单看上架时间误判。
- **美国版权局官方检索（零 Key）**：直查 US Copyright Office Public Records API，区分视觉艺术（`VA`）与文字作品（`TX`）登记。
- **人工深挖与以图搜图直达链接**：自动生成 WIPO、EUIPO（支持以图搜图）、TMview、USPTO、Google Lens 及微信搜一搜 TRO 预警关键词模板。

## 依赖与测试

- `scripts/ip_check.py` 仅使用 Python 3 标准库（内建 `urllib` + 系统 `curl` 双引擎回退，兼容代理与跨平台环境），支持 macOS/Linux（`python3`）与 Windows（`py -3` / `python`）。
- 隐私状态：**无本地私有配置、无 API Key、无业务数据依赖**。
- 运行单元测试：
  ```bash
  python3 -m unittest discover -s tests
  ```
- 快速实测示例：
  ```bash
  python3 scripts/ip_check.py scan --product "magnetic phone stand" --country US --brand "MagSafe"
  ```
