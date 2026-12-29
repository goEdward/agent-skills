# E-Commerce Product Image · 电商商品图片制作

面向 Codex、Antigravity 和 Claude Code 的共享 Agent Skill。优先 Amazon US。适合从手机实拍做白底图、独立背景合成、宽高尺寸图、Listing 策划及验收。默认本地处理，按需使用可选的付费生图接口。支持首张风格验证、参考图按任务选择、分批并发、整套评分与总览。识图、竞品归纳、商业策划和最终视觉判断由具备看图能力的宿主 Agent 执行。

## 主副图与高级 A+

给出一个或多个 Amazon 竞品链接，宿主使用公开内置浏览器查看当前变体的图库、A+ 和品牌故事。手选参考优先。程序负责规范化链接和导入宿主已核对的图片，浏览器不可用时接受本地素材。默认融合展示方式重排分镜，只有明确要求才按竞品顺序制作。见[采集与分析](references/browser.md)。

新项目默认只做 **1:1、2000×2000** 的 Listing。主图、细节优先实拍。每次带图请求使用同款已授权的 1–3 张互补照片，按需要指定用途。候选是一图一请求，关键场景可用三种方向，默认最多并发十次，受项目预算约束。生图配置模板已预置 Nano Banana 3 和 GPT Image 2.6 Sunburst。只需交互填写接口地址和一把共用 API Key。两模型默认共用一个密钥，有独立 GPT 密钥时可另行拆分。服务商回复地址与 Key 后，可让 Agent 写入本机私密配置，密钥不进仓库或项目。

用户确认继续制作后，默认追加高级 A+，支持基础版。预览和文案由 proof 生成，按模块分别构图和检查，见[模块流程](references/aplus.md)。

主图支持白底商品、商品加小场景、效果加白底商品三种版式。混合版用独立实拍拼合。Amazon 另做白底版供验收。副图按参考选择场景、效果、功能、细节和尺寸等。缺少场景素材时保留计划，获授权后可使用 API 制作候选。

## 直接使用

在包含素材的工作区打开新会话。可直接说“只做一张白底主图，保留印花和真实角度”或显式调用。下面几句可单独使用。

- `$ecommerce-product-image 为当前目录的商品做一套亚马逊美国站图。实拍优先，用竞品提炼购买问题，场景独立设计。只用本地已有素材，缺的场景留方案。`
- `$ecommerce-product-image 分析这五张竞品图，一一对应设计五张原创图，不改变我的商品角度。`
- `$ecommerce-product-image 只检查这些成图和实拍是否一致，指出版权与平台风险，不调用生图。`
- `$ecommerce-product-image 重做这个项目第三张，尺寸标线移到外侧，保持其余版本。`
- `$ecommerce-product-image 仅模拟两路精修对比，任务虚拟预算 0.05，单槽上限 0.05。不要发送任何照片。`

若未显示，核实实际挂载的 SKILL.md 和同名项，重开客户端后再试。[Codex 发现规则](https://developers.openai.com/codex/skills/)。Antigravity 可用技能菜单或显式指定入口，Claude Code 可用 `/ecommerce-product-image`。未做跨客户端真实触发保证。

## 安装与依赖

若已由本仓库挂载，不重复复制。新环境按[仓库安装协议](https://github.com/goEdward/agent-skills#install-policy)先预览再安装。首次只装此项时在仓库根运行下列命令。已有其他挂载时按原安装集合追加，维护者保留原模式。单独分发时亦可将完整目录置于受支持的项目技能路径（Codex 和 Antigravity 的 .agents/skills，Claude Code 的 .claude/skills），保留相对结构，避免同名副本。

```sh
python3 setup.py --only ecommerce-product-image --dry-run --json
python3 setup.py --only ecommerce-product-image
python3 setup.py --only ecommerce-product-image --verify --json
```

推荐 Python 3.12。进入技能目录，虚拟环境和商品工作区均放在仓库外。依赖仅 Pillow、NumPy、OpenCV headless，首次安装需要网络。缺少这些依赖时仍可做视觉策划，不能声称已处理像素。在 macOS / Linux 可运行以下命令。

```sh
V="$HOME/.local/share/ecommerce-product-image/venv"
python3 -m venv "$V"
"$V/bin/python" -m pip install --only-binary=:all: -r requirements.txt
"$V/bin/python" -m unittest discover -s tests -v
"$V/bin/python" examples/demo.py "$HOME/product-projects/DEMO"
```

在 Windows PowerShell 可运行以下命令。

```powershell
$V = Join-Path $HOME ".local/share/ecommerce-product-image/venv"
py -3.12 -m venv $V
& "$V/Scripts/python.exe" -m pip install --only-binary=:all: -r requirements.txt
& "$V/Scripts/python.exe" -m unittest discover -s tests -v
& "$V/Scripts/python.exe" examples/demo.py "$HOME/product-projects/DEMO"
```

使用 uv 创建的环境若无 pip，可用 `uv pip install --python <环境解释器> --only-binary=:all: -r requirements.txt`。示例要求新目录，自动绘制合成夹具并出三张候选，未授权发布。下文 python 均指已装依赖的环境解释器，P 代表外部项目绝对路径，V_ID 代表 render 返回的版本名。

## 最小操作流程

1. `python scripts/product.py -p P init` 建项目，先复制图片到 input，见 [输入例](examples/input/product_info.json)。实拍放 self_photos，供应商放 supplier_photos，竞品放 competitor_refs，独立空景放 backgrounds，蒙版放 masks。现有素材由 Agent 归类，只有授权或商品身份不清时需要补充。原始供应商和竞品图片默认不能商用。SKU、变体与可核实规格放 product_info.json。
2. `python scripts/product.py -p P scan` 后由 Agent 按[证据说明](references/evidence.md)核实信息、填档案、权限及[设计简报](references/direction.md)。无实拍仍可研究竞品与缺口。只做文件检查用 `python scripts/product.py inspect 图片路径1 图片路径2`，也可只给一个文件。
3. 同一前缀 `python scripts/product.py -p P` 接 `plan main` 只做主图，接 `plan` 读取原创分镜，`plan --sequence` 采用指定顺序，另用 `aplus` 追加高级模块。按[制作参数](references/production.md)完善每个槽位后 `render MAIN`、`render PT01` 等。只改某张时直接改该槽位并重跑。跨 SKU 用 `python scripts/product.py batch MAIN 路径甲 路径乙`，只做已确认计划的候选。
4. 根据[三层质检](references/quality.md)填写 review.json，执行 `review V_ID`、`best MAIN`，查明失败原因后 `repair V_ID coverage` 等，应用提案并复验。只对已通过版本执行 `export V_ID` 或加 `--format jpg`。无视觉能力或关键事实缺失时仅给候选。
5. `prompt PT01` 保存分段提示。项目 settings.json 中配置 strategy 和 budget，`mock MAIN edit --strategy ab` 只模拟。真实生图使用 `generate PT01` 预览，提交和授权见[接口说明](references/providers.md)，环境示例在 templates/config.example.env，配置结构在 config/providers.example.json。地址与密钥在仓库外的本地私密配置中填写。可运行 python scripts/provider_setup.py，交互窗口会隐藏密钥输入并支持单独 GPT Key。
6. `status` 查看任务、成本和缓存记录。prompts 存提示词，logs 存模拟账本与用户反馈，reports 存检查和评审，rejected 存否决记录和提案，source_files 存逐版图层及 SVG，candidates 存候选，output 按槽位存通过版本。项目内含商品信息，应保留在私有存储，清理前导出需要的版本。

## 实拍与候选图对照

可直接说“把这些生成图逐张对照原始实拍，重点检查提孔、印花、颜色和件数，只做质检”。宿主按 SKU、颜色、视角配对。仅核对已有图片时无需建立项目，也不调用生图服务。

```sh
python scripts/product.py compare front.jpg candidate.png --same-view --mask source-mask.png --candidate-mask final-mask.png
```

同视角才传 --same-view。带透明背景时可自动使用 alpha。没有候选蒙版时，要求构图、位置和尺寸完全相同。无损同位置小字检查可加 --exact。对照结果输出为 JSON，坐标用于回看可疑区域。无可靠对应关系时转视觉复核。详见[对照范围与验收](references/quality.md)。

本地 render 会自动回查实际使用的原文件，报告位于 reports 下版本 JSON 的 identity。授权供应商原图不能代表用户实拍。旧项目先补齐逐图记录、重新策划，旧版无原图对照的候选需重新渲染和验收。旧文件保留。

## 目录与边界

| 文件 | 用途 |
|---|---|
| [SKILL.md](SKILL.md)、skill.manifest.json | 触发、流程与挂载 |
| scripts/product.py、project.py、studio.py、fidelity.py、workflow.py、providers/ | 命令、证据、图像处理、审核与模拟 |
| references/、templates/、config/ | 分阶段读取的规则、分镜、评审和参数模板 |
| examples/demo.py、tests/test_studio.py | 合成示例与离线回归 |

[研究依据](references/research.md) · [实测与待办](tests/REPORT.md) · [版本记录](CHANGELOG.md)。本版不能承诺自动完成复杂摄影、商业效果、无侵权或平台通过。
