# Google Antigravity 与 Gemini CLI

核实于 2026-12-15。按各产品官方文档当日说明记录，未推定适用于所有历史版本。下列路径用 ~ 表示用户主目录。

## Antigravity

依据 [Google Antigravity Agent Skills](https://antigravity.google/docs/skills/)。

- 描述明确写出用途及适用请求。相邻技能容易混淆时，在末尾用一句话排除最常见误用，例如“仅查询论坛经验时跳过”。拆分无关任务，长资料按需读取。
- 工作区使用 `.agents/skills/`。全局同名时 `~/.gemini/config/skills/` 优先于 `~/.agents/skills/`。默认扫描一级目录，深层路径可用工作区 `.agents/skills.json` 或全局 `~/.gemini/config/skills.json` 注册。
- Antigravity CLI 还读取 `~/.gemini/antigravity-cli/skills/` 和 `~/.gemini/skills/`，App 不读取这两处。排查时核对实际客户端及界面显示的技能路径。

## Gemini CLI

依据 [Gemini CLI Agent Skills](https://geminicli.com/docs/cli/skills/)（页面更新于 2026-04-30）。

- 会话开始时读取已启用技能的名称与描述，匹配后发起激活。交互界面会显示权限确认，获准后加载完整指令和所需资源。测试时分别记录是否发现、是否请求激活和是否获准。
- 用户级可用 `~/.gemini/skills/` 或 `~/.agents/skills/`，工作区可用 `.gemini/skills/` 或 `.agents/skills/`。同级同名时 `.agents/skills/` 优先于 `.gemini/skills/`。不要套用 Antigravity 的全局优先级。
- 用 `/skills list all` 检查发现结果，修改后用 `/skills reload` 刷新。核对禁用状态以及共享目录是否暴露其他客户端的专属版本。

变更记录：2026-12-15 首次分列两款产品。遇到同名覆盖问题，按产品分别复核目录和激活结果。
