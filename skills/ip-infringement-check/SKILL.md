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

## 单项请求先分流

“只查商标”“这个词注册商标了吗”等明确商标问题只做商标查询。先确认目标市场和词或持有人。美国用 `scripts/ip_check.py trademark` 配 `--term`、`--owner` 或 `--listing`，已知分类可加 `--ic`，需核特定商品词可加 `--goods`（如 `--goods balloon`），只想看精确词标可加 `--exact-only`。若产品为多组件/套装（如裙子 + 蝴蝶结 + 气球，或摆件服饰），应同时核查**主体、配件与易混淆语境类目**，不要只看单一组件类目；询问“印在产品上的通用词能不能卖”时，同时区分**装饰性使用 vs 品牌使用**与**电商平台自动扫词/OCR 误伤**，并单独提醒 `NOTICE OF ALLOWANCE`（已核准待下证）记录。其他市场核对对应官方注册库，不用美国结果外推。仅给相关记录、注册状态、类别与商品范围、来源和未覆盖项。明确本次仅查商标，未命中不能视作无风险。至此结束，不执行 scan、专利图、版权、TRO 或全报告检查。要求产品综合排查或多项并查时按指定范围继续。

## 最终回复要求（完整排查）

商品截图、链接或品名配“侵权吗”“能做吗”等短问，默认按第 4 步完整交付。可精简分析，必须保留逐条可点击的外观图、独立商标表和检索盲区。用户明确要求简版、只查某一项或指定其他格式时按其范围交付。仅翻译商品标题、分析销量等任务跳过本技能。

优先用 `scan --format markdown` 取得候选图源和商标表，按第 4 步核图并生成可见预览。使用 JSON 时按同一模板渲染。多款逐款对应，`batch` 只做排序，完整报告对各款再跑 `scan`。只有明确要求省图时才关闭预览。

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
- `trademark`：单查商标词（`--term`，支持标点展开、默认拉取完整样本避免漏检精确词标与 Dead 回退）、按商品描述词过滤（`--goods`，如 `balloon`）、仅输出精确词标（`--exact-only`）、查持有人名下商标（`--owner`，自动兼容人名正反序）、按 `--ic` 过滤尼斯分类，或批量扫 Listing 风险词（`--listing`）。`--format markdown` 单查时会自动展开精确词标/匹配记录明细表（含申请/注册日、多类完整商品范围与 NOA 状态提醒）。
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
按以下顺序填写，替换占位内容，实际输出图片时去掉示例两侧的反引号。无记录时写明检索范围和结果，查询失败、未查、未检出分开说明。

#### 综合判断 · 目标市场与日期

逐款写风险等级、决定性证据、未核实项和上架建议。区分品牌款相似、权利命中和具体侵权判断。

#### 视觉 IP、版权与 TRO

列出可辨识的造型特征、关联 IP、相关版权登记（优先 VA/PA）和图片授权情况。已发案列案号、原告、律所和来源。未见公开案号时披露检索缺口。

#### 专利对照

| 专利号 | 图纸 | 产品与标题 | 持有人 | 申请日 / 授权或公开日 | 详情 / PDF | 比对结论 |
| --- | --- | --- | --- | --- | --- | --- |
| 编号 | 打开图纸（独立文字链接） | 对应款与名称 | 完整名称 | 日期 | 官方登记页或 PDF | 相同点、差异或待核图 |

- 每条外观（含持有人反查）按登记号核图。默认在表格外用客户端支持的附件或本地图片语法展示带编号的预览，可合成逐图标号的对照页。表内另留独立文字链接到图纸及官方登记页或 PDF，避免预览失败时失去入口。
- 网页能看图不代表聊天能加载远程缩略图。优先使用工具已提供的图片、允许展示的公开图纸区域截图或官方 PDF 图页渲染。优先选立体图，排除封面文字、占位图和遮挡。仅有远程地址时，按客户端展示权限使用预览工具或文字链接，禁止绕过访问或展示限制。
- 本地交付时按编号保存到用户工作区的独立结果目录，使用可点击的绝对路径，勿引用临时缓存或写入技能仓库。逐一打开核对编号与内容。无法提供预览时说明原因，给出官方 PDF 或登记页看图位置；未看到图纸标明待核图。中国外观缺图引导至国知局或佰腾查六视图。
- 发明专利列独立权利要求的必要特征与实物对应关系。造型类零命中提示抽象标题漏检。仅有申请时标明公开日，避免写成已授权。

#### 商标排雷

| 词及来源（Listing / 关联 IP） | 地区、类别与商品 | 持有人、状态与记录链接 | 标题 / 包装 / 后台 ST 建议 |
| --- | --- | --- | --- |
| 检索词 | 实际覆盖范围 | 区分申请与注册 | 描述性使用、替换或避开 |

#### 复核与盲区

保留脚本生成的 WIPO、EUIPO、USPTO、Justia、SellerDefense、Google Lens 直达链接及微信预警关键词。按[复核清单](references/checklists-and-links.md)列问厂事项。注明未公开申请的审查盲区、密封案件及脚本不含付费全球外观图搜。

#### 发送前自检（内部执行）

1. 逐号检查产品归属、持有人、日期、预览与独立文字入口。用户反馈破图时，直接补发对应编号的已核预览及备用入口，不重复粘贴失效图链。
2. 检查商标表、版权与 TRO 依据、复核入口及盲区。逐款确认判断有证据，补齐缺项后发送。
