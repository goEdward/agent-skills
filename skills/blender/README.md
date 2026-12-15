# Blender
来源 https://github.com/goEdward/agent-skills/tree/main/skills/blender

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

普通和维护者安装均默认跳过本技能。按需在仓库根目录运行 `python3 setup.py --only blender --no-rules`（Windows 使用 python），保留其他技能的规则。

安装 Blender 和 Python 3。进入本目录，在 macOS 用 python3，Windows 用 python 运行 scripts/run.py 后跟场景脚本路径。无需 MCP。
可在 ~/.config/agent-secrets/blender.env 设置 BLENDER_BIN 指向可执行文件。更新时保留现有配置，禁止用模板覆盖。素材、输出和本机路径留在仓库外。
