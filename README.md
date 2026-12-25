# Agent Skills（跨平台 · 多 Agent 个人技能库）

一套同时适配 **macOS / Windows** 与 **Antigravity（反重力）/ Codex / Claude Code** 的 Skill 集合。

核心设计：**一个 Skill 一个独立大目录**，默认安装模式**仅安装业务 Skill，绝不自动安装同步工具或作者维护规则**；所有隐私配置物理隔离在仓库外部，**更新不覆盖本地隐私文件**。

---

## 🤖 直接让 AI 帮你一键安装 / 更新（默认干净模式）

你不需要懂 Git 或手动修改配置文件，直接把下面任意一句发给你的 **Antigravity / Codex / Claude Code**：

- **首次安装全部业务 Skill**（默认不装 `sync-skills` 和作者同步规则）：
  > 请按 `https://github.com/goEdward/agent-skills` 仓库 README 中的「给 AI 的安装协议」帮我安装所有业务 skill，不要覆盖我本地已有配置文件，并做安装后校验。
- **只安装其中某几个 Skill**：
  > 请按 `https://github.com/goEdward/agent-skills` 仓库 README 中的「给 AI 的安装协议」只帮我安装 `listing-generation` 和 `amazon-st-search-terms`（`--only`），并做安装后校验。
- **后续一键更新**：
  > 请帮我更新本地已安装的 `agent-skills` 到 GitHub 最新版并刷新挂载，严禁覆盖我的本地隐私配置文件。

### 首次安装及更新前检查依赖

1. 在仓库根目录用 Windows PowerShell `.\bootstrap.ps1` 或 macOS `sh bootstrap.sh` 探测 Python 3.10+。把返回的可执行文件路径用于后续命令。缺失时说明安装范围，经授权用 `.\bootstrap.ps1 -InstallPython` 或 `sh bootstrap.sh --install-python` 通过 winget 或 Homebrew 安装并复查。
2. 查看安装或更新预览 JSON 的 `missingDependencies`。`node` 对应 web-access 的 Node.js 22+ 脚本，`openpyxl` 用于上架模板处理（必需）和广告 Excel 输入（可选）。根据实际需要和授权，分别执行 `python3 setup.py --install-deps node` 或 `python3 setup.py --install-deps openpyxl`。安装命令单独执行，每次只装一项。包管理器缺失、权限受限或复查失败时，报告具体缺口。
3. 重新预览并按原协议验证。跨系统回归只使用仓库中的合成样例，真实报告、商品信息和浏览器数据保留在本地。

已有安装先执行[统一更新协议](#update-protocol)。首次安装先读[客户端配置与恢复](#install-policy)。

<a id="update-protocol"></a>
### 统一更新协议

用户要求更新一个或多个已安装技能时执行。普通业务请求不触发更新。不要为更新业务技能额外安装维护工具。以下命令在仓库根执行，Windows 可将 `python3` 换成 `py -3`。

1. **定位来源。** 对照入口的 `metadata.repository`、`metadata.source_path` 和清单，沿软链接或受管副本标记定位真实 Git 根。检查 `git remote -v`、分支及工作区，勿输出带凭据的地址。保留用户的 Fork。来源不符、分支分叉或有未保存改动时先保护现场，不强制重置。
2. **记录更新前状态。** 运行 `python3 setup.py --status --json`，按客户端分别保存 `mountedSkills`、规则状态、原模式、安装参数及旧提交号。旧版无清单时从软链接目标或副本标记核对，不能凭数量猜测。核实本地配置、受管区和自定义文件，敏感备份留在仓库外。不要把未安装客户端当成目标。
3. **拉取并核对差异。** 确认上游后执行 `git pull --ff-only`，核对新提交和安装脚本变更。共用检出目录会影响指向它的其他技能。要求严格隔离时先另建检出核对影响。ZIP 或手工复制安装先在独立目录取得新版并比对，不能向未知目录直接覆盖或自动接管。
4. **按原范围预览。** 单项用 `python3 setup.py --update web-access --dry-run --json`，全部用 `python3 setup.py --refresh-installed --dry-run --json`，可加 `--agent CLIENT` 限定客户端。Windows 用 `py -3`。两者只刷新当前仓库能识别的已有挂载，不拉取代码、不安装新项、不清理未选项。单项更新只限制挂载刷新，共用 Git 检出仍可能影响其他链接。Codex 和 Antigravity 在各自配置目录以 `.agent-skills-install.json` 记录维护规则与规则写入偏好，旧版只沿用可识别的受管规则。曾跳过规则或授权不明确时追加 `--no-rules`。增量刷新不写 Codex 描述开关。
5. **检查全局影响。** 将现有受管规则与新版模板对照，检查新增、过期、冲突和意外移除项。已授权的受管规则随挂载刷新。超出原授权范围的新全局配置先说明并确认。保留个人规则、隐私文件、调用偏好和浏览器配置。禁止用 `--force` 解决冲突。
6. **刷新与验收。** 预览无误后去掉 `--dry-run` 执行，再按客户端运行 `python3 setup.py --agent CLIENT --only NAMES --verify --json`（NAMES 为该端完整已装清单，沿用原维护者和规则选项），另运行 `python3 setup.py --status --json`。核对各端清单、入口内容、覆盖层、规则、禁用项、警告和缺失配置。选中 web-access 时一并检查 [Browser MCP](#browser-mcp-onboarding)，包括已有安装。若原来用 `--no-rules`，另比对原有全局文件未被改写。即使没有新提交也应检查挂载是否过期。
7. **汇报。** 列出版本或提交变化、影响的客户端和技能、规则与配置变更、保留项、验收结果和未解决问题。区分文件已刷新与新会话实际触发。更新不授权推送、改远端或上传本地配置。

### 给 AI 的标准安装 / 更新协议（AI Agents: Follow Strictly）

当你受用户委托安装或更新本仓库时，**严格按以下 5 步执行**，不要手写软链接或手动改写各 Agent 内部配置：

1. **获取或更新仓库到本地目录**（如 `~/agent-skills` 或用户指定路径 `<dir>`）：
   - 已有 Git：首次执行 `git clone https://github.com/goEdward/agent-skills.git "<dir>"`；更新执行 `git -C "<dir>" pull --ff-only`。
   - 无 Git 环境兜底：下载仓库 ZIP（`https://github.com/goEdward/agent-skills/archive/refs/heads/main.zip`）解压至 `<dir>`。
2. **始终通过 `setup.py` 执行挂载**（macOS / Linux 使用符号链接；**Windows 使用带内容哈希校验的受管真实目录副本**，彻底避免 Antigravity / Codex 前端扫描跳过 Windows 目录联接 `Junction` 导致界面不显示，同时无需管理员权限；默认就是干净的使用者模式，不会安装 `sync-skills`、`skill-auditor` 或维护者规则）：
   - macOS / Linux：`python3 "<dir>/setup.py" --init-secrets`（只装部分时加 `--only listing-generation,amazon-st-search-terms`）
   - Windows：`py -3 "<dir>\setup.py" --init-secrets`（无 `py` 时用 `python`；重跑会自动把旧版 Junction 迁移为受管真实目录，并在 `git pull` 后按哈希自动同步最新内容）
   - 若用户本机已有同名非托管目录导致 `SKIP`，**不要擅自加 `--force` 强删**，先检查旧目录是否有未迁移的隐私文件并向用户确认。
3. **运行安装后结构化验收与冲突排查**：
   - `python3 "<dir>/setup.py" --verify --json`（沿用安装时的 `--agent`、`--only`、`--maintainer` 和 `--no-rules` 等选择参数）。
   - 必须检查 `errors`、`onboardingActions` 与每个 Skill 的 `mounts` / `secrets.status`（区分 `configured` 与未填写的 `template_default` / `template_placeholder`）。
   - **Antigravity 旧插件去重**：若校验输出出现 `legacy_plugin`（说明 `~/.gemini/config/plugins/<name>` 存在同名旧插件，会导致 `/` 菜单重复或遮挡新版），**不要手动修改 `~/.gemini/config/config.json` 或直接删除插件目录**，而是输出直达链接 `[<name>](customization://<name>)`，引导用户在 Customizations 页面一键关闭或卸载旧插件。
   - **冲突目录告警**：若出现 `conflict_non_managed`（`SKIP`），必须明确提醒用户当前生效的仍是旧目录，确认无未迁移隐私后再决定是否替换。
4. **按验收结果协助配置与复核客户端入口**：
   - **运行时依赖**（如 `openpyxl`、Node.js 22+）：说明缺项影响，按用户授权协助安装并验收。
   - **web-access**：公开网页和搜索可直接使用。需要登录态浏览时，按 [Browser MCP 安装与验收](#browser-mcp-onboarding) 协助配置；不可用时可按客户端流程配置本地 CDP。`template_default` 只表示 CDP 配置仍为默认值。
   - **`amazon-ads-optimizer` 仍是 `template_placeholder`**：告知 `~/.config/agent-secrets/amazon-ads-optimizer/products.json` 路径，提示可直接从旧设备拷贝真实文件过来或稍后录入（不阻塞其他 Skill 使用）。
   - **界面可见性复核**：提醒用户在 Antigravity `/` 菜单或 Customizations 列表中确认新装的 Skill 已正常出现（若刚装完页面未刷新，重开一次列表即可）。
5. **🔒 本地隐私文件永不覆盖红线（CRITICAL）**：
   - `~/.config/agent-secrets/**` 与 `~/.web-access/**` 属于用户本机私有数据，位于 Git 仓库之外。
   - **更新或重装时，绝对禁止删除、清空或用仓库内 `templates/` 覆盖任何已存在的本地隐私/配置文件**。
   - `--init-secrets` 仅在目标文件不存在时从模板创建；若模板新增了字段，仅对比提示用户手动补充。

---

<a id="browser-mcp-onboarding"></a>
### Browser MCP 安装、更新与验收

需要登录态浏览时，在仓库根目录运行 `python3 setup.py --browser-mcp-guide`（Windows 可用 `py -3` 或 `python`）。在打开的引导页点击 **打开官方扩展安装页**。装好扩展后回到引导页，选 Codex 或 Antigravity，点击 **复制配对提示词**，粘贴到对应客户端的新会话并发送。按助手提示核对配对码并点击 **Allow**，再回复「已允许」以完成测试。也可以在文件管理器直接打开 `browser-mcp-setup.html`。

选择或刷新 `web-access` 时，`setup.py` 会检查 Codex 和 Antigravity 的 `browserMcp` 状态，并在 `onboardingActions` 给出下一步和官方文档链接。安装、更新、预览和默认验收只读检查配置。Antigravity 也会识别插件目录中的注册。`plugin_detected` 表示找到插件配置，需要在客户端确认是否启用。`unverified` 表示发现全局注册，连接仍待验收。

协助用户安装时，先提供可点击的 **安装官方扩展** 链接（`extensionUrl`）。客户端支持快捷回复时，同时提供 **扩展装好了，开始配对** 和 **暂时跳过** 两个选项。用户选择开始配对后即可按授权协助注册，无需另开会话复制提示词。需要切换客户端或重开会话时，提供 **打开配置引导**（在仓库根目录执行 `guideCommand`），让用户复制对应客户端的提示词继续。

- `not_registered` 且用户需要本机浏览器时，按[官方安装文档](https://browsermcp.io/docs)协助注册官方服务，并检查目标浏览器配置文件是否已有[官方扩展](https://chromewebstore.google.com/detail/bjfgambnhccakkhmkepdoekmckoijdlc)。复用已有组件，按用户授权补齐缺项。遇到 `disabled`、`multiple_registrations` 或 `config_invalid` 时，先核对现有配置再处理。
- 用 `python3 setup.py --agent CLIENT --only web-access --verify --probe-browser-mcp --json` 检查可信的本地 stdio 注册（Windows 可用 `py -3`）。此选项会运行配置中的服务命令，握手后查询 `browser list`，并报告启动失败、等待配对、扩展未连接、已连接或无法确认。插件注册、远程服务和旧版工具可在客户端新会话中验收。
- `awaiting_pairing` 时，引导用户在扩展弹窗核对客户端显示的配对码并点击 Allow。`browser_disconnected` 时先确认目标浏览器已打开、扩展已启用。完成连接后，在客户端新会话中新建公开测试页、读标题并关闭。`connected` 只确认浏览器连接；客户端实际网页操作需要单独验收。
- Browser MCP 为可选能力。报告安装结果时，说明 Skill 挂载、公开网页和本机浏览器各自的验证结果。保留已有配置和配对关系。

<a id="install-policy"></a>
### 客户端配置与恢复

安装前先确认用户要用的客户端和已有安装方式。只装一个客户端时指定 `--agent codex`、`--agent antigravity` 或 `--agent claude`。默认 all 包括 Codex、Antigravity 和已安装的 Claude Code。先带 `--dry-run` 预览并告知全局影响。只改本仓库管理的部分。更新时沿用原模式与选项，避免切换模式删除已有维护者规则。普通 `--only` 是安装目标集合，若会清理既有挂载则拒绝执行。更新请用 `--update`。单装 opt-in Skill 为增量。

首次安装可先运行默认预览和安装，再用同一客户端参数执行验收。若选中 `web-access`，按 [Browser MCP 安装与验收](#browser-mcp-onboarding) 处理报告中的可选浏览器能力。

| 客户端 | 普通安装选中 web-access | 维护者模式追加行为 |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | 在 CODEX_HOME（默认 `~/.codex`）下的 AGENTS.md 受管区写入简短联网指引。保留其他指令。只读检查 config.toml 中 `web_search` 和自定义 provider 的 `supports_standalone_web_search`，输出状态与建议，不修改配置 | 加入技能管理规范。显式传 `--maintainer` 时将现有或新增的 `[features]` 下 `omit_skill_descriptions` 设为 false，已有 true 也会调整。重启 Codex |
| [Google Antigravity](https://antigravity.google/docs/skills/) | 在 `~/.gemini/config/rules/web-access-routing.md` 安装 always_on 规则，使用本端的浏览器流程 | 另装 skills-management.md，不写 Codex 配置 |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | 不作为独立安装目标，不改 GEMINI.md。可能从共享的 `~/.agents/skills` 发现技能，用 `/skills list all` 检查实际来源 | 不套用 Antigravity 或 Codex 全局规则 |
| Claude Code | 挂载所选技能，不写其他客户端的全局规则 | 仅增加选定维护技能 |

- 规则只要求先加载联网技能，完整浏览器流程在各端 Skill 内。纯离线任务跳过。对小红书只用公开搜索摘要并标注“仅搜索摘要”，不访问原站。
- 不希望写入全局规则和描述设置时加 `--no-rules`，已安装的规则保持原状。只处理规则时加 `--rules-only`。显式选中 sync-skills 也会加入维护规则，但单独指定该技能不会自动修改描述开关。
- Codex CLI 0.176.0 起默认初始列表省略描述。普通用户可自行选择开启描述显示，安装 AI 不自动更改。自动维护 TOML 需要 Python 3.11+，无法安全合并时保留原文件并提示。只显示名称或打开描述都不保证命中。
- 选中 web-access 时，Codex 安装验收会报告原生搜索配置状态。自定义 Responses provider 需显式声明 `supports_standalone_web_search = true` 才能暴露兼容的独立搜索端点；需要实时搜索时将顶层 `web_search = "live"` 设为 live。安装器只读检查、不改动 config.toml，也不能替代真实搜索调用。Responses Lite 不会因这项检查自动关闭，传输与上游端点还需实际验收。
- 修改前在对应文件同级的 `.agent-skills-backups/` 存放本机快照。含私有数据，禁止提交或共享。规则同名冲突、备份校验失败、配置无法解析时检查报告，禁止强制覆盖。维护者仅在自有仓库中使用 `--maintainer`。
- 按客户端卸载前先用 `python3 setup.py --agent codex --uninstall --dry-run` 预览，确认后去掉 `--dry-run`。Windows 用 `py -3`。卸载范围为该端全部受管挂载和规则，不能和 `--only` 合用。仅移除规则可追加 `--rules-only`。Codex 会移除受管区，若安装器改过 config.toml 且之后无变动，恢复原文件或移除安装器新建的文件。出现 `changed-since-install` 时保留现状，对照备份手动合并。用户密钥、备份和个人文件均保留。

### 使用与触发验收

自动表示允许客户端选择，手动表示直接点名。安装 AI 应向用户说明下表中已选技能的用途。除联网规则外，不把触发词表写入全局配置。业务技能涉及联网时遵守对应端的 web-access 流程。

| Skill | 调用 | 示例请求 |
| --- | --- | --- |
| web-access | 联网优先 | 搜知无不言卖家用什么办公软件 |
| bookmarks-to-notion | 自动 | 把这几个选品链接整理到 Notion，先预览 |
| amazon-seller-intel | 自动 | 查卖家，看看这家店有哪些关联公司 |
| fba-clearance-eval | 自动 | 比较 FBA 清库存和移除成本 |
| ip-infringement-check | 自动 | 排查这款商品的外观专利风险 |
| listing-generation | 手动 | 用 $listing-generation 给这款产品写美国站 Listing |
| amazon-ads-optimizer | 手动 | `$amazon-ads-optimizer` 分析这份广告报表 |
| amazon-st-search-terms | 手动 | `$amazon-st-search-terms` 生成美国站后台词 |
| sync-skills | 维护者安装后可自动 | 同步技能，先审查变更 |
| skill-auditor | 手动 | `$skill-auditor` 检查规则冲突 |

以上点名语法以 Codex 为例。其他客户端可直接说出完整技能名。验证报告中的 `codexInvocation` 反映本仓库策略文件和可解析的路径禁用项，`codexSkillDescriptions` 反映配置文件。勿擅自启用已禁用的技能。在新会话用一条联网请求和一条“仅润色以下文字，不联网”分别检查加载与跳过，另测手动技能未点名时不激活。记录实际观察，无法运行则标明未实测。

## 已收录 Skill

| Skill | 作用 | 默认安装 | 本地隐私配置文件（仓库外，更新永不覆盖） |
| :--- | :--- | :---: | :--- |
| [`amazon-listing-upload`](./skills/amazon-listing-upload/README.md) | 美国站、德国站上架表草稿生成与校验，须安装 `openpyxl` | ✅ | 可选本地配置，见技能说明 |
| [`bookmarks-to-notion`](./skills/bookmarks-to-notion/README.md) | 选品链接整理、同款归并、Notion 同步与可选定价 | ✅ | `~/.config/agent-secrets/bookmarks-to-notion/config.json`（可选） |
| [`amazon-seller-intel`](./skills/amazon-seller-intel/README.md) | 卖家背调、品牌及关联店铺调查 | ✅ | 无必填配置 |
| [`fba-clearance-eval`](./skills/fba-clearance-eval/README.md) | 库存清理与移除费用比较 | ✅ | 无必填配置 |
| [`ip-infringement-check`](./skills/ip-infringement-check/README.md) | 专利、商标与版权风险初筛 | ✅ | 无必填配置 |
| [`listing-generation`](./skills/listing-generation/README.md) | Amazon US/DE Listing 生成与 2026-07-27 规则确定性校验 | ✅ | 无 |
| [`amazon-st-search-terms`](./skills/amazon-st-search-terms/README.md) | Amazon 后台 Search Terms 生成与 250-byte 严格裁剪 | ✅ | 无 |
| [`amazon-ads-optimizer`](./skills/amazon-ads-optimizer/README.md) | Amazon US/DE 广告搜索词报表分析与重建规划 | ✅ | `~/.config/agent-secrets/amazon-ads-optimizer/products.json` |
| [`web-access`](./skills/web-access/README.md) | 联网研究、事实核实、静态抓取与外部浏览器 CDP 自动化 | ✅ | `~/.web-access/config.env` |
| [`sync-skills`](./skills/sync-skills/README.md) | 仅仓库作者 / Fork 维护者手动启用：规则体检、脱敏扫描与 GitHub 同步 | ❌（仅 `--maintainer` 或 `--only sync-skills`） | `~/.config/agent-secrets/sync-skills.env`（可选） |
| [`skill-auditor`](./skills/skill-auditor/README.md) | 仅仓库作者 / Fork 维护者手动启用：省额度切片式 Skill 巡检（AST 脚本切片、规则冲突对、哈希账本） | ❌（仅 `--maintainer` 或 `--only skill-auditor`） | 无（纯技术 `ledger.json` 随仓库同步） |

---

## 手动命令行用法

### 普通使用者（默认：只装业务 Skill，不装同步规则）

```bash
# macOS / Linux（按需加 --only listing-generation,web-access）
git clone https://github.com/goEdward/agent-skills.git ~/agent-skills
python3 ~/agent-skills/setup.py --init-secrets
python3 ~/agent-skills/setup.py --verify
```

```powershell
# Windows (PowerShell)
git clone https://github.com/goEdward/agent-skills.git "$HOME\agent-skills"
python "$HOME\agent-skills\setup.py" --init-secrets
python "$HOME\agent-skills\setup.py" --verify
```

后续更新请按[统一更新协议](#update-protocol)先记录各端清单，再拉取、刷新和验证。不要直接以默认参数重装部分安装或维护者环境。

### 仓库作者 / Fork 维护者（需要双向同步到 GitHub 时手动启用）

仅当你是仓库拥有者（拥有 push 权限）时，才显式传入 `--maintainer`（或在 `--only` 中手动包含 `sync-skills`）以挂载 `sync-skills` 与维护者同步规则 `rules/skills-management.md`：

```bash
git clone https://github.com/goEdward/agent-skills.git <your-local-dir>
python3 <your-local-dir>/setup.py --maintainer
```

- **改完 Skill 推送到 GitHub**：调用 `sync-skills`（或说“同步 skills”），自动体检全局规则、跑变更脚本单元测试门禁、扫描隐私防泄露并经确认后推送。
- **换设备拉取更新**：运行 `<repo>/skills/sync-skills/platforms/mac/pull-skills.command`（macOS）或 `win/pull-skills.ps1`（Windows）。

---

## GitHub 仓库规范目录结构

```text
<repo>/                        # GitHub 仓库根目录（任意本地克隆路径均可）
├── README.md                  # 仓库总说明 & 给 AI 的安装更新协议
├── AGENTS.md                  # 仓库内开发与脱敏契约
├── setup.py                   # 跨平台一键挂载与体检器（默认干净模式；--maintainer / --only / --init-secrets / --verify / --json）
├── .gitignore                 # 防误提交兜底规则
├── .gitattributes             # 强制 LF 换行符，避免 Win/Mac 冲突
├── rules/                     # 维护者同步规则模板（默认不安装，仅 --maintainer 或手动装 sync-skills 时安装）
│   └── skills-management.md
└── skills/                    # 每个 Skill 一个独立大目录
    └── <skill-name>/
        ├── SKILL.md           # 通用 Skill 定义（含 metadata.repository 源仓库地址）
        ├── README.md          # 该 Skill 独立说明与隐私隔离说明
        ├── skill.manifest.json# 元数据、源仓库地址与隐私模板声明
        ├── scripts/           # 通用跨平台脚本
        ├── references/        # 通用参考文档
        ├── templates/         # 配置模板（绝不含真实隐私）
        ├── agents/            # 按 Agent 差异化覆盖层（antigravity / codex / claude）
        └── platforms/         # 按操作系统差异化辅助脚本（mac / win）
```

### Codex 本地目录识别

安装和自检在 Codex 配置目录下的 `skills` 与用户目录下的 `.agents/skills` 中选择一个位置。依次优先已有本仓库挂载、已有用户技能、已有目录。条件相同时，显式设置了 `CODEX_HOME` 就优先其下的 `skills`，否则优先 `.agents/skills`。规则文件跟随 `CODEX_HOME`（默认 `~/.codex`）。可用 `python3 setup.py --maintainer --agent codex --dry-run` 预览目标。
