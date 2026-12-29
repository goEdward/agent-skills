# 模型、账本与扩展契约

## 默认配置模板

config/providers.example.json 已预填 Gemini Nano Banana 3、GPT Image 2.6 Sunburst、Gemini 与 Images 协议、Bearer 认证和 300 秒超时。HTTPS 服务地址留空，默认模型为 Gemini。模板中的两种模型共用 IMAGE_API_KEY。如服务商给各模型独立凭证，可改为 GEMINI_API_KEY 与 GPT_IMAGE_API_KEY 并分开填写。模板保持模型 enabled，空地址和 Key 会使接口校验失败并阻止请求。

收到用户确认的源站和凭证后，Agent 核验 HTTPS origin，确认模型、协议及 Key 环境变量后，直接写入用户本机私有目录。不要把 Key 放入项目、命令参数、Git、公开文件、结果日志或回答正文。素材上传权利另行确认。交互式安全配置也可运行 python scripts/provider_setup.py。该命令只在本机隐藏输入一次共用 Key，可选分开输入 GPT Key；完整 API 地址和密钥不进入命令历史、公开仓库或商品目录。用户把服务商地址和 Key 提供给当前 Agent 后，Agent 可直接写入本机私有配置，无须手改 JSON。

## 当前边界

仅 `generate` 和 `series` 带有效提交参数时联网。将[模板](../config/providers.example.json)和[环境示例](../templates/config.example.env)分别保存为用户主目录下 `.config/agent-secrets/ecommerce-product-image/` 中的 providers.json 和 config.env，限制本人读写。保留已有配置。顶层 default 选 gemini 或 gpt_image。各项 enabled 为 true，base_url 为确认的 HTTPS 源站，protocol 同提供方名，model 为服务商标识，auth 为 `{"type":"bearer"}`。config.env 按行填写 KEY=value，不加引号，不在项目、命令或对话中展示。仅支持上述固定协议，模板扩展字段暂不生效。

## 请求计数和超时

每次实际发出的生图 POST 计一次。仅预览、不带 `--submit` 的命令和本地预检失败不计。请求发出后遇到超时或断连，按 unknown 计一次，因为服务端可能已接收或计费。费用字段缺失时明确写未知，不估算成零。不得自动重发 unknown。

每个项目的 `logs/live.json` 只记本项目请求，独立版本目录会各自重新计数。一个用户任务跨版本时，在共同任务根目录维护一个 `request-ledger.json`，所有版本使用同一任务 ID 和总上限。每次提交后同步记录项目目录、槽位、请求 token、服务商和状态。新建版本不能重置任务已用额度。先检查 task ledger，再检查项目本地账本。若当前目录结构无法共享账本，先选定一个稳定的任务账本位置并持续复用。

超时以当前启用 provider 配置的 `timeout_seconds` 为准。代码在连接阶段最多等待 10 秒，发送后按该字段等待响应。本机现有 90 秒配置与新配置建议 300 秒不同。对外请求前向用户说明当前生效值，不静默覆盖既有配置。达到超时时记录实际耗时、provider、token 和 unknown 状态。只有 provider 文档和配置提供可核验的查询方式时才查询原请求状态。否则保留 unknown、占用额度并停止自动重试。切换 provider 前先取得对未知费用继续的明确授权。

每次付费提交前使用[请求卡](production.md#每次付费提交前的请求卡)，核对预览 token、输入图序和用途、当前任务累计数、未知状态数、额度及剩余数。修改任一输入、提示词范围、参考角色或预算后重新预览。

## 授权与首张

1. 默认优先使用已配置的 Gemini。明确传 `--provider gemini` 或 `--provider gpt_image`，后者要求服务支持 /v1/images/edits 多图表单和内嵌结果，不能静默退到纯文字。站点和协议以用户实际配置为准。新配置建议响应超时 300 秒，不覆盖旧配置。确认商业编辑、每个源站的外发范围、请求上限及备用授权，费用未知需说明。不能强制金额上限时不接有硬金额限制的请求。
2. 授权后才在 settings.json 设置 allow_upload 和正整数 budget.max_images_per_task。仅当用户明确不限制次数时，才可设为 null 并在 analysis/approval.json 的 unlimited_requests 写入具体授权依据。缺省、仅说放宽或未明确新上限均不能当作不限次数。若需先取得预览，可先记录该字段，预览后保留字段并补齐 scope 与其余授权。reserve_images 预留返工，max_parallel_requests 默认 10，按服务能力下调。rights.json 对每个 source 和 roles 的文件键绑定 sha256 与 upload_to（完整 HTTPS 源站），供应商另核权利。变更权限后重新检查档案与计划。最多三张去元数据同款图。禁发竞品、未经许可的文字与隐私信息。
3. `series PT01 MAIN PT02 --provider gemini` 仅预览。在 analysis/image_plan.json 顶层用 `"pilots":{"listing":"PT01"}` 明确首张，A+ 另设 aplus。未指定时取组内首个 lifestyle，否则取组内第一张。先传该槽，交付仍按原图序。检查 references 中的原始实拍和另列的 visual_anchor、prompt、模型、地址、预算和槽位。单槽也可用 generate，执行相同首图规则。默认每槽一次，明确需要多候选才写 variants 数组，1–3 条不同镜头方向，分别计费。文字按[整图参数](production.md)。实拍按请求体预算压缩，可用 reference_edge 控制长边，不上采样。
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

- Gemini 通道故障最多尝试两次，确定不可用即提前切换。仅明确尚未发送的连接故障可重试。权限、参数或尺寸错误先修原因，质量差先核实身份与提示。已授权 GPT 时由宿主立即对未完成槽改用 `--provider gpt_image` 重新预览、检查授权范围、验首张。不同站点重新核实外发。CLI 不会暗中双发。切换后对比整套一致性，不无故重做已合格图。
- logs/live.json 的 unknown 可能已收费，不重发原请求，不以 HTTP 状态推定免费。先对账。若已明确允许保留未知费用并继续切换，可用 `reserve-switch 请求哈希 … --evidence "授权依据"` 逐笔保留 Gemini 占位。仍计入总额，原状态不变，仅放行 GPT 新请求。未授权、上限不足或 GPT 也超时则暂停付费。保留成功结果及未提交清单。
- status 的 command_seconds 只计命令耗时。竞品浏览、审图和等待另记起止。批次按墙钟算，单请求 elapsed 用于定位慢项，不叠加并发耗时，不把未知用时归到采集。

## 选片与交付

`choose 候选请求哈希 "逐项实拍对照依据"` 暂存到 candidates/selection，查看原图、实际裁切和手机预览。原始候选及选择依据留档。运行 `board` 制作跨平台套图总览和 SHA 绑定的独立复核表。该表需分别记录商品一致性、事实、风格、逐图证据和整套评分。手机缩略图、重复构图、色温、亮度、布景、留白、信息覆盖均要回看。图片级严重缺陷独立阻断，整套加权平均不能抵消。打开 reports/collection/overview.jpg 检查实际缩略图。在命令返回的 .review.json 逐项写真伪判断与依据，不能确定留 null。各项按百分制评分，一致性 30%、整体风格 20%、商业吸引力和参考构图各 15%、互补性和手机效果各 10%。再次运行 board，达到 85 且无缺图、未核查或否决项才标记整套复核完成。替换文件后重新评审。执行 deliver 复核来源与选片后复制到 output 下对应评审目录。审核不能保证合规或转化。
