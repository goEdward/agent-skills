# AI 生图 · 电商商品图

面向 Codex、Antigravity 和 Claude Code 的共享 Agent Skill。优先 Amazon US。适合从手机实拍做白底图、场景图、宽高尺寸图、Listing 策划及验收。生图、换背景、调色和修图仅使用已授权的同一中转站。默认由 Agent 在生成前核实商品、提炼竞品构图、选择参考图并检查提示词。出图后直接给用户选片，是否返工由用户决定。

可直接说「这张商品主图我自己生成，给我提示词和参考图顺序」。质量返工暂停时直接给出问题、修法、可点击的参考图与目录、可复制的中文提示词。其他可行操作放在末行，无需先回复编号。只提供指导时不会发起生图请求。普通头像绘制、通用 AI 生图教程不属于本技能。

“商品图换 GPT”使用原站图片编辑 API。只用 `--provider gpt_image`，不提供对话内置生图备选。已获单独授权的附件可作为第一张编辑底图，实拍用于核实商品，详见[指定底图单次编辑](references/providers.md#指定底图单次编辑)。

## 默认沟通流程

- **新商品套图**。一次确认商品特征、镜头顺序、首样重点和缺少的授权。你认可首样后，按已约定的整套范围制作余图。只试一张就停在首样。
- **定稿复用或明确改单张**。目标和授权已明确时直接制作，返回图片供你选片。只指出问题或询问原因不会触发付费修改。
- **连续修改**。沿用目标图与依赖，其他图的独立分镜改动不会作废新的单图预览。不同版本按有依据的用途累计返工次数。旧图缺少用途记录时保留原编号限制。
- **后台检查**。保留商品分析、分镜、素材和提示词核对。需要时可说“给我看这一张的提示词和参考顺序”。默认出图后由你判断视觉效果。说“只检查第二张的印花”即可单独核对，不改变后续流程。

## 用已确认的成图继续制作

可以直接说“这几张商品图与实物一致，帮我做四屏高级 A+”，或“用我选好的 A+ 做白底主图和一张细节图”。也可指定外部自有成图，只改背景或另做场景。无需重新提供实拍或再次确认商品外观。

Agent 按用途选 1–3 张已认可的图。默认沿用商品外观和摄影风格，按新用途设计构图。若只想保留商品，可以指定新风格。要求复查时只比对新图与所选版本，未展示的结构、参数和功能仍需依据。图片编辑可能重绘局部。

[成图复用](references/finished.md)支持在原项目追加图位，保留已选版本和原预算。登记图片只在本地进行，实际制作仍按授权调用原站图片接口。

## 原图一致与单点修改

“按实拍保留原印，展示转印前后”会为每个位置记录来源和方向，编入原站提示词，供按需局部核对。仅对已确认反向转印的商品做方向转换。查看[分镜字段和示例](references/production.md#图案与局部修改)。用户说“只改反光”时用 `revise --only` 保留认可底图和保留项，避免重提历史改动。原站编辑可能重绘，不提供本地合成引擎。

## 项目预算

首次制作推荐**按需生成**，也可指定固定总次数。明确同意本项目不限总次数、按实计费后，后续直接说“只改第二张的反光”即可，不用逐次追加预算。只说“第二张反光有点强”时先分析，不自动付费重做。明确要求一套图可覆盖约定的分批制作。选片本身不授权新增图。

旧项目说“将本项目原来的次数上限改为按需计费，不限总次数，只做我要求的图”，可一次迁移原上限，保留历史账单。固定预算仍有效时，额度不足仅报告缺口。说“停止本项目按需生成”会停止所有版本的后续提交。详见[按需生成](references/providers.md#按需生成)。

## 站点与单位

未指定站点时按美国站制作，新增标注默认使用 in、ft、oz、lb、fl oz 等美制单位。德国站使用 mm、cm、m、g、kg、mL、L 等公制单位和小数逗号。逐项优先采用用户给出的站点数值，只有缺项才从另一套单位换算。单件、整套分别判断。适用于 Listing、单张修改和 A+。保留原始测量记录与实物印刷内容。详见[换算与复核](references/marketplaces.md)。

## 质量、速度与交付

每张先做一稿。内部预览保留 storyboard，记录输入图顺序、用途、分镜和完整提示词。一次确认授权站点、模型、素材复用范围、预算及故障回退条件，覆盖范围内不逐张再问。先确认首样再分批。固定预算可按首轮张数设置，额外返工单列。单图首版后最多改两次，同因无改善就暂停。默认连接超时 10 秒、响应超时 120 秒，连接失败重连一次。用户预先授权时，Gemini Nano Banana 3 可按规则回退到 Gemini Nano Banana 2.1，GPT Image 2.6 Sunburst 可回退到 GPT Image 2.5 Sunburst。确认 POST 零发送后可按授权切换。POST 已发出后的超时或不确定错误保留为 unknown，不重放原请求。详见[授权和计数](references/providers.md)。

新任务给 settings.json 写入 `"filename_keywords": "travel coffee mug"`，成品按实际格式命名，如 `travel-coffee-mug-01.png`、`travel-coffee-mug-02.jpg`，顺序与分镜一致。未设置时从产品信息、SKU 提取可用英文词，缺失时用 product。内部候选仍用请求标识追溯。默认简报，完整提示和审核证据保存在项目中。

## 出图和选片

- **快速**（默认 `review_mode: quick`）。直接展示 results 中每张的 ready.file。所有图只做文件检查，包括印花、复用定稿和 A+ 双端图。没有自动评分或付费返工。旧项目未设置时同样生效。
- **标准**（`standard`）。先交图，再按 checks_requested 定向检查商品事实、尺寸、单位和文字。场景图默认不作视觉分析。
- **严格**（`strict`）。先交待选图，再对照实拍、审阅总览和评分，仍由用户决定返工。适合明确要求整套验收的任务。

模式写入私有项目的 settings.json，独立于模型、预算和拍摄角度。技术通过不构成上架或视觉批准。使用 `python scripts/product.py -p P handoff TOKEN` 在本地恢复指定候选。快速或标准模式收到明确选片与打包要求后，执行 `python scripts/product.py -p P handoff TOKEN1 TOKEN2 --pack "用户确认的图位和版本"`。ZIP 只包含选中的文件。新版候选凭本地生成记录校验，即使关闭上传或缺少模型配置也能选片、打包。旧记录的限制见[接口说明](references/providers.md#选片与交付)。不会因此放行新请求或登记首样复用权。

macOS 和 Windows 均用现有 Pillow 在本地处理交付副本，无需额外工具。适配目标尺寸后，单张不超过 5 MB（十进制）原样保留。超限先尝试无损优化，再按需以 JPEG 4:4:4 从质量 100 逐级降低至不超过 4.9 MB。压缩不改变尺寸，不覆盖源图，不上传文件。透明图和有蒙版的图仅作无损优化，无法满足时提示。审阅预览和接口请求体各有独立上限。

## 混合图片与供应商资料

可直接说“这些是同款和供应商做的图，没有自拍，先做一张让我看产品还原得怎么样”。无需自行分类。由 Agent 实际看图并核对款号、规格与可采信部位，脚本负责去重、记录和比对。比如精修图只参考形状，颜色存疑时回看对应实拍。只提供同款资料也能策划，未核实的参数保留未知。商业改编、外发和首样复用分别核实。

`python scripts/product.py -p P source-report` 汇总最近扫描的记录，默认不读取图片内容。具体字段见[来源与可信部位](references/evidence.md#按图记录可信部位)。

数量和尺寸等商品更正会更新[引用这些字段的分镜和标注](references/evidence.md#制作中更正商品事实)。旧标注存在可识别的冲突时会暂停预览。首样换版会列出引用旧首样的副图。你可以保留满意的图，无需重做全套。细节和尺寸图可以指定优先保留分辨率的同款参考图，详见[请求预算](references/providers.md)。

## 本地读图

建档前可执行 `python scripts/product.py -p P peek 图片目录 --kind self_photos`，按返回的 next_offset 分页。用 `image-note` 记录可见事实，建档时按来源类别与文件哈希继承，详见[证据登记](references/evidence.md)。

已建档实拍默认用 `preview self_photos/front.jpg` 看全貌。竞品上限 300 KB，普通上限 500 KB，高清 `--detail` 上限 800 KB。需要跨区域比较织物或反光时用 `--texture`，上限 2560 px 和 1.5 MB。小字、针脚与开孔不清楚时直接用 `--native --crop 左 上 右 下` 核对原图局部，单张无损 PNG 上限 3 MB。具体选档和预算见[本地预览](references/recovery.md#控制审阅量)。预览不会改变生图用的参考文件。

## 断点续做

遇中断、账单未决或无法确定工作版本时先执行 `python scripts/product.py -p P resume --brief`。预览、恢复和 `image-notes` 均不调用生图接口。第一次读图可用 `image-note` 按哈希保存事实与未知项，后续从文字观察记录继续。完整记录保存在项目内。遇到会话或图片接口报错时见[恢复与轻量审阅](references/recovery.md)。

## 连续改图

“把这张的反光减弱，再把颜色调深一点”会保留指定底图及先前有效修正。用 [revise](references/production.md#同图连续修改) 记录变更，预览后按原授权流程单张生成。用 feature 保存商品事实更正。它只列出相关图位和待复核数量，不自动展示旧图或发起重做。按用户决定或严格验收结果使用 decide。[同站回退](references/providers.md#快速切换和账本)沿用指定底图。中转站确认支持后可用 Gemini 3 硬蒙版并校验保护区，按需比对未指定区域。退步时优先恢复已有通过版。

## 首次确认

先看原图，同步速览图库。只汇报关键证据、疑点、精简分镜和建议先验的画面。目标 1–2 分钟，慢页单列。首次确认合并必要授权。完整提示词、外发与费用仍在提交前复核。原样复测仅用原始输入，旧结论不作为新会话提示。

## 主副图与高级 A+

给出一个或多个 Amazon 竞品链接，宿主使用公开内置浏览器先速览当前变体的图库，按需补看 A+ 和品牌故事。手选参考优先。程序负责规范化链接和导入宿主已核对的图片，浏览器不可用时接受本地素材。默认融合展示方式重排分镜，只有明确要求才按竞品顺序制作。见[采集与分析](references/browser.md)。

新项目默认先做 Listing。Google Nano Banana 3 和 GPT Image 2.6 Sunburst 的普通方图请求 **2048×2048**，交付 **2000×2000**。保留实际返回的原图，接口降档或交付放大时明确提醒。主图、细节优先实拍。先做首样，让用户确认 AI 还原的产品是否准确。获得同站复用许可后，余图默认使用选中的首样和本图对应的 1–2 张商品素材。保持产品外观一致，场景、布光和构图可独立变化。总输入仍不超过三张。商品事实以原始实拍和已核资料为准。候选是一图一请求，关键场景可用三种方向，新项目首样确认后，独立余图默认最多 8 张并发，受项目预算约束。对话审图每批最多两张，按分析用途自适应处理并计数。制作必须配置接口，仓库不含实际配置。仅严格模式要求 choose 选片和 board 联审。

主副图与 A+ 可一次策划、分阶段生成。结合自有链接、标题、亮点、五点、规格和实拍选取不同卖点。只做主副图时保留后续建议，不提前发送 A+ 请求。以后追加可沿用已核事实和视觉方向。

高级 A+ 默认四屏，按买家问题减至三屏或增至五屏。每屏分别计算请求与桌面、手机交付文件。`aplus --estimate` 可离线核算请求数、文件数和额度缺口，不创建图片槽或请求。步骤、多栏等高风险布局按设备独立设计。支持基础版与逐屏分镜，见[模块流程](references/aplus.md)。

主图白底，副图按买家需要组合场景、尺寸与细节，先确认实物和分镜，再验一张。

新环境可用 `python scripts/provider_setup.py` 交互配置地址和密钥，支持单独 GPT 密钥。保留已有私有设置。

## 直接使用

在包含素材的工作区打开新会话。可直接说“只做一张白底主图，保留印花和真实角度”或显式调用。下面几句可单独使用。

- `$ecommerce-product-image 为当前目录的商品做一套亚马逊美国站图。实拍优先，用竞品提炼购买问题，场景独立设计。先给我确认实物和分镜。`
- `$ecommerce-product-image 分析这五张竞品图，一一对应设计五张原创图，不改变我的商品角度。`
- `$ecommerce-product-image 只检查这些成图和实拍是否一致，指出版权与平台风险，不调用生图。`
- `$ecommerce-product-image 重做这个项目第三张，尺寸标线移到外侧，保持其余版本。`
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

使用 uv 创建的环境若无 pip，可用 `uv pip install --python <环境解释器> --only-binary=:all: -r requirements.txt`。示例要求新目录，自动绘制合成夹具并出三张候选，未授权发布。下文 python 均指已装依赖的环境解释器，P 代表外部项目绝对路径，示例仅供离线开发回归。

## 最小操作流程

1. `python scripts/product.py -p P init` 建项目，先复制图片到 input，见 [输入例](examples/input/product_info.json)。实拍放 self_photos，供应商放 supplier_photos，竞品放 competitor_refs，获准使用的编辑蒙版放在项目的 assets/masks。现有素材由 Agent 归类，只有授权或商品身份不清时需要补充。原始供应商和竞品图片默认不能商用。SKU、变体与可核实规格放 product_info.json。
2. `python scripts/product.py -p P scan` 后由 Agent 按[证据说明](references/evidence.md)核实信息、填档案、权限及[设计简报](references/direction.md)。没有实拍时可用获准的确切同款资料制作，普通竞品图仅作本地研究。只做文件检查用 `python scripts/product.py inspect 图片路径1 图片路径2`，也可只给一个文件。
3. 同一前缀 `python scripts/product.py -p P` 接 `plan main` 只做主图，接 `plan` 读取原创分镜，`plan --sequence` 采用指定顺序，另用 `aplus` 追加高级模块。按[制作参数](references/production.md)完善每个槽位。
4. 先确认实物、分镜和授权，按[接口说明](references/providers.md)预览 series，验首张再并发。先展示 ready.file，严格模式再按[验收表](references/quality.md)运行 decide、choose、board 和 deliver。status 检查耗时及费用记录。旧版渲染和模拟代码只留离线回归，制作入口禁用。

可直接说“把这些生成图逐张对照原始实拍，重点检查提孔、印花、颜色和件数，只做质检”。宿主按 SKU、颜色、视角配对。仅核对已有图片时无需建立项目，也不调用生图服务。

```sh
python scripts/product.py compare front.jpg candidate.png --same-view --mask source-mask.png --candidate-mask final-mask.png
```

同视角才传 --same-view。带透明背景时可自动使用 alpha。没有候选蒙版时，要求构图、位置和尺寸完全相同。无损同位置小字检查可加 --exact。对照结果输出为 JSON，坐标用于回看可疑区域。无可靠对应关系时转视觉复核。详见[对照范围与验收](references/quality.md)。

## 目录与边界

| 文件 | 用途 |
|---|---|
| [SKILL.md](SKILL.md)、skill.manifest.json | 触发、流程与挂载 |
| scripts/product.py、project.py、studio.py、fidelity.py、workflow.py、providers/ | 命令、证据、图像处理、审核与模拟 |
| references/、templates/、config/ | 分阶段读取的规则、分镜、评审和参数模板 |
| examples/demo.py、tests/test_studio.py | 合成示例与离线回归 |

[研究依据](references/research.md) · [实测与待办](tests/REPORT.md) · [版本记录](CHANGELOG.md)。本版不能承诺自动完成复杂摄影、商业效果、无侵权或平台通过。
