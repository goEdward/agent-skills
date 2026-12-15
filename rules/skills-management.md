---
trigger: model_decision
description: Manage, audit, create, or update personal agent skills using the GitHub-synced multi-platform skill repository and keep secrets outside git.
---

# Personal Skill Management Rule

创建、审计或修改个人 Skill 时，通过 sync-skills 挂载目标的 Git 根目录或本机 SKILLS_REPO_DIR 定位仓库。先读仓库 AGENTS.md 和 skills/sync-skills/references/skill-authoring-guide.md，核对平台规范复查日期及正反触发例。只改仓库 skills/<name>/ 源文件，核对 macOS、Windows 与 Antigravity、Codex 的共享层和覆盖层。仓库内禁止写入个人路径、账号、密钥或业务隐私，只放模板，真实配置留在仓库外，保留用户自定义内容。

修改后做本地 Git 备份并记录变更。新增、改名或调整覆盖层及规则时按仓库说明刷新挂载并验证。推送前询问是否用 sync-skills 审计并同步，未经确认不得推送。
