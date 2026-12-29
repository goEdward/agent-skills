# 模型、账本与扩展契约

## 默认配置模板

config/providers.example.json 已预填 Gemini Nano Banana 3、GPT Image 2.6 Sunburst、Gemini 与 Images 协议、Bearer 认证和 120 秒超时。HTTPS 服务地址留空，默认模型为 Gemini。模板中的两种模型共用 IMAGE_API_KEY。如服务商给各模型独立凭证，可改为 GEMINI_API_KEY 与 GPT_IMAGE_API_KEY 并分开填写。模板保持模型 enabled，空地址和 Key 会使接口校验失败并阻止请求。

收到用户确认的源站和凭证后，Agent 核验 HTTPS origin，确认模型、协议及 Key 环境变量后，直接写入用户本机私有目录。不要把 Key 放入项目、命令参数、Git、公开文件、结果日志或回答正文。素材上传权利另行确认。交互式安全配置也可运行 python scripts/provider_setup.py。该命令只在本机隐藏输入一次共用 Key，可选分开输入 GPT Key；完整 API 地址和密钥不进入命令历史、公开仓库或商品目录。用户把服务商地址和 Key 提供给当前 Agent 后，Agent 可直接写入本机私有配置，无须手改 JSON。

## 当前边界

仅 `generate` 和 `series` 带有效提交参数时联网。将[模板](../config/providers.example.json)和[环境示例](../templates/config.example.env)分别保存为用户主目录下 `.config/agent-secrets/ecommerce-product-image/` 中的 providers.json 和 config.env，限制本人读写。保留已有配置。顶层 default 选 gemini 或 gpt_image。各项 enabled 为 true，base_url 为确认的 HTTPS 源站，protocol 同提供方名，model 为服务商标识，auth 为 `{"type":"bearer"}`。config.env 按行填写 KEY=value，不加引号，不在项目、命令或对话中展示。仅支持上述固定协议，模板扩展字段暂不生效。

## 请求计数和超时

每次实际发出的生图 POST 计一次。仅预览、不带 `--submit` 的命令和本地预检失败不计。请求发出后遇到超时或断连，按 unknown 计一次，因为服务端可能已接收或计费。费用字段缺失时明确写未知，不估算成零。不得自动重发 unknown。

总额与单图质量分开管理。分镜确定时，按首轮每张一次加整套共享的两次返工机会给出建议，例如七张首轮加两次返工共九次。先获得上限，再写预算。已有明确上限按原值，不因建议值增加费用。预算足够时不要逐张再问。reserve_images 默认 0，不要把计划返工重复扣除。首版加最多两次返工，明确的多候选也占这个位置的次数。同因无进展先停。超时占总额，未出图不算视觉返工。

单项目直接使用 logs/live.json。同任务的新版本必须存放在任务根的 versions/版本名/原SKU 下，共用根目录 request-ledger.json 和任务锁。根项目上限与各版本上限同时生效，已导入的基准按原请求去重。稳定使用同一个槽位名，重排时在原项目和新版 reports/provenance.json 的 mapping 中给同一用途写相同的位置编号。已有总账的上限调整只在明确授权后执行。预览和提交分别核对 task.used、limit、remaining、unknown。不要用拷贝、切换模型或新目录重置次数。

连接上限为每次 10 秒。连接成功后按启用通道的 timeout_seconds 设置套接字等待时间，模板默认 120 秒。它不代表整次任务的墙钟总时长。只报告服务商、耗时、状态、请求标识短前缀及对应动作。不要展示令牌、原始响应或图片编码。

请求体按实际编码后的整体字节数控制。max_request_bytes 默认 1500000。先保留关键实拍，长边默认至多 1440，按需用 reference_edge 调整。先去元数据，过大的不透明参考图可转高质量 JPEG，透明图和蒙版保持 PNG。需要细节时减少无关参考，检查有效分辨率。过大先本地拒绝，不能直接放大限制。服务返回 413 时分清生图端和会话端，见[恢复](recovery.md)。默认简报，--full 仅用于本地诊断。

每次付费提交前使用[请求卡](production.md#每次付费提交前的请求卡)，核对预览 token、输入图序和用途、当前任务累计数、未知状态数、额度及剩余数。修改任一输入、提示词范围、参考角色或预算后重新预览。

## 授权与首张

1. 默认优先使用已配置的 Gemini。明确传 `--provider gemini` 或 `--provider gpt_image`，后者要求服务支持 /v1/images/edits 多图表单和内嵌结果，不能静默退到纯文字。站点和协议以用户实际配置为准。新配置默认响应超时 120 秒，不覆盖旧配置。确认商业编辑、每个源站的外发范围、请求上限及备用授权，费用未知需说明。不能强制金额上限时不接有硬金额限制的请求。
2. 授权后才在 settings.json 设置 allow_upload 和正整数 budget.max_images_per_task。仅当用户明确不限制次数时，才可设为 null 并在 analysis/approval.json 的 unlimited_requests 写入具体授权依据。缺省、仅说放宽或未明确新上限均不能当作不限次数。若需先取得预览，可先记录该字段，预览后保留字段并补齐 scope 与其余授权。reserve_images 预留返工，max_parallel_requests 新项目默认 3，按服务能力下调。rights.json 对每个 source 和 roles 的文件键绑定 sha256 与 upload_to（完整 HTTPS 源站），供应商另核权利。变更权限后重新检查档案与计划。最多三张去元数据同款图。禁发竞品、未经许可的文字与隐私信息。
3. `series PT01 MAIN PT02 --provider gemini` 仅预览。在 analysis/image_plan.json 顶层用 `"pilots":{"listing":"PT01"}` 明确首张，A+ 另设 aplus。未指定时取组内首个 lifestyle，否则取组内第一张。先传该槽，交付仍按原图序。检查 references 中的原始实拍和另列的 visual_anchor、prompt、模型、地址、预算和槽位。单槽也可用 generate，执行相同首图规则。默认每槽一次，hero 和 important 不自动扩张次数。明确需要多候选才写 variants 数组，1–3 条不同镜头方向，分别计费。文字按[整图参数](production.md)。实拍按请求体预算压缩，可用 reference_edge 控制长边，不上采样。
4. 用户确认实物和分镜后，宿主记录 analysis/approval.json。scope 用预览值，identity 写用户认可的实物及仍未知处，storyboard 写同意的分镜与差异，consent 记录已获准的站点、模型、实拍范围、费用与任务级总上限。不得虚构批准。设计、底图、参考角色、预算或模型变化会使 scope 失效。按[返工分流](production.md#按缺陷选择修订或重新设计)处理候选，并重新核对上传许可。仅缺少授权时再问。相同命令追加 `--submit <preview>` 才联网。
5. 再预览同一序列取得 review_required，先展示样张和实拍对照。用户认可最终样张并允许同站复用后，在 analysis/series_reviews.json 中按 `{"<token>":{"sha256":"<sha256>","approved":true,"notes":"实拍对照结果和用户决定","anchor_for":"listing","upload_to":"<原请求的完整 HTTPS 源站>"}}` 记录。保持首槽不变，再预览提交余图。已锁定时可只传未完成的子集。每批只处理一组。禁止拆成多个单槽绕过首图。每轮单独对照，失真只返工相应槽。原生图与裁切结果保留，标明有无放大。

## 提交前核查

仅从 product.py 的 generate 或 series 预览和提交。不要直接调用底层传输函数，不另写脚本拼装请求或修改账本。提交前重建请求，对照接口、文本、图片内容及顺序、授权、账本、预算和并发设置。GPT 表单只忽略随机分隔符。预览改变须重新检查。相同请求复用已有记录。已有候选优先审阅或 revise，确需重新设计时在对应槽注明 redesign_reason 并复核授权。一次性重做全部版本应独立建档。

旧项目无有效基准的余图只供审阅，不能补造上传许可或来源。首图确认过但未登记复用时，先核对真实许可和模型。仅有用户认可画面不能推断可以再次外发。

## 锁定首张视觉基准

首次核对外发范围时一并说明后续将向同一服务发送已确认样张。已有有效许可直接复用。仅记录实际确认的 token 和文件哈希。用户要求修正时等修正版获准再锁定。按组只启用一张，Listing 用 listing，另行制作的 A+ 首屏用 aplus。切换模型或替换基准时保留历史记录，移除旧记录的 anchor_for，新首张从原始实拍开始，重新确认。不要将生成图移入实拍目录。

首槽初次生成只带原始实拍，首槽修订另带本张编辑底图。后续各槽的 source 和 roles 共选一到两张实拍，接口自动把同一张已确认的基准图作为最后一张输入，总数最多三张。预览的 visual_anchor 单列文件、token 和哈希。批次内复用编码，提交时重新验证。不得从后续候选中挑选下一级基准。用户未授权复用或输入数量超限时，先明确缺口，不静默省略实拍。验收先对照原始实拍，再核对基准风格与场景差异。

同图修订时按[连续修改](production.md#同图连续修改)单独先验。edit_source 为本张要编辑的版本，visual_anchor 为其他画面的共同风格依据。明确核对两者是否获准复用。禁止把未通过的本张修改作为下一张商品图的实物依据。仅原始实拍决定实物结构。

## 快速切换和账本

- 两种通道在提交 POST 前遇到临时连接故障重连一次。证书或配置错误直接停止。未发送的失败写入 logs/connections，记录为 not_sent，不占次数。任何一个批次失败，停止后续批次，已发出的同批请求只收集结果。
- 用户已授权可用备用时，首次未锁定基准的单张首样用 generate 槽位 --provider gemini --fallback gpt_image 同时预检两条路径，反向同理。检查两份预览、原图权限、超时和原站，展示同一张请求卡。将备用预览中的 scope 和 preview 分别记为 approval.json 的 fallback_scope、fallback_preview，在 fallback_consent 记录用户同意的模型和站点。用相同参数和主预览提交。仅主通道连接重试耗尽且确认零发送时自动尝试备用。若共用源站，两者可能同时不可用。备用成功后先核实新首样，按实际通道重新预览余图。锁定样张后禁止擅自跨模型复用。没有获准且兼容的备用，或备用也失败，立即停止并提示用户检查网络、服务地址和通道配置。不要反复试探或继续无关工作。
- 发送中或等待响应时超时、断连和返回异常均保留 unknown，停止后续提交，禁止盲重发。明确接受未决费用、保留占位并授权继续新请求时，才在原版本运行 acknowledge 请求哈希 --evidence "确认依据"。保留原状态和额度，禁止重发原请求。只接受从 Gemini 切换 GPT 的授权继续使用 reserve-switch，不扩大范围。只有服务商配置和文档提供已核实的查询方式时才查原请求。
- status 的 command_seconds 是本地命令时间。task.request_timing 合并并发请求区间，缺记录的时间单独标明。旧项目只保留 TimeoutError 的记录不能反推为未发送。

## 选片与交付

`choose 候选请求哈希 "逐项实拍对照依据"` 暂存到 candidates/selection，查看原图、实际裁切和手机预览。原始候选及选择依据留档。运行 `board` 制作跨平台套图总览和 SHA 绑定的独立复核表。该表需分别记录商品一致性、事实、风格、逐图证据和整套评分。手机缩略图、重复构图、色温、亮度、布景、留白、信息覆盖均要回看。图片级严重缺陷独立阻断，整套加权平均不能抵消。打开 reports/collection/overview.jpg 检查实际缩略图。在命令返回的 .review.json 逐项写真伪判断与依据，不能确定留 null。各项按百分制评分，一致性 30%、整体风格 20%、商业吸引力和参考构图各 15%、互补性和手机效果各 10%。再次运行 board，达到 85 且无缺图、未核查或否决项才标记整套复核完成。替换文件后重新评审。执行 deliver 复核来源与选片后复制到 output 下对应评审目录。审核不能保证合规或转化。
