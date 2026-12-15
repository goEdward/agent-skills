# fba-clearance-eval

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/fba-clearance-eval`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `fba-clearance-eval`，严禁覆盖本地隐私配置”即可。

Amazon FBA 滞销/超龄库存「继续站内清库 vs. 批量清货/移除/弃置」确定性评估 Skill，一份源码同时适配 **Antigravity / Codex / Claude Code** 及 **macOS / Windows**。

## 核心原则

- **零 AI 心算**：AI 只负责理解自然语言或表格并提取原始字段，所有汇率换算、体积换算（`cm/in/m³/ft³`）、淡旺季与库龄档位匹配、366 天+按件最低收费、整批汇总均由 `scripts/fba_clearance_eval.py` 确定性计算。
- **支持自然语言直接提问**：直接告诉 AI 站点、RMB 总成本、体积或长宽高、库龄、库存量/日销即可，无需自己敲命令行。

## 依赖与测试

- `scripts/fba_clearance_eval.py` 仅使用 Python 3 标准库，支持 macOS/Linux（`python3`）与 Windows（`py -3` / `python`）。
- 隐私状态：**无本地私有配置或业务数据依赖**。
- 运行单元测试：
  ```bash
  python3 -m unittest discover -s tests
  ```
