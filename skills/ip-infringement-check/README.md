# ip-infringement-check

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/ip-infringement-check`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `ip-infringement-check`，严禁覆盖本地隐私配置”即可。

零成本、零接入、免 API Key 的跨境/亚马逊产品侵权快速初筛 Skill，一份源码同时适配 **Antigravity / Codex / Claude Code** 及 **macOS / Windows / Linux**。

## 核心能力

- **美国商标实时直查（零 Key）**：动态发现 USPTO 官方 Trademark Search 接口，查询有效（`Live`）商标、尼斯分类（支持 `--ic` 精准过滤）、持有人（自动兼容人名正反序 `First Last` ↔ `Last, First`）与 TSDR 链接；支持含标点品牌自动变体展开、Live=0 时自动补查历史 `Dead` 记录挖持有人，以及 Listing 精准词标去噪排雷。
- **全球外观与发明专利检索（零 Key + 并发去重 + 全表内嵌小图点图放大）**：直连 Google Patents 公开接口与官方 USPTO PPUBS 匿名会话（单飞会话锁、Google Patents 单飞探测熔断与 `--ppubs-first` 直连选项、遇 503 自动切换 PPUBS `S.kd.` 美国外观与 `NOT S.kd.` 发明专利、标题 0 命中自动宽召回补检、自动规范 2001 年起美国外观 `S1` 链接并以 4 并发 + 429/503 熔断为展示的每条外观专利提取 120px 清晰小图与高清大图/PDF——直接嵌在专利号旁支持点图放大，极新 403 或限流自动降级 USPTO 免登录官方 PDF 直链），支持 `--aliases` 专利术语同义词并发合并去重、竞品持有人（`assignee`）专利+商标双维度反查。
- **隐藏 IP / 去敏爆款专项核查（`--suspected-ip` / `--ip-resemblance`）**：结合主图视觉识别，支持一次并发核查疑似关联影视/动漫/游戏 IP 的美国版权局（优先 `VA`/`PA` 视觉视听登记）与 USPTO 全类目 Live 商标，自动一票否决前台“新起量公模”误降级。
- **批量选品排雷（`batch` 子命令）**：支持一次性并发初筛多款候选产品（逗号分隔 / CSV / TXT），自动按 `HIGH / MEDIUM / LOW` 风险等级排序输出总表。
- **亚马逊前台信号交叉初判**：支持传入同款真实在售月数、FBA 卖家数、多店共图公模标记（`--shared-images`）、僵尸链接标记、疑似 IP 相似标记（`--ip-resemblance`）与主图已复核标记（`--visual-checked`），内置高视觉 IP 载体词轻量护栏，精准区分“新起量公模”、“新上架独卖私模”与“去敏蹭 IP 爆款”。
- **美国版权局官方检索（零 Key + 脏数据净化）**：直查 US Copyright Office Public Records API，自动过滤空壳旧期刊记录、标注低相关单字匹配，并按相关度与 `VA`/`PA` 视觉视听作品优先排序；全部子命令均支持 `--format markdown` / `json`。
- **人工深挖、以图搜图与 TRO 卷宗直达链接**：自动生成 WIPO、EUIPO（支持以图搜图）、TMview、USPTO、Google Lens、Justia 联邦卷宗（Schedule A）、SellerDefense TRO 库及微信搜一搜预警关键词模板。

## 依赖与测试

- `scripts/ip_check.py` 仅使用 Python 3 标准库（内建 `urllib` + 系统 `curl` 双引擎回退，兼容代理与跨平台环境），支持 macOS/Linux（`python3`）与 Windows（`py -3` / `python`）。
- 隐私状态：**无本地私有配置、无 API Key、无业务数据依赖**。
- 运行单元测试：
  ```bash
  python3 -m unittest discover -s tests
  ```
- 快速实测示例：
  ```bash
  python3 scripts/ip_check.py scan --product "magnetic phone stand" --country US --brand "MagSafe"
  ```
