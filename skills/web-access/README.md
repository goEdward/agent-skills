# web-access（跨平台 · Antigravity & Codex 适配版 3.5.0）

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/web-access`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `web-access`，严禁覆盖本地隐私配置”即可。

联网研究、来源选择、网页读取与外部浏览器 CDP 任务的统一入口（基于上游 `eze-is/web-access v2.6.0` 选择性合并与本地增强）。

## 双端结构说明

本 Skill 共享全部底层 Node.js 脚本（`scripts/*.mjs`）与配置模板，并通过 `agents/` 差异目录分别适配不同 Agent 的工具路由：

| 目录 | 作用 |
| :--- | :--- |
| `scripts/` | 共享底层 CDP、Profile 选择、SQLite 快照、网址脱敏、站点匹配与轻量网页/V2EX/HN 抓取脚本 `fetch-clean.mjs`（需 Node.js 22+） |
| `templates/config.env.template` | 本地外部浏览器配置模板 |
| `agents/antigravity/` | **Antigravity 专属层**：优先 `search_web` + `browsermcp` → 本地外部 CDP（默认不自动调用内置 `browser` subagent），含自动挂载的 `rules/web-access-routing.md` |
| `agents/codex/` | **Codex 专属层**：公开页优先原生直读，需浏览器（含知无不言）默认使用内置浏览器，按个人偏好可选本地浏览器，含 `openai.yaml`。普通和维护者模式均将 `rules/web-access-routing.md` 写入全局 AGENTS.md 受管区，联网前加载，纯离线任务跳过 |
| `SKILL.md` | 通用基线入口（供其他兼容 Agent 使用） |

## 3.3.8 Codex 浏览器偏好

普通用户无需配对 Chrome。访问限制始终优先。需要浏览器时，按本次指定、个人站点偏好、个人默认偏好、内置浏览器的顺序选择。已有 MCP 实例名只用于选定本地路径后的实例选择。未登录或内置能力不足时说明缺口，不自动连接个人浏览器。Antigravity 沿用原有路径。

长期偏好写在 Codex 用户目录的 `AGENTS.md` 中，放在 `<!-- agent-skills:start -->` 与 `<!-- agent-skills:end -->` 受管区之外。可直接说「请把浏览器偏好保存到个人全局规则的非受管区。仅访问 example.org 时用本地 Chrome，其余用内置浏览器。」更新时保留个人段落，不要修改挂载的 Skill。已有个人全局默认仍生效，按需自行调整。

## 3.3.7 动态正文补读

直读或脚本提取缺少动态正文且无可替代原文时，按站点与浏览器规则补读一次，核对目标内容。

## 3.3.6 关键事实核验

按适用对象和具体操作核对官方原文。证据不足或冲突时优先补读，必查来源缺失时说明限制。已有充分有效证据的追问可直接回答。

## 3.3.5 批量排序与失效页识别

批量检索的 `--sort relevance` 在 V2EX 使用 `sumup`，HN 仍按相关性排序。HTTP 200 页面标题与主标题均提示页面不存在时标记 `possible_not_found`。长文缺关键条件或讨论缺具体做法时按需[补读](references/reading.md)。

## 3.3.4 证据补读和讨论筛选

批量文字输出标出截断后的续读位置，关键词未命中会提示放宽筛选。V2EX/HN 可用 `--mode mixed` 从已有回复中混合抽样。知无不言保留标题弱相关帖的正文预筛，最终仅推荐正分候选。详见[提取速查](references/reading.md)。

## 3.1 网页整理与并发批抓

见[提取速查](references/reading.md)。旧命令保留。普通网页改为结构化 Markdown，支持离线 HTML、目录、章节、表格、续读。论坛预览可按 ID 回读；V2EX/HN 适配器支持单帖与多帖有界并发、多关键词 `--q` 交错去重及 `--max-chars` 总预算防落盘；多 URL 用 `collect-pages.mjs`（支持免临时文件直传 URL 或 `--stdin`）；跨源并跑（V2EX + HN + 多静态页）用 `research-batch.mjs` 一键并发扇出。浏览器指令以用户指定、个人规则和站点例外为先。

流程为站点检查 → 有界下载与解码 → HTML 树解析 → 结构化缓存 → 选区和输出。Node.js 22+ 可直接运行，无需 npm 安装。随包提供 [parse5 和 entities 许可](scripts/lib/vendor/LICENSE.txt)。在空的临时目录用 npm 安装 parse5@7.3.0、entities@6.0.1、esbuild@0.25.12，创建 parser.mjs，内容为 `export {parse} from 'parse5'; export {decodeHTML} from 'entities';`。运行 `node_modules/.bin/esbuild parser.mjs --bundle --minify --format=esm --platform=node --outfile=html.mjs`，产物对应 scripts/lib/vendor/html.mjs。更新时复查依赖和许可。离线基准运行 `node scripts/benchmark-reading.mjs`。

触发回归用“帮我查一下这篇官方文档中的费率表”验证联网选源，用“把下面这段文字改得简短些”验证离线跳过，用“只整理给定 HTML，不要联网”验证离线处理。

## 3.5.0 批量搜索与按需回读

`search-api.mjs` 兼容原有单查，独立关键词可一次传入 `queries`。长结果用 `research-session.mjs` 在当前进程中保留同一份搜索结果或公开网页选区，按编号、关键词和游标读取。无需安装依赖或另配密钥。见[批量调用](references/search-source-routing.md#可选-ai-搜索-api-回退)和[分页示例](references/reading.md#长结果分页)。

回归场景「并行查这几个公开站点，核对条款及例外」应保留独立来源和反证。「仅整理所附文本，不要联网」跳过搜索。明确限定来源时不扩大站点范围。

## 3.4.0 多源搜索

原生搜索优先。统一 API 默认并发 Keenable 与 Exa，去重后非聚合页少于 3 条时补查 Tavily，深度调查可三家并发。见[搜索 API 回退规则](references/search-source-routing.md#可选-ai-搜索-api-回退)。

## 3.2.4 亚马逊卖家经验来源覆盖

用户未限定来源时，卖家实操/经验默认检索知无不言、Amazon Seller Forums 和相关 Reddit。知无不言优先，后两处做辅助查询，即使知无不言已有相关结果也不跳过。政策、费用、资格、时限和买家商品问题沿用各自路由。详见[亚马逊卖家讨论指南](references/amazon-seller-discussions.md)。

## 3.2.5 Browser MCP 收尾核对

按任务页 ID 记录关闭结果。不要关闭可能仍被其他对话使用的标签组。Codex 当前实测中，关闭一个任务页时组保留，关闭最后一个页面时空组消失；遇到组级确认且无法确认组内页面都归本任务所有时停止。详见[浏览器操作](references/access-details.md)。

## 3.3.0 Browser MCP 新页导航超时恢复

对 Linux.do 和可能较慢的登录态站点，先创建空白后台任务页并登记返回 ID，再按 ID 导航。导航超时时复用已知 ID 核实页面，不重复建页或枚举标签。此流程于 2026-12-25 在 Codex Browser MCP 的指定浏览器上实测通过一次，空白页创建成功，后续导航成功；Antigravity、Windows 未实测。具体规则见[浏览器操作](references/access-details.md)和[L 站流程](references/site-patterns/linux.do.md)。

## 3.2.9 按 agent 隔离标签组

Codex 与 Antigravity 使用各自标签组和 Browser MCP 连接，同一 agent 的多个对话可能共享状态。3.3.3 起，缺少权限、接口或组信息时跳过组检测，不要求人工确认。按建页回执核对实例和任务页 ID，发现串组、连接或页面归属异常时停止，不挪动标签组。只关闭自己创建的页面，不能删除可能仍被其他对话使用的组。Codex 实测关闭一个任务页时组保留，关闭最后一个页面时空组消失。跨 agent 隔离没有在单一客户端会话中实测。

## 3.2.2 多问题与跨社区检索

“搜论坛看看大家用它干嘛、卡在等候怎么办”按用途和故障分别选词，默认尝试两个独立社区，核实原帖及后续反馈。“只查指定论坛”遵守来源范围，“只查官方支持地区”直读官方，“只整理给定文字”离线处理。“必须查某站”确保覆盖该站，“优先查某站”先在该站取证。追问复用仍适用的原文，按[来源指南](references/search-source-routing.md#失败与缺口)补查缺口。

## 3.2.1 论坛检索

V2EX 详情核验淘汰后有限补位。V2EX、HN 和 Linux.do 支持按用户时区筛选。Linux.do 仅走已登录任务页，支持长帖抽样和分项失败回执，访问受限时停止新请求并保留已返回的内容。见[时间窗说明](references/reading.md#时间窗与查询回执)和[L 站流程](references/site-patterns/linux.do.md)。

## 3.2 按需补源与研究范围

[来源指南](references/search-source-routing.md)区分快速核验、实测、卖家经验、清单与趋势。按需用已有检索能力发现项目、技术复盘和行业事件，不新增服务商、账号或联网探测。X/Twitter 和小红书仅限公开搜索摘要。脚本对已知域名做请求前和显式导航检查，不能替代浏览器、扩展或其他工具的访问控制。

回归示例：“比较最近两版的实测”应区分版本及原始证据；“找五个开源替代品”按仓库归并；“只整理以下帖子”离线处理；“只查官方价格”不扩社区。日期与展示计数见[读取速查](references/reading.md)。

## 联网检索覆盖

所有联网检索回答末尾默认用 1 行说明检索覆盖（纯离线或单页纯提取免报），如实列明查询数、摘要站数 / 精读原文数、主要信源类别及缺口；论坛调研另含去重候选、正文预筛、重点精读、实际阅读的回答与楼中楼。知无不言仅在原站明确标记时计为官方精华。未核实、仅索引、仅摘要、登录受限或部分截断时明示范围，不把上限写成实绩。无需为补统计额外翻页。

## 知无不言检索

Windows 和 macOS 使用同一套 Node.js 22+ 脚本。只读当前客户端挂载的[站点流程](references/site-patterns/wearesellers.com.md)。内置浏览器通过站内搜索和可见链接阅读。本地浏览器路径用 `survey-js` 生成浏览器同源查询。两端使用 `comments-js` 压缩已加载回答。未引入子 Agent、浏览器新依赖或额外常驻全局规则。

按标题与正文匹配、经验线索、日期、数字细节、互动与收藏、反例线索筛选，权重见[评分实现](scripts/seller-evidence.mjs)。广告线索降分，混合高低回复帖子，分值不代表真实性。默认返回精简 JSON，精选超出预算时附其余候选 ID。索引或 DOM 仅在当前执行中处理，未读楼层和被截断内容需要按原帖核实。站点结构变化时不要把空结果解释为没有讨论。

## 🔒 本地配置（物理隔离，绝不进 Git）

Browser MCP 无偏好时，单实例自动使用，多实例由 AI 列出名称让用户选择，可选记住、仅本次、跟随插件或每次询问。只在用户确认后用 `scripts/browser-preference.mjs` 存入本机配置。CDP 目标不唯一时单独选择目录，也可只用于本次。多实例用户可在客户端个人规则中指定扩展实例名（Codex 写在受管区之外，Antigravity 用独立本机规则）。插件名称与本地 CDP Profile 目录分开配置。新建、复用和清理参见[实例选择规则](references/access-details.md)。

每台设备的浏览器类型、Profile 名称与 CDP 端口不同，配置统一保存在仓库外部。可选搜索 API 密钥也只保存在此文件：

- **macOS / Linux**：`~/.web-access/config.env`
- **Windows**：`%USERPROFILE%\.web-access\config.env`

在上述仓库外文件中按需填写 `KEENABLE_API_KEY`、`EXA_API_KEY`、`TAVILY_API_KEY`。Keenable 无密钥时走匿名搜索，受 IP 和域名限制。旧配置保留原选择，启用新默认请将 `WEB_ACCESS_SEARCH_PROVIDER` 改为 `parallel`。不要把密钥放进仓库、提示词或命令行参数。

新设备部署时，可运行仓库根目录的 `python3 setup.py --only web-access --init-secrets`（仅在 `~/.web-access/config.env` **不存在**时由 `templates/config.env.template` 创建），再按本机浏览器实际路径填写。个人私密站点经验可放 `~/.web-access/site-patterns/`（同名优先于仓库内置经验）。

> **⚠️ 更新安全声明**：`git pull` 与 `setup.py`（含 `--init-secrets`）**绝不会覆盖已存在的 `~/.web-access/config.env` 或个人 `site-patterns/`**。AI 协助更新时也严禁以模板覆盖这些本地文件。

## 查询与性能验证

按主张和结论范围选择路径。稳定解释或推理且未要求最新信息/来源时用模型知识；需最新事实、指定来源或实测时联网，混合问题只核验易变部分。简单事实有明确权威出处时直查原文；来源选择不明确、体验比较、高风险或需要概括普遍讨论时按需读取[来源指南](references/search-source-routing.md)。方向明确的讨论直接查。开放题或说法不明时可先宽搜并读少量相关样本，提取社区用语、争点和遗漏角度，再结合用户原词定向补查；首轮已充分覆盖就停止。简单无歧义问题通常一条查询，多子问题或比较才用 2–3 条互补查询。Codex 与 Antigravity 共用质量要求。普通公开问题优先原生搜索；只在跨源核验时并发多站。浏览器操作和 Jina 限制见[按需说明](references/access-details.md)。

在技能目录执行 `node scripts/benchmark-access.mjs 9`。脚本在临时目录构造三个模拟站点，验证结果一致，再交替测量逐站和批量启动的中位耗时。仅统计本地子进程、匹配与输出，不访问互联网或用户配置。耗时随机器变化，不设固定毫秒门槛。仓库根目录的 `python3 -m unittest discover -s tests` 检查实际挂载的引用、关键约束和每个入口 2,000 字符预算（Windows 可用 `py -3`）。

仅在测速时为本次进程设置环境变量 `WEB_ACCESS_TIMING=1`。`fetch-clean.mjs`、`collect-pages.mjs` 和 `research-batch.mjs` 会向标准错误输出带 `stage`、`ms` 的计时行，保留原有正文与错误信息。总时间涵盖脚本主流程，V2EX 和 HN 批量搜索另列搜索与读帖阶段。计时行不写查询词、链接或正文。Linux.do 直接使用同源脚本已有的 `loginMs`、`firstMs`、`extraMs` 和 `ms`。浏览器建页、关页、失败回退和其他工具按调用回执单记。总时间已含子阶段，并发耗时按实际起止计算，勿重复累加或当成完整响应时间。

端到端复测时在相同客户端、模型、网络和登录条件下，在独立会话交替测试基线与新版。每种至少 3 轮，记录总耗时中位数、工具调用数、实际读取量、有效回答数与未取得的内容。仅在可观察时记录 Token。只比较证据覆盖相当的结果，跳过的场景注明未测。

| 请求示例 | 应检查的行为 |
| --- | --- |
| 仅润色我给出的段落 | 不联网 |
| 介绍一个明确的新产品 | 核对官方原文，不扩展到口碑 |
| 有没有办法实现这个功能 | 核心未内置时查扩展与限制，区分提案和已实现 |
| 只查原生是否支持 | 核实当前版本，不另找第三方方案 |
| 仅摘录给定文档中的参数表 | 直接提取，跳过来源指南，不初始化浏览器 |
| 亚马逊仓储费变了吗 | 查电商和政策行，核对对应站点公告、生效时间及适用范围 |
| Gemini 最近更新了什么 | 查 AI 行，核对官方日志、客户端版本和开放地区 |
| 哪个工具更好用 | 按产品领域找可比的独立实测、长期体验与反例，排除同源推广 |
| 某项治疗建议可靠吗 | 查医疗健康行，核对指南与独立证据，说明适用人群和不确定性 |
| 比较两个版本的官方说明 | 合并独立读取，不重复打开同一原文 |
| 搜知无不言卖家讨论 | Codex 默认内置浏览器，Antigravity 优先 Browser MCP，区分主帖、回答和楼中楼 |
| 读取动态页或登录后的内容 | 验证目标字段、登录提示和清理结果，按客户端规则回退 |
| 批量检索同站帖子 | 分开记录去重数、主帖数、实际精读数和时间，不重复探测连接 |

## 依赖与测试

- Node.js 22+（仅使用标准库，零 `npm install` 依赖）
- **Windows 防重复弹出 CDP 授权**：`check-deps.mjs` 在 Windows 下优先通过 WMI (`Win32_Process.Create`) 脱离命令执行器 Job Object 启动常驻 Proxy，并将首次授权等待超时放宽至 25 秒。若本地沙箱限制 WMI 导致仍重复弹窗，在普通 PowerShell 运行一次 `platforms/win/start-cdp-proxy.ps1` 常驻即可（停止用 `platforms/win/stop-cdp-proxy.ps1`）。
- 运行单元测试：
  ```bash
  node --test scripts/*.test.mjs
  ```

### 旧版代理迁移（`--legacy-stop`）

若端口上运行的是旧版 `cdp-proxy.mjs`（缺少 `instanceId` 安全维护接口或未启用 Bearer 认证），`check-deps.mjs` / `cdp-call.mjs` / `proxy-maintenance.mjs` 不会自动强停或静默替换：

1. 先确认旧代理处于空闲且无受管任务页：`node scripts/proxy-maintenance.mjs status`（确认 `managedTabs` 为 `0`）。
2. 若为旧版已认证实例（`legacy: true`），执行一次显式迁移停止：`node scripts/proxy-maintenance.mjs stop --legacy-stop`。
3. 若为更早的未认证旧服务，先手动结束该旧进程，再执行 `node scripts/check-deps.mjs --quick` 启动新版代理。
