# Agent Skills（跨平台 · 多 Agent 个人技能库）

一套同时适配 **macOS / Windows** 与 **Antigravity（反重力）/ Codex / Claude Code** 的 Skill 集合。

核心设计：**一个 Skill 一个独立大目录**，默认安装模式**仅安装业务 Skill，绝不自动安装同步工具或作者维护规则**；所有隐私配置物理隔离在仓库外部，**更新永不覆盖本地文件**。

---

## 🤖 直接让 AI 帮你一键安装 / 更新（默认干净模式）

你不需要懂 Git 或手动修改配置文件，直接把下面任意一句发给你的 **Antigravity / Codex / Claude Code**：

- **首次安装全部业务 Skill**（默认不装 `sync-skills` 和作者同步规则）：
  > 请按 `https://github.com/goEdward/agent-skills` 仓库 README 中的「给 AI 的安装协议」帮我安装所有业务 skill，不要覆盖我本地已有配置文件，并做安装后校验。
- **只安装其中某几个 Skill**：
  > 请按 `https://github.com/goEdward/agent-skills` 仓库 README 中的「给 AI 的安装协议」只帮我安装 `listing-generation` 和 `amazon-st-search-terms`（`--only`），并做安装后校验。
- **后续一键更新**：
  > 请帮我更新本地已安装的 `agent-skills` 到 GitHub 最新版并刷新挂载，严禁覆盖我的本地隐私配置文件。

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
   - `python3 "<dir>/setup.py" --verify --json`（如指定了 `--only`，带相同 `--only` 参数）。
   - 必须检查 `errors`、`onboardingActions` 与每个 Skill 的 `mounts` / `secrets.status`（区分 `configured` 与未填写的 `template_default` / `template_placeholder`）。
   - **Antigravity 旧插件去重**：若校验输出出现 `legacy_plugin`（说明 `~/.gemini/config/plugins/<name>` 存在同名旧插件，会导致 `/` 菜单重复或遮挡新版），**不要手动修改 `~/.gemini/config/config.json` 或直接删除插件目录**，而是输出直达链接 `[<name>](customization://<name>)`，引导用户在 Customizations 页面一键关闭或卸载旧插件。
   - **冲突目录告警**：若出现 `conflict_non_managed`（`SKIP`），必须明确提醒用户当前生效的仍是旧目录，确认无未迁移隐私后再决定是否替换。
4. **新设备一次性环境引导与界面可见性确认（仅首次装机有 `onboardingActions` 时执行；后续更新若已 `configured` 直接跳过）**：
   - **运行时依赖**（如 `openpyxl`、Node.js 22+）：向用户列出缺项并询问是否现在直接安装。
   - **`web-access` 仍是 `template_default`**：先说明「公开网页与搜索已直接可用，无需安装任何浏览器扩展」；询问用户是否需要用本机浏览器查需登录的网站（如知无不言；小红书禁止浏览器访问）。若需要，帮助探测本机已装的 Chrome/Edge Profile 目录供用户选择、写入 `~/.web-access/config.env`，并引导在浏览器打开 `chrome://inspect/#remote-debugging` 开启远程调试。
   - **`amazon-ads-optimizer` 仍是 `template_placeholder`**：告知 `~/.config/agent-secrets/amazon-ads-optimizer/products.json` 路径，提示可直接从旧设备拷贝真实文件过来或稍后录入（不阻塞其他 Skill 使用）。
   - **界面可见性复核**：提醒用户在 Antigravity `/` 菜单或 Customizations 列表中确认新装的 Skill 已正常出现（若刚装完页面未刷新，重开一次列表即可）。
5. **🔒 本地隐私文件永不覆盖红线（CRITICAL）**：
   - `~/.config/agent-secrets/**` 与 `~/.web-access/**` 属于用户本机私有数据，位于 Git 仓库之外。
   - **更新或重装时，绝对禁止删除、清空或用仓库内 `templates/` 覆盖任何已存在的本地隐私/配置文件**。
   - `--init-secrets` 仅在目标文件不存在时从模板创建；若模板新增了字段，仅对比提示用户手动补充。

---

## 已收录 Skill

| Skill | 作用 | 默认安装 | 本地隐私配置文件（仓库外，更新永不覆盖） |
| :--- | :--- | :---: | :--- |
| [`listing-generation`](./skills/listing-generation/README.md) | Amazon US/DE Listing 生成与 2026-07-27 规则确定性校验 | ✅ | 无 |
| [`amazon-st-search-terms`](./skills/amazon-st-search-terms/README.md) | Amazon 后台 Search Terms 生成与 250-byte 严格裁剪 | ✅ | 无 |
| [`amazon-ads-optimizer`](./skills/amazon-ads-optimizer/README.md) | Amazon US/DE 广告搜索词报表分析与重建规划 | ✅ | `~/.config/agent-secrets/amazon-ads-optimizer/products.json` |
| [`web-access`](./skills/web-access/README.md) | 联网研究、事实核实、静态抓取与外部浏览器 CDP 自动化 | ✅ | `~/.web-access/config.env` |
| [`blender`](./skills/blender/README.md) | Blender 后台建模与渲染 | ❌（含维护者模式，按需使用 `--only blender --no-rules`） | `~/.config/agent-secrets/blender.env`（可选） |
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

后续更新（不会触碰任何本地隐私文件）：
```bash
git -C ~/agent-skills pull --ff-only && python3 ~/agent-skills/setup.py
```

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
