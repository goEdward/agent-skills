# OpenAI Codex

核实于 2026-12-25。依据 [Agent Skills](https://developers.openai.com/codex/skills/)、[AGENTS.md](https://developers.openai.com/codex/guides/agents-md/) 和 [Codex 配置参考](https://developers.openai.com/codex/config-reference/)。以下版本边界适用于 Codex CLI，桌面端须结合实际会话验证。

## 发现与选择

- 入口为含 `name` 和 `description` 的 SKILL.md。用户级目录为 `~/.agents/skills/`，项目级从工作目录向上查找到仓库根的 `.agents/skills/`。同名条目可能同时出现，检查实际路径。
- 选中后才读取完整指令。可以用 `$技能名` 点名。可选的 `agents/openai.yaml` 中，`policy.allow_implicit_invocation` 默认开启。设为 false 时仍可显式选择。允许自动选择不保证命中。
- CLI 0.175.0 默认展示描述。自 0.176.0 起初始列表默认只含名称和位置，因此名称本身要表达任务。描述仍为必填项。
- 如需恢复描述，在现有 `~/.codex/config.toml` 的 `[features]` 下将 `omit_skill_descriptions` 设为 false，重启 Codex。不要重复创建配置节。默认列表预算为上下文窗口的 2%，未知窗口时为 8000 字符。超限会先裁剪描述，再省略部分技能。可用 `skills.max_context_tokens` 调整，上限 10000 tokens。

## 排查顺序

检查当前会话可见列表、同名路径和禁用项，再查隐式调用策略、列表预算与名称歧义。分别测试点名与不点名请求。全局 AGENTS.md 可提示先读编写指南，仍需核对项目规则和实际加载结果。

变更记录：2026-12-15 首次记录 CLI 描述展示的版本差异。回归时同时检查名称和描述两种可见条件。

## 原生 Web 搜索配置

- 2026-12-25 核对 Codex CLI 0.180.0 配置参考与官方 JSON Schema。顶层 `web_search` 接受 `disabled`、`cached`、`indexed`、`live`；实时搜索要求 `live`。
- 自定义 provider 的 `supports_standalone_web_search` 默认是 `false`，`supports_websockets` 默认也是 `false`，两项能力彼此独立。若兼容 provider 支持 Codex standalone search，需在 `[model_providers.<id>]` 显式声明前者。该声明只影响能力暴露，不证明代理、凭证或上游端点能成功执行。
- 安装 web-access 时只读检查配置并报告建议，不擅自关闭 Responses Lite 或改写 `config.toml`。最终验收需观察一次真实工具调用及服务端结果。
