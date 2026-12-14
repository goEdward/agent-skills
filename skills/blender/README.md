# Blender
来源 https://github.com/goEdward/agent-skills/tree/main/skills/blender

普通和维护者安装均默认跳过本技能。按需在仓库根目录运行 `python3 setup.py --only blender --no-rules`（Windows 使用 python），保留其他技能的规则。

安装 Blender 和 Python 3。进入本目录，在 macOS 用 python3，Windows 用 python 运行 scripts/run.py 后跟场景脚本路径。无需 MCP。
可在 ~/.config/agent-secrets/blender.env 设置 BLENDER_BIN 指向可执行文件。更新时保留现有配置，禁止用模板覆盖。素材、输出和本机路径留在仓库外。
