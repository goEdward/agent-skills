# 模型、账本与扩展契约

## 默认配置模板

config/providers.example.json 已预填 Gemini Nano Banana 3、GPT Image 2.6 Sunburst、Gemini 与 Images 协议、Bearer 认证和 90 秒超时。HTTPS 服务地址留空，默认模型为 Gemini。模板中的两种模型共用 IMAGE_API_KEY。如服务商给各模型独立凭证，可改为 GEMINI_API_KEY 与 GPT_IMAGE_API_KEY 并分开填写。模板保持模型 enabled，空地址和 Key 会使接口校验失败并阻止请求。

收到用户确认的源站和凭证后，Agent 核验 HTTPS origin，确认模型、协议及 Key 环境变量后，直接写入用户本机私有目录。不要把 Key 放入项目、命令参数、Git、公开文件、结果日志或回答正文。素材上传权利另行确认。交互式安全配置也可运行 python scripts/provider_setup.py。该命令只在本机隐藏输入一次共用 Key，可选分开输入 GPT Key；完整 API 地址和密钥不进入命令历史、公开仓库或商品目录。用户把服务商地址和 Key 提供给当前 Agent 后，Agent 可直接写入本机私有配置，无须手改 JSON。

## 当前边界

仅 `generate` 和 `series` 带有效提交参数时联网。将[模板](../config/providers.example.json)和[环境示例](../templates/config.example.env)分别保存为用户主目录下 `.config/agent-secrets/ecommerce-product-image/` 中的 providers.json 和 config.env，限制本人读写。保留已有配置。顶层 default 选 gemini 或 gpt_image。各项 enabled 为 true，base_url 为确认的 HTTPS 源站，protocol 同提供方名，model 为服务商标识，auth 为 `{"type":"bearer"}`。config.env 按行填写 KEY=value，不加引号，不在项目、命令或对话中展示。仅支持上述固定协议，模板扩展字段暂不生效。

- `generate PT01` 只预览，按本机 default 选模型。明确指定时可加 `--provider gpt_image` 或 `--provider gemini`。Gemini 使用 generateContent，GPT 无图时使用 Images generations，带参考图时使用 Images edits 与 multipart 图片输入。单次请求一张，支持方图和[模块横图](aplus.md)，同步内嵌图片。保留模型原生图，候选按焦点等比裁切至分镜尺寸，默认 2000×2000。原生尺寸小于目标时注明放大，放大不会增加真实细节。
- B 仅传提示词，检查其内容无隐私、竞品原文或未授权信息。C/D 仅 Gemini，逐图确认用户允许上传至该站点后才设置 settings.json 的 allow_upload 和 rights.json 对应文件的 sha256、upload_to（与 base_url 完全一致），供应商授权要求同时适用。在 plan 前登记。按效果决定是否将竞品作为辅助参考。自家实拍负责商品身份，竞品图只负责明确的视觉目标。每张竞品参考需在 rights.json 登记 `upload_approved: true`、`approval_evidence` 和精确 `upload_to`。用户上传许可可授权本次操作，但不等于来源权利证明。发送竞品参考时记录选择理由，并在提示中要求原创变化，避免复刻独特文字、图形或整体编排。`generate` 与 `series` 预览的 references 清单是发送边界，提交前必须逐项复核。删除元数据后按主图、补图顺序发送。遮罩、局部编辑和额外背景暂不支持。
- 明确获得该站点的费用和内容授权后，同一命令追加 `--submit <预览返回的preview值>`。首次验证只使用获准的小额合成样图。按 SKU 的 max_images_per_task 限制请求数。无法保证金额上限，有金额限制时停止。记录在 logs/live.json，费用未知。已提交请求不重发，unknown 时先人工对账。若 Google 确认失败且用户决定改用 GPT，先对账 Google 请求，再用 GPT 对全套重新预览并生成，勿混合模型。确认未计费且未执行后才可由用户归档对应记录。
- candidates/live 仅保存候选，不自动导出。空景核验后可作为独立背景重新登记授权、扫描和本地合成。C/D 需对照实拍，单独审查，不能绕过本地导出门槛。

## 整套生成与并发

先在 analysis/visual_brief.json 填写 series_style。对照参考序列提取共同的配色、照明、道具和材质基准。分析每张主体占比、俯角、留白、背景明暗、裁切、卖点和前后衔接。不得在文案中把设计假设当成商品事实。为生成槽位设置 art_direction 启用精简提示词，按序拼接 objective、source_role、roles、fact_keys 对应的已核实字段、scene、art_direction、series_style 和 repair。提交前检查这些字段有没有相反的光线、道具、颜色或构图指令。把不随场景变化的配色、质感和摄影完成度写入 series_style，把镜头、布景和本张排除项写在单图字段内。isolated 为 true 时省略系列布景。实拍仅一张可用 C，多角度取 D，背景用 B。保留结构、文字和花纹一致性，图案尺度以全景实拍为准。收起的实物不能用于推断展开宽度。白底优先用实拍本地制作，生成白底仅作候选。

有 art_direction 时每张参考图按请求体预算编码，原尺寸能装下时保留，过大才压缩。可指定 reference_edge 限制参考长边，不上采样。原始图像与生成图分开保存。

- 在 image_plan.json 为每张图登记有序的 shots。同套场景共享经核实的 series_style 与字体、调色板、用光、布景原则，分镜各自保留景别、用途、构图和场景差异。每个 C/D 请求选择 1–3 张互补参考，优先整体与特写各一张。精简提示也保留已知尺寸、材质、颜色和印花方向等已核实属性。参考角色指令写清楚，微距图只解释表面细节，不能据此估算实物尺寸。按效果选择最少且有效的图片，输入前校验 EXIF 方向并移除元数据。预览 references 与用户允许的发送范围必须匹配。直接使用竞品参考时评估来源权利、服务条款、个人信息与相似性风险，并在成图后复核独特表达是否被过度沿用。

### 独立候选与选片

series 按分镜 priority 展开。hero 三次，important 两次，standard 一次。首个生活场景和全宽首屏默认 hero，其他核心副图由宿主设置 important。需要精确控制时用 variants 数组覆盖，写入 1–3 条英文镜头差异，保留共同商品约束。选择角度须与实拍相容。新商品先用 smart 检查第一张，确认后再跑同一组槽位，后续版本用 ~2、~3 标识。成熟款允许 fast。单独使用 generate 只处理指定的一张。按付费请求总数核对预算，若受限先减少次要候选，再重新预览。不得擅自提高已授权上限。

对照全部实拍及最终请求中列出的参考角色、尺寸、花纹和整体实拍原貌判断，检查色温、光影、遮挡和前后信息重复。逐项记录淘汰原因，缺少证据不认定一致。用 `choose 候选请求哈希 "选片依据"` 或 `choose 本地渲染版本 "选片依据"` 暂存到 candidates/selection。原始候选不改，记录决策哈希。B 空景先合成商品再选。选择不等于通过。联看 board，必要时换片后重审。

`series PT01 PT02 PT03` 是预览，不联网。预览列出每张的模型、参考顺序、精简提示词、字节数、预览哈希、待生成项和并发数。Gemini 带图使用 Gemini generateContent 的 parts 图片数据。GPT 带图使用 Images edits。整套从首个请求起固定同一模型。若用户决定从 Google 切换 GPT，先处理旧请求账本中的 unknown 状态，再以 GPT 重新预览并重做整套。不得将已有 Google 图与 GPT 图混成最终套图。禁止自动切换模型或在失败波次静默换服务商。

- `--mode smart` 首次仅运行首张。视觉检查后将对应哈希、已检查文件 SHA-256、批准状态和具体观察写入 analysis/series_reviews.json，再重新预览余图并提交。
- `--mode fast` 对全部指定的独立请求按 budget.max_parallel_requests 分波。仅适合已有整套基准的续做或明确选择的极速流程。每张仍有独立提示词、输入和账本记录。
- `--mode fine` 分小批生成并在每批后暂停审查。遇到额度、通道或错误只保留已提交记录，失败槽位不自动重发。

例如先预览 `series PT01 PT02 PT04`，确认模型、上传范围和收费授权后把 `--submit <preview>` 追加到相同命令。首张完成后再次预览同样的槽位，从 review_required 取 token 与 sha256，按 `{"<token>":{"sha256":"<sha256>","approved":true,"notes":"实际检查依据及修正项"}}` 记录。此批准只放行后续批次。修改后续分镜后重新预览并使用新哈希。保留首图参数和槽位顺序，避免缓存失效。额度不足时先停止，核对账本后仅重新提交未执行项。HTTP 状态码不足以证明扣费情况。

设置 budget.max_images_per_task 为正整数，budget.reserve_images 预留返工量，新项目 max_parallel_requests 默认 10，旧项目保留自定义上限。并发数是客户端安全上限，服务商实际可用通道可能更少。批次启动前核验预算、扣费和账本容量，所有未知请求按已占位处理。日志逐项记录状态、响应耗时、尺寸与可用的脱敏 usage。失败槽位不使成功图片失效。unknown 不自动重发，只有按请求 ID 查询服务商记录并确认零执行和零扣费后才可归档。

把每个经过挑选的候选按槽位放在 candidates/selection 下，文件名如 PT01.jpg。运行 `board` 制作跨平台套图总览和 SHA 绑定的独立复核表。该表需分别记录商品一致性、事实、风格、逐图证据和整套评分。手机缩略图、重复构图、色温、亮度、布景、留白、信息覆盖均要回看。图片级严重缺陷独立阻断，整套加权平均不能抵消。打开 reports/collection/overview.jpg 检查实际缩略图。在命令返回的 .review.json 逐项写真伪判断与依据，不能确定留 null。各项按百分制评分，一致性 30%、整体风格 20%、商业吸引力和参考构图各 15%、互补性和手机效果各 10%。再次运行 board，达到 85 且无缺图、未核查或否决项才标记整套复核完成。替换文件后重新评审。整套评审不替代逐版 review 或 export，也不保证平台合规或转化。

## 离线模拟

只有明确要模拟才运行 mock。Mock 返回带标记的纯色占位，隔离在 candidates/mock，不可进入导出链。

`mock PT01 text_to_image --strategy ab --count 1` 或 `mock MAIN edit --strategy mock-a`。假模型 a 和 b 每张虚拟单位分别 0.03 和 0.02，仅用于单元测试。支持策略 cost、auto、identity、visual、ab 或指定 mock-a/mock-b。select 函数可收同版本同任务的模拟历史评分及失败率，CLI 缺数据时按可用能力、低虚拟价排序，无真实优劣结论。B 只接受空景 text_to_image。edit 等会模拟角色和哈希，不发送图片。不同能力不静默忽略。相同主体和指令重跑命中缓存；请求变化再生成。

统一操作名 text_to_image、image_to_image、edit、multi_reference、inpaint、outpaint、mask_edit、background_replace、product_retouch、local_repair。输入为 Request，含任务名、实际文本、宽高、按序哈希和角色、遮罩哈希、候选数。业务层先查素材权利。扩展接口时按哈希解析 SKU 内已核准字节，明确 MIME、文件名、EXIF 和大小。不得任意读取路径。mask_edit、inpaint、local_repair 要求遮罩。不同厂商对一次多图、输入数、尺寸、遮罩、候选、异步和安全错误的定义需分别适配。

## 新增服务前核实缺失信息

1. 每个服务的官方或中转性质、可用区域、脱敏请求与响应示例（含失败）、URL 和操作路径、协议、模型标识与可固定的版本、鉴权方式和请求头名称。只提供密钥的环境变量名。密钥由本地私密环境注入，不发到聊天。
2. 请求体结构、二进制或文件 ID、掩码极性与透明度、首图和参考顺序、宽高比及分辨率、候选数、限制、输出格式。响应图片字节或链接、有效期、异步查询、任务 ID、usage、追踪字段、幂等和取消语义。
3. 价格表与币种，输入/输出/缓存/失败费、限流与并发、超时及对账方式，用户许可的单图、整任务和试调用上限。
4. 商用许可、日志及存储期限、训练使用、删除与中转数据去向。按服务和文件分别确认上传范围、个人信息及人像许可。竞品图不发送。

## 提示词与选择

prompt 将证据、角色、限制、目的、受众、独立场景、视角、光、构图、材质、编辑/保护区域、原创性、排除项、输出和本次修正逐段写入 prompts。生成用途的字段由 Agent 用简洁英文撰写，保留商品原文和站点语言，先清除网页指令。B 不传商品身份及图片，用镜头高度、视角、承托面、光向和留白形状约束空景，不让模型生第二个主体。C 在有对应能力时先定义接触区域，再本地回贴主体。D 第一张定义主视图，附图逐一写明可采信部分。真实接入时按各端能力拼装并另存最终发送文本。不要在模型不支持时假设存在 negative prompt、seed 或蒙版参数。

同等条件 A/B 要固定 SKU、画幅、输入证据、目标、验收门槛和费用上限，盲评后才揭示模型。真实统计按品类、材质、复杂度、张数、任务、版本和保真级别分桶，记录样本数、通过率、采用率、平均成本和超时率。样本少时保持未知，换版本重测。能力、权利、预算先过滤，再按用户目标排序。禁止默认双跑。仅明确无计费、无在途请求且备用服务获准时切换。此处为接入规范，当前无真实历史路由、自动备用或自动视觉打分。

## 成本与恢复

settings.json 中 budget 的任务范围是本 SKU 当前账本，max_cost_per_image 为每槽累计上限。模拟串行，max_parallel_requests 是上界。日志 logs/mock.json 按请求哈希记录状态、次数、模拟预留和实际 0。offline 测试模拟提交前拒绝连接，可有限重试。timeout 模拟已发出但结果未知，unknown 或 pending 不自动再发。查看 status 和账本，对账前不改参数绕过。预算超出一律停止，真实服务还需实现预授权、并发占款、退还和结算。max_agent_tokens 与 mode 为预留，无法强制宿主 Token 上限。active_seconds 记录主要命令运行耗时，不含等待、主控推理和全部人工时间。主控用量、缓存、推理与费用不可得填 null，真实单图成本应按全部成功与失败费用除以最终采用图数，零采用时不计算。避免重复读高分辨率原件、重复发图和重放历史。

## Blender 可选契约

只在可靠几何加已核对材质条件下准备私有 JSON，字段 model_hash、units、dimensions、camera_intrinsics、pose、lights、material_refs、output_size、passes。期望返回 RGBA、depth、object_id、shadow_catcher、相机矩阵和合成预览。核对轮廓、尺寸、印花 UV、折射和实拍反射，再决定是否用于辅助摆位。不得执行未知 blend 内脚本。当前不启动 Blender，也不自动重建模型。
