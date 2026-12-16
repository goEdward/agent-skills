---
name: ip-infringement-check
description: 对电商产品、品牌、Listing 或关键词做侵权排查，初筛外观专利、发明专利、美国商标、版权及 TRO 风险。 Screen Amazon products and listings for patent, trademark, copyright and TRO risks.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/ip-infringement-check"
---

# ip-infringement-check（零成本·零接入产品侵权快速排查）

运行 Python 脚本前先实测解释器版本。PATH 启动器不可用时，依次检查客户端随附的 Python、macOS Homebrew 和 `uv python find --offline --no-python-downloads`。用验证过的可执行文件绝对路径替代下文启动器，参数单独传递，脚本路径加引号。按实际任务检查所需模块。

更新本技能先读 [README](README.md#update)。

本 Skill 不依赖任何付费 SaaS、商业 API Key 或额外 MCP Server，仅使用 **Python 3 标准库脚本 + 公开免 Key 官方接口 + 公开网页检索**，在几分钟内完成一款跨境/亚马逊产品的专利、商标、版权与 TRO 预警初筛。

## 何时触发

- 用户想快速排查某个产品、英文品名、竞品品牌/公司、或一段 Listing 文案是否存在**外观专利、发明专利、商标词、版权或 TRO 侵权风险**。
- 用户显式调用 `/ip-infringement-check` 或 `$ip-infringement-check`。

## 核心原则

1. **禁止凭记忆编造专利/商标结论**：所有专利号、商标 Live/Dead 状态、尼斯分类、版权登记号必须由 `scripts/ip_check.py` 现场查询官方免 Key 接口或联网检索获得。
2. **零成本、零接入**：不要要求用户配置任何 API Key、安装额外二进制或付费订阅；若个别官方接口因网络波动失败，明确标出失败项并提供对应的官方直达核验链接。
3. **如实披露盲区**：每次报告末尾必须说明**专利审查盲区期（申请未公开）**与**脚本不含付费全球以图搜外观引擎**的边界。

## 四步标准排查流程（SOP）

### 第 1 步：提取排查要素与前台辅助信号
从用户输入（中文/英文品名、亚马逊竞品链接/ASIN、标题/五点、竞品品牌或公司名、或一批候选品）中提取：
- `--product`：核心英文产品词（如 `magnetic phone stand`；若用户只给中文，先译成最标准的英文类目通用词）。
- `--aliases`：**强烈建议由 AI 自动补充 2～3 个专利术语同义词**（如 `mobile device holder,cell phone bracket`），脚本会并发查询并按专利号自动去重，防止亚马逊前台词与专利标题词不一致导致漏检。
- `--country`：目标站点对应国家码（默认 `US`，支持 `EP` / `DE` / `GB` / `JP` / `CN` / `ALL`）。
- `--brand` / `--assignee`：可选，用户拟用品牌名或头部竞品的品牌名/公司主体名/法人拼音。传入 `--brand` 在 Live 为 0 时会自动补查历史 `Dead` 记录以挖掘背后持有人；传入 `--assignee` 会**同时并发反查专利与 USPTO 商标**，且自动兼容英文/拼音人名正反序（如 `First Last` ↔ `Last, First`）。
- `--suspected-ip` / `--ip-resemblance` / `--visual-checked`：**遇到文案“去敏”但外观酷似影视/动漫/游戏/潮玩角色的商品时必传**（如 `--suspected-ip "Scrat,Ice Age"` 或 `"Hoppers,Pixar,Tom Lizard"`，优先传独立词而非拼词）。脚本会在同一次 `scan` 中并发追加查询这些 IP 的**美国版权局（优先 VA/PA 视觉视听登记）与 USPTO 全类目 Live 商标**（不受 `--ic` 限制），并自动一票否决前台“新起量公模”降级。另外，对 `crochet`/`plush`/`doll`/`figurine`/`coaster`/`sticker`/`keychain` 等高视觉 IP 载体品类，脚本自带**轻量防漏看图护栏**——若既未传 `--suspected-ip`/`--ip-resemblance` 也未传 `--visual-checked`，前台信号不会直接降级为中低/较低风险公模（会在报告中提醒先看主图；已看图确认无隐藏 IP 时补传 `--visual-checked` 放行）。
- `--listing` / `--keywords` / `--ic`：可选，传入标题/五点文本自动提取品牌词并批量并发检测 USPTO 有效商标；**建议同时传入商品对应的尼斯分类 `--ic`（如酒具/厨房 `21`、电子配件 `9`、玩具运动 `28`）**，减少跨类泛词噪音。
- **直接丢亚马逊链接/ASIN 时（标准六件套提取）**：利用联网/浏览器工具从目标页与核心词搜索页一次提取：
  1. **标题、品牌、类目**（顺手推算对应尼斯分类 `--ic`）；
  2. **卖家注册主体**：点开/读取卖家信息页的 `Business Name`（如中国公司拼音），优先作为 `--assignee` 反查；若 `--brand` 查出关联个人持有人，再补查该持有人名下专利与商标；
  3. **真实在售时长与变体结构**：读取 `Date First Available` 并核对最早实拍图评（防老链接换款/合并僵尸）；若详情页缺失 DFA 或品牌为 `Generic`，改用 **ASIN 前缀批次 + 首条评论日期 + 同款搜索页链接批次** 估算，并检查是否存在跨款合并变体拉评论；
  4. **同款不同品牌 FBA 卖家数**（`--fba-sellers`）；
  5. **主图哈希复用信号**：比对搜索结果页同款主图文件名/URL 哈希，若多家不同卖家共用完全相同主图，传入 `--shared-images`（强公模信号 + 盗图版权地雷）；
  6. **视觉看图识隐藏 IP（Visual IP Triage）**：凡属摆件、毛绒、钩针、杯垫、贴纸、服饰图案、节日造型或用户提及“像某个 IP”的商品，**必须下载并实际查看商品主图**（单品直接查看 1 张主图；批量排查时委托只读子代理识图并仅返回文字结论以控上下文），识别文案刻意隐藏的影视/动漫/游戏角色特征（如非自然解剖特征、标志表情/道具/配色），挖出原 IP 名后传入 `--suspected-ip`。
- **前台辅助信号交叉原则**：
  - `--listing-age-months` + `--fba-sellers` + `--shared-images` + `--zombie-suspected` + `--ip-resemblance`；
  - **隐藏 IP 一票否决**：若主图高度疑似知名角色/影视 IP 衍生款（传入 `--suspected-ip` 或 `--ip-resemblance`），即便「上架 <1 年 + ≥4 家白牌 `Generic` 同款」也**绝不是安全公模**，直接判为**极高风险（疑似去敏蹭热映/知名 IP 窗口期）**；
  - 「上架久（≥2 年）+ 多家 FBA」仅说明公模概率高（不能免除 TRO“养肥再杀”、20 年期发明专利及欧盟不实审抢注风险）；
  - 「上架久 + 仅 1～2 家 FBA 垄断」为**极高风险**；
  - 「上架 <1 年 + 仅 1～2 家独卖」高度疑似私模处于**专利审查盲区期（高风险）**；
  - 「上架 <1 年 + ≥4 家不同店铺同款/共用公模图（且排除角色 IP 擦边）」为**中低风险（新起量公模）**，仍须警惕 Pending 盲区与严禁搬运公模套图。

### 第 2 步：运行零 Key 并发脚本（必做）
调用本 Skill 目录下的 `scripts/ip_check.py`（macOS/Linux 用 `python3`，Windows 用 `py -3` 或 `python`；内置全维度并发、PPUBS 单飞会话复用、Google Patents 单飞探测熔断、美国外观 `S.kd.` 自动兜底、宽召回补检与美国版权局空壳记录清洗）：

```bash
# 单品全维度并发初筛（前台六件套 + 同义词去重外观专利 + 发明专利 + 持有人反查 + 疑似隐藏 IP 版权/全类目商标 + 尼斯分类过滤）
python3 "<skill-dir>/scripts/ip_check.py" scan \
  --product "squirrel coaster" \
  --aliases "crochet coaster,animal coaster,cup mat" \
  --suspected-ip "Scrat,Ice Age" \
  --country US \
  --ic 21 \
  --listing-age-months 3 \
  --fba-sellers 11 \
  --ppubs-first \
  --listing "Crochet Squirrel Coaster, 3D Handmade Animal Cup Mat" \
  --format markdown

# 批量选品排雷（传入逗号分隔词、CSV 或每行一个产品的 TXT，自动按 HIGH/MEDIUM/LOW 排序输出总表）
python3 "<skill-dir>/scripts/ip_check.py" batch \
  --products "magnetic phone stand,garlic press,dog paw cleaner" \
  --country US \
  --format markdown
```

- **异常兜底与外观盲区规则**：
  - 美站频繁遇到 Google Patents 503 时，可直接传 `--ppubs-first` 直连官方 USPTO PPUBS（不传时脚本也会做单飞探测后自动熔断切换至 PPUBS `S.kd.` 外观 / `NOT S.kd.` 实用，标题 0 命中自动宽召回）；
  - 若排查非美站点（`EP/DE/GB/JP`）或双源均受限导致外观专利为空，**AI 应主动用公开网页检索补跑 1 次 `site:patents.google.com ("<product>" OR "<alias>") design patent`**；
  - **造型/工艺品外观文本盲区**：动物、玩偶、杯垫、摆件等外观专利标题常极度抽象（仅写 `Coaster`、`Toy`、`Figurine`），文本检索 0 命中**绝不等于无外观专利**，必须提示结合 WIPO / EUIPO / Google Lens 以图搜外观复核。

按需也可单独调用子命令（全部支持 `--format markdown` 或 `--format json`）：
- `trademark`：单查商标词（`--term`，支持标点展开与 Dead 回退）、查持有人名下商标（`--owner`，自动兼容人名正反序）、按 `--ic` 过滤尼斯分类，或批量扫 Listing 风险词（`--listing`）。
- `patent`：查外观专利（`--type DESIGN`）、发明/实用专利（`--type PATENT`）或按持有人反查（`--assignee`）；`--query` 与 `--product` 互为别名，支持 `--ppubs-first`。
- `copyright`：查美国版权局公开登记记录（自动过滤空壳旧期刊记录，按相关度与 `VA`/`PA` 视觉视听优先排序）。

### 第 3 步：分层检索 TRO 实锤库、联邦卷宗与卖家论坛（推荐）
避免只用宽泛词搜出大量知产科普软文；遇到 `Generic` 去敏款时，**务必把第 1 步看图识别出的原 IP 名带进检索式**，按以下三层定向核查：
1. **中文 TRO 案件实锤库**：
   - `site:sellerdefense.cn OR site:maijiazhichi.com OR site:saibeiip.com "<产品/IP中文或英文名>" TRO`
2. **美国联邦法院 Schedule A 卷宗**：
   - `site:dockets.justia.com OR site:courtlistener.com "Schedule A" "<IP/品牌/核心产品词>"`
3. **跨境卖家论坛与社区讨论**：
   - `site:wearesellers.com "<中文产品/IP名>" 侵权 OR 专利 OR TRO`
   - `site:reddit.com/r/AmazonSeller OR site:reddit.com/r/FulfillmentByAmazon "<English product/IP>" infringement OR TRO OR copyright`

输出时**必须明确区分两类事实**：
- **已公开实锤发案**：明确列出案号（如 `26-cv-xxxx`）、原告/代理律所（GBC / Keith / David / HSP 等）及来源链接；
- **暂未见公开案号但属高危潜伏期**：如实说明公开库暂未检出专属案号，但结合新片窗口期/文案去敏现状解释“卖的人多 ≠ 安全”，禁止把“没查到 TRO 案号”直接写成“无侵权风险”。

### 第 4 步：输出结构化风险初筛报告
结合脚本返回结果、主图视觉判断与分层预警，按以下结构精炼呈现：
1. **综合风险初判**：高 / 中 / 低风险（综合外观专利密度、疑似隐藏 IP 视觉特征、有效商标冲突、版权记录、TRO 实况），给出明确操作建议（可直接推 / 建议去 IP 改款 / 建议放弃或做专业检索）。
2. **视觉 IP 与版权/TRO 实况**：若命中影视/动漫/游戏角色衍生风险，拆解具体视觉特征与美国版权 `VA`/`PA` 登记，并明确区分“已实锤发案”与“未见案号的高危窗口期”。
3. **外观与发明专利命中清单**：列出关键 `USD` 外观专利号、持有人、申请/授权日及官方详情/大图/PDF 链接（2001 年起美国外观专利 Google Patents 链接后缀须为 `S1` 才可直达高清图，脚本默认 4 并发 + 429/503 熔断为展示的**每一条**外观专利抓图，极新专利图床 403 或触发限流时自动回退为 USPTO 官方免登录 PDF 直链）；**当脚本返回了 `thumbnail_url` / `image_url` 时，在最终回复的专利表格中紧挨着专利号放上可点开放大的清晰小图（`[![专利号](thumbnail_url)](image_url)`，展示每条有图专利，极少数无图专利放 `[官方PDF看图]`）**；查中国外观专利 `CN...S` 缺图时提醒用户改用国知局专利检索系统或佰腾网查看六视图；造型类 0 命中时注明“抽象标题盲区”。
4. **商标词排雷表**：区分 Listing 词标与疑似关联 IP 全类目商标，提示需替换或严禁埋入后台 ST 的高危词。
5. **下一步免费人工复核入口**：保留脚本生成的 WIPO / EUIPO 以图搜图 / USPTO / Justia 联邦卷宗 / SellerDefense / Google Lens 直达链接，以及微信搜一搜预警关键词与问厂核实清单（详参考 [references/checklists-and-links.md](references/checklists-and-links.md)）。
