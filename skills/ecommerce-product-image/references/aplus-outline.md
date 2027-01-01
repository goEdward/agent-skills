# 高级 A+ 分镜参数

新套图按展示顺序在私有 `analysis/aplus-outline.json` 写数组，每屏一项。按[策划原则](aplus.md)先选问题和证据，脚本只检查格式和清单中的重复项，无法判断同义问题或识别实物款式。

```json
[
  {"question":"How much fits inside?", "takeaway":"Room for a notebook and pens", "evidence":"approved capacity photo", "visual":"Overhead view of the open bag with verified contents", "layout":"side-copy", "people":"none"}
]
```

- 必填 `question`、`takeaway`、`evidence`、`visual`、`layout`。问题和依据留在本地，结论和视觉说明进入提示词。多款图按出现次数逐个列出 `motifs`，有意重复用 `repeat_reason` 说明经核实的配对或数量关系。两者进入提示词，勿填私有路径。
- 新分镜由 Agent 根据购买问题和依据填写稳定的 `purpose_id`，见[跨版本返工](providers.md#跨版本返工)。不为此追问用户或补写历史账本。
- 先用原生文案或居中排布尝试保留大尺度商品和必要证据。针对裁切风险记录 `essential_bounds`，即 16:9 母图中包住商品关键部位、动作、数字和图内文字的最小矩形，按左、上、右、下写四个 0–1 坐标。图内文字另核对中央 60% 宽、55% 高的较窄区域。按两端最终尺寸核对阅读顺序与可读性，`mobile_readable` 填布尔值。它们是分镜判断，无法保证模型最终落点。
- 关键范围超出中央 70% 宽、68% 高或手机上读不清时，即使是场景图也分端。侧文、多栏、步骤、横向铺排（`side-copy`、`columns`、`steps`、`spread`）默认分端，只有明确范围在安全区内且可读性为真才共享。例如两件商品与原生标题分开呈现，主体范围 [0.2,0.2,0.8,0.8]，手机仍能看清两者差异，可以共享。旧版 `center`、`scene`、`closeup` 缺标记时沿用共享默认。
- 共用母图占一次，分端按桌面 21:9、手机 4:3 各一次独立构图。仅授权一次时，能保持信息和质量才重排为共享，否则报告缺口并保留设计，不越权、不强裁。
- 可选 `people` 为 `synthetic`、`real`、`none`、`illustration`、`unknown`。仅确认写实生成人物时填 synthetic，交付时提示核对站点披露项，未代勾选或改写文件元数据。

`aplus --estimate --outline` 只估新计划。先看 budget.blocked，有阻断时 gap 为空。否则 gap 为扣除预留后的次数缺口。按需项目不设固定上限，仍须核对实际授权。按[预算规则](providers.md#按需生成)处理。

按来源二选一建槽，普通制作使用 `aplus --outline`，复用定稿使用 `reuse --ref TOKEN --evidence "认可依据" --upload-to ORIGIN --aplus --outline`，逐屏按需用 `reuse --slots` 调整来源。单张共享直接指定 `aplus full` 或 `reuse … --aplus full`。无参数 `aplus` 建四个共享模块，不会自动分析版式。
