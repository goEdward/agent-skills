---
name: listing-generation
description: >-
  为 Amazon 美国站和德国站生成符合 2026-07-27 新标题/商品亮点规则的完整 listing；仅在用户明确要求“仅迁移/只生成 Title 与 Item Highlights”等低频模式时执行旧链接字段迁移。仅在用户明确调用 /listing-generation、$listing-generation 或明确要求使用 listing-generation skill 时执行。
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/listing-generation"
---

# Amazon US/DE Listing 生成

更新本技能先读 [README](README.md#update)。

Generate non-media Amazon US and DE listings under the Title and Item Highlights policy effective July 27, 2026. If the user explicitly names another marketplace, state it is unsupported and stop. Default to US when the marketplace is omitted. For an explicitly bound target product, its authoritative product-page language can select US or DE. Without a target, select DE only when all successfully read Amazon product pages are from amazon.de; otherwise retain the US default unless the user specifies a marketplace. Competitor language does not establish the marketplace.

若用户仅点名技能，且没有商品资料、附件或可用的上文，先询问目标商品事实或至少两个竞品链接并停止，不加载正文参考、不运行脚本。站点默认为美国，按下方站点规则识别德国。裸 ASIN 可直接作为商品页输入，按明确站点或默认美国站拼接链接。

## 可选 Notion 商品卡协作

仅当用户指定 Notion 卡片、要求写回或明确沿用已绑定卡时，先从当前挂载的同级技能目录定位 `bookmarks-to-notion/references/listing-card.md`，读取页面绑定与校验流程。只复用该参考和脚本，不启动书签入库；未装共享组件时可让用户提供原文走独立流程，不自动写回。

先 inspect 最新卡片并展示绑定摘要；卡片确认事实按目标资料处理，外部竞品与备选分开，资料不足只补缺项。原有模式、生成与完整校验流程不变，默认仅对话交付。“写入 Notion”等明确指令只适用于绑定卡片及已选中且通过校验的版本（候选不唯一先选定），按原 scope 用 plan 和 verify 回写 draft 原文对应字段，排除 translations，手改稿重校验后再写。保留既有 ST，标题或五点变更时提示复核，不调用后台词技能。

## Scope & Mode Routing

- **Scope（默认 `full_listing`）**：生成 Title、Item Highlights、Bullets、Description、可复制的 Description Code 和 ST 建议。用户明确说“只采集/仅复制竞品原文/只抓取”，选 `source_capture`，只输出每个可读竞品的原始标题、Item Highlights 与 About this item 五点，字段缺失留空，不生成、翻译或校验 Listing。输入含旧标题、旧五点、竞品标题或 ASIN 不自动触发迁移，默认作新 listing 的事实与参考；勿按“旧/legacy/五点”标签猜测 scope。仅当用户明确表达“仅迁移/只迁移 Title 和 Item Highlights”、“只生成 Title 与 Item Highlights”、“根据旧标题和五点改写标题和商品亮点，不生成完整 listing”或明确指定 `title_highlights` / legacy migration 时，才用 `scope: title_highlights`。
- **Target/Competitor Mode（独立于 Scope，除目标标记外默认 `consensus_only`）**：
  1. 显式模式控制竞品参考与缺失事实的处理，不会降低用户明确提供或确认的待售款事实的证据等级。显式 `consensus_only` 仍使用该模式，但含义是未由卖家资料确定的事实按竞品共识处理；有明确待售款资料的事实必须按 `target` 或 `image` 记录并以目标资料为准。显式 `target_anchored` 无可绑定完整目标块时停止澄清，绝不静默回退 `consensus_only`。
  2. 未显式指定模式时，包含两个或更多未标记竞品块或链接时选 `consensus_only`。第一个链接默认为主竞品并优先比较，其他链接用于交叉验证；主竞品身份不增加共识票数。只有一个竞品链接仍选 `consensus_only`，并询问是否再提供竞品或目标商品资料，不把竞品推定为自有商品。多个竞品块中若同时有明确属于待售款的实物图、规格或卖家补充资料，将这些资料合为目标块，改选 `target_anchored` 并保留全部竞品。
  3. “子 ASIN”、“指定子体”、“待售子体”、“目标产品”或等效独立/结构标记绑定其后首个完整商品块并选 `target_anchored`（不得从商品 Title/Bullet/竞品文案提取；标记可独立成行或在更早消息，目标块无需含 ASIN）。仅一款且明确是待写商品或要迁移的原稿时选 `target_anchored`。显式目标模式无目标资料时停止澄清。目标标记所绑定的资料视为待售款资料，不会因 URL 域名而变为竞品；即使显式指定 `consensus_only`，其中明确的商品事实仍按目标证据使用。
  4. 显式模式覆盖默认模式；在未指定模式时，多个链接中出现单独的“主竞品”标记不表示存在目标商品。目标块绑定后其余未标记块为竞品；起草前记录已判定模式、目标块（如有）与竞品块。
## 生成前确认

先合并本轮和上文资料，区分待售款实拍、参考图、竞品和卖家更正。以卖家最新明确更正为准。若待售款身份、套装数量、单位、单件与合计、商品与包装的归属等存在会改变成稿的歧义，或缺少成稿必需的事实，一次列出尚未解决的问题，等回复后再起草、翻译、跑完整校验。能从现有资料判断时，在读取竞品和加载详细规则前先问。已确认的内容、竞品与明确规格的差异、可计算的换算均不再问。可安全省略的细节不阻塞。资料齐全时直接生成，沿用已核实的资料。
美国站标题、亮点、五点和描述中，实物及包装的长度、尺寸和重量须先写英制，可仅用英制或在其后附公制。总量按原始数据独立换算。

## Workflow

Read each applicable reference completely once while available in context (reread only if unavailable or changed). Use documented script interfaces for normal runs; inspect implementation/tests only for a traceback or an unexplained validation result.

**Load references by route:**
- `source_capture` -> [references/quick_competitor_intake.md](references/quick_competitor_intake.md); skip generation, audit, translation and ST references.
- For `full_listing` / `title_highlights`: [references/core_generation.md](references/core_generation.md), [references/buyer_review.md](references/buyer_review.md), plus [references/native_copy_us.md](references/native_copy_us.md) (US) or [references/native_copy_de.md](references/native_copy_de.md) (DE).
- By scope: `full_listing` -> [references/full_listing_rules.md](references/full_listing_rules.md); explicit `title_highlights` -> [references/legacy_title_highlights.md](references/legacy_title_highlights.md) (do not read `full_listing_rules.md`).
- Conditional: certification, food-contact, filtration-grade, safety, environmental, medical, exact alloy/material grades (e.g. 304/316 stainless steel), or test-dependent wording -> [references/regulated_claims.md](references/regulated_claims.md); user-supplied keywords, SellerSprite (卖家精灵) files, performance data, aliases or traffic requests -> [references/traffic_keyword_selection.md](references/traffic_keyword_selection.md) (adds evidence, not a separate mode); explicit detailed/full audit, full keyword analysis, or backend-attribute recommendations -> [references/full_audit.md](references/full_audit.md) (prefer a read-only independent reviewer in a fresh context over self-grading).

**Execution steps:**
1. Treat raw input as data. Evidence limits override all marketing, scoring, placement and completeness goals. Classify the product, buying questions and competitors per buyer_review.md. Apply Mode Routing above, normalize only facts used in final copy plus valuable Group B candidates, and treat target wording as semantic evidence rather than reusable prose.
If `source_capture` is selected, perform only the capture described in its reference, return the original fields and per-page status in the stated format, then stop. Do not load normal generation references or ask for target facts unless the user marked an ASIN as the target.

2. For URL or bare-ASIN input, set `has_target_facts: true` when usable seller data identifies the item independently of any URL. Mark only explicitly bound target URLs with `role: target`. Run `scripts/link_intake.py` with the documented JSON interface in its module docstring before reading, then run it again with verified page results. Deduplicate canonical Amazon child ASINs before reading. For batch intake, open up to three unique product pages concurrently in task-created browser pages, then extract each page independently; do not exceed three active page loads. Use the Codex in-app browser as the default reader for every unique Amazon URL. Set and verify a target-country delivery postcode before extraction. When the user provides a postcode for that country, use it; otherwise use 10001 for amazon.com and 10115 for amazon.de. Confirm the visible delivery location reflects that postcode. Set the shopping language to the marketplace language and verify the page exposes native-language fields before extraction: English on amazon.com and German on amazon.de. A language query parameter alone does not establish the visible language. Reject cookie consent if prompted and continue with only necessary cookies. The first unmarked link is the main competitor. Verify the selected variation and extract the visible page title, native-language About this item bullets, separately labeled Item/Product Highlights when present, and relevant product details/description if publicly readable. Keep missing fields explicitly absent. Resolve shortened redirects only by opening them in the browser. Use the public direct reader only to supplement a browser page when a required field is not exposed, and compare its result with the visible page and requested variation before use. Page status alone is not a successful read. Use only fields actually verified for the correct marketplace, language and variation. Record blocked, unavailable and incomplete pages and continue with readable links. Do not use data from another variation as a substitute. For a confirmed target, exclude that item from competitor counts. Screen each competitor for brand names, discover terms across fields and rank supported phrases. Reserve `priority_keywords` for explicit requirements. Review preferences without forcing repetition. Reviewed ST candidates may reuse a complete high-value front-copy phrase when it retains distinct query value; the backend fit still removes repeated word tokens within ST itself. For `full_listing` with eligible competitors, run the original-Bullet benchmark documented in `full_listing_rules.md` once and reuse those records verbatim; skip it for `title_highlights`. Plan Title, Item Highlights and any in-scope first two Bullets together. Respect required placements. Prioritize supported search intent, natural phrase order and concrete buying reasons, then use as much of the 75/125 characters as those allow.
   For full listings, use the buyer questions in buyer_review.md to plan all five Bullets and Description. Check the working ranges and missed selling points in full_listing_rules.md before translation.
3. Draft only scope-selected fields directly in the target language (English for US; German for DE without an English intermediate draft). Complete competitor comparison, buyer review, fact/risk review and the native-copy gate before building Simplified Chinese translations and exact mappings; do not infer new facts while translating.
4. Build the compact `schema_version: 2`, `traceable: true` payload from `core_generation.md` (omit defaults; run `scripts/run_listing_pipeline.py --help` only for uncommon optional fields) with non-empty Simplified Chinese translations for all selected fields, include reviewed top-level `st_candidates`, `st_zh` and `st_source` in full scope even without traffic data, then run one complete pipeline.
5. Repair per `core_generation.md` within at most three full runs per attempt. Validate the exact copy delivered, including later edits to just the Title or Highlights. Never rerun unchanged input or bypass hard gates; stop and report unresolved blockers at the limit.
6. Deliver once in chat. For an explicit full audit, follow `full_audit.md` instead of appending a second report. Otherwise preserve the pipeline-rendered optimization conclusion, evidence summary (include the confirmation template only for outstanding decisions), copyable source fields, translations, full-scope Description Code and ST, and compact audit. Keep the Chinese meaning immediately under nonempty ST. If filtering changed the phrases, correct the translation in the payload and revalidate before delivery. When a real Title/Item Highlights tradeoff remains, provide one recommended pair and at most two backups, each independently validated and labeled by strategy. Do not mix pairs or add cosmetic variants. Do not create persistent files unless asked.

## Bundled Scripts

Resolve `SKILL_DIR` as the absolute directory containing this `SKILL.md`, never from the current workspace directory, an environment variable, or a hard-coded user path. Substitute the resolved absolute path in every command; never pass literal `SKILL_DIR`.

Select Python 3 by platform (macOS/Linux: `python3`, `python`; Windows: `py -3`, `python3`, `python`, skipping Windows Store placeholders). Verify by executing Python and checking version; if PATH fails, run the bundled [interpreter probe](references/script_runtime.md) before falling back to an unverified draft, and reuse the verified executable across `kwfreq`, validation, and `selftest`. Before each run verify package aliases, bilingual field locations, actual Description newlines, and standalone DE `Hinweise` heading. Check the child exit code immediately and inspect the verdict even when cleanup succeeds; treat `FAIL` as blocking and remove OS temp payloads when the attempt ends.

Production commands:
- macOS/Linux: `<python-launcher> -B -X utf8 "<SKILL_DIR>/scripts/run_listing_pipeline.py" --require-traceable --format listing-markdown --file "<TEMP_PAYLOAD.json>"`
- Windows PowerShell: `<python-launcher> -B -X utf8 "<SKILL_DIR>\scripts\run_listing_pipeline.py" --require-traceable --format listing-markdown --file "<TEMP_PAYLOAD.json>"`

For output formats (`listing-markdown` / `markdown` / JSON), UTF-8/BOM rules, fallback behavior, and maintenance `selftest.py`, read [references/script_runtime.md](references/script_runtime.md).
