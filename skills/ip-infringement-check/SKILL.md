---
name: ip-infringement-check
description: Zero-cost, zero-API-key IP infringement pre-screening for e-commerce/Amazon products (Design & Utility patents via Google Patents, live US trademarks via keyless USPTO Trademark Search, US copyright registrations, TRO/community warning search, and official image-search links). Trigger when the user asks to check if a product, brand, listing, or keyword has patent/trademark/copyright/TRO infringement risk, or invokes /ip-infringement-check or $ip-infringement-check.
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/ip-infringement-check"
---

# ip-infringement-check（零成本·零接入产品侵权快速排查）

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
- `--brand` / `--assignee`：可选，用户拟用品牌名或头部竞品的品牌名/公司主体名（**反查持有人往往比盲搜产品词准得多**）。
- `--listing` / `--keywords`：可选，用户提供的标题/五点文本或疑似高危词（自动提取并批量并发检测 USPTO 有效商标）。
- **直接丢亚马逊链接/ASIN 时**：优先帮用户提取标题、品牌、`Date First Available`（并提醒核对最早图评防僵尸贴皮）及同款 FBA 卖家数，自动填入对应参数。
- **前台辅助信号（强烈推荐一起传入）**：
  - `--listing-age-months`：亚马逊同款最早真实在售月数（若疑似老链接换款/合并僵尸，传 `--zombie-suspected`）。
  - `--fba-sellers`：同款不同品牌稳定在售 FBA 卖家数量。
  - **交叉原则**：「上架久（≥2 年）+ 多家 FBA」仅说明公模概率高（不能免除 TRO“养肥再杀”、20 年期发明专利及欧盟不实审抢注风险）；「上架久 + 仅 1～2 家 FBA 垄断」为**极高风险**；「上架 <1 年 + 造型新颖」处于**专利审查盲区期**。

### 第 2 步：运行零 Key 并发脚本（必做）
调用本 Skill 目录下的 `scripts/ip_check.py`（macOS/Linux 用 `python3`，Windows 用 `py -3` 或 `python`；内置全维度并发、PPUBS 会话复用与 Google 503 自动熔断）：

```bash
# 单品全维度并发初筛（前台信号 + 同义词去重外观专利 + 发明专利 + USPTO Live 商标 + 美国版权 + 官方直达链接）
python3 "<skill-dir>/scripts/ip_check.py" scan \
  --product "magnetic phone stand" \
  --aliases "mobile device holder,cell phone bracket" \
  --country US \
  --brand "MagSafe" \
  --assignee "Anker" \
  --listing-age-months 30 \
  --fba-sellers 2 \
  --listing "MagSafe Compatible Magnetic Phone Stand for iPhone" \
  --format markdown

# 批量选品排雷（传入逗号分隔词、CSV 或每行一个产品的 TXT，自动按 HIGH/MEDIUM/LOW 排序输出总表）
python3 "<skill-dir>/scripts/ip_check.py" batch \
  --products "magnetic phone stand,garlic press,dog paw cleaner" \
  --country US \
  --format markdown
```

按需也可单独调用子命令：
- `trademark`：单查商标词（`--term`）、查持有人名下商标（`--owner`）或批量扫 Listing 风险词（`--listing`）。
- `patent`：查外观专利（`--type DESIGN`）、发明/实用专利（`--type PATENT`）或按持有人反查（`--assignee`）。
- `copyright`：查美国版权局公开登记记录（区分 `VA` 视觉艺术与 `TX` 文字作品）。

### 第 3 步：补做公开全网 TRO / 维权预警检索（推荐）
用联网搜索工具对产品中英文名快速搜 1～2 次公开维权/TRO 记录，例如：
- `"<product>" patent OR TRO OR infringement amazon`
- `<中文产品名> 专利 侵权 OR TRO`

如命中已知律所维权（GBC / Keith / David / HSP 等）或明确专利号，直接纳入风险结论并附来源链接。

### 第 4 步：输出结构化风险初筛报告
结合脚本返回结果与联网预警，按以下结构精炼呈现：
1. **综合风险初判**：高 / 中 / 低风险（基于已检出的外观专利密度、有效商标冲突、版权记录、TRO 预警），给出明确操作建议（可直接推 / 建议改款 / 建议换品或做专业检索）。
2. **外观与发明专利命中清单**：列出关键 `USD` 外观专利号、持有人、申请/授权日，并直接给出**官方详情页 + 外观缩略图链接**方便用户肉眼比对。
3. **商标词排雷表**：标注 Listing 或拟用词中命中的 USPTO `Live` 商标、尼斯分类与持有人，提示需替换或规避的词。
4. **版权与 TRO 预警**：列出命中的版权登记（重点标 `VA` 视觉艺术）及公开 TRO 线索。
5. **下一步免费人工复核入口**：保留脚本生成的 WIPO / EUIPO 以图搜图 / USPTO / Google Lens 直达链接，以及微信搜一搜预警关键词与问厂核实清单（详参考 [references/checklists-and-links.md](references/checklists-and-links.md)）。
