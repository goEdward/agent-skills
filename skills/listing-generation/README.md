# listing-generation

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/listing-generation`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `listing-generation`，严禁覆盖本地隐私配置”即可。

Amazon 美国站（US）与德国站（DE）Listing 生成与确定性校验 Skill（符合 2026-07-27 新标题与商品亮点规则），一份源码同时适配 **Antigravity / Codex / Claude Code** 及 **macOS / Windows**。

## 触发方式

严格手动触发，仅在明确调用时运行：
- Antigravity / Claude Code：`/listing-generation` 或点名使用 `listing-generation` skill
- Codex：`$listing-generation` 或点名使用 `listing-generation` skill

## 1.3.0 关键词选取

- 直接贴词或附一份、多份卖家精灵反查表即可。手选词优先评估，大批未标注词先筛选。可混合输入，无需自行合表或分级。
- “重点考虑”允许自然取舍。“必须完整埋入”或“必须放在标题”才强制校验。只生成标题和亮点时最多指定两个必用词。
- 结合商品匹配度、购买意图和可用的成交数据，保留低覆盖高转化词的机会。报告区分完整、变体、拆分和未覆盖。市场购买率不代表本品转化率。

## 1.2.1 变更

逐条复核竞品品牌和疑似专名，再选关键词。按完整名称排除常见拼写变体，保留组合词中可独立使用的普通词。罕见词需结合商品语义判断，筛查结果不能证明商标注册状态。

## 1.2.0 变更

- 竞品共识逐条核对原文，拦截重复样本。标题、亮点与各条五点分别检查连续照搬。
- 已确认的高风险声明按双语原文限定范围。新增常见颜色、否定词、数量与尺寸顺序检查，仍需复核语义与部件归属。
- 双语原样引用可用 `verbatim_locations`，包装数量可用 `count_field` 关联目标事实。优先词只在标题或亮点使用时，应明确限定位置。

## 1.1.0 变更

- 新稿按商品购买动机安排标题、亮点与前两点。竞品按相关性分级，跨字段发现候选词，原始五点单独计频。
- 新稿使用 `traceable: true`，为每项声明记录来源。场景和垂长推算单列，未核实的性能、护理、包装和测量方法不写入。脚本核对特定词和数值，语义与图片仍需逐项复核。
- 精简确认区，保留完整审计和同一商品的编号历史。旧版调用可继续读取旧输入结构，固定提示已更新，重新校验旧稿前需要同步修改对应译文。
- 触发回归示例为“使用 listing-generation 按两款竞品写美国站文案”。普通请求“看看这段英文是否自然”不应自动启动。共享规则适用于各客户端和平台。

## 双语校验与确认

关键词变体应在输入的关键词候选或优先词中指定。原始证据、包装清单、待确认项和中英文各字段会一起检查。删除事实要同步删除译文，双语修改可写成 `A修改：A2 = Blue || 蓝色`。B 组启用仅填写已核实的完整编号。

## 依赖与校验

- 常规生成、校验及 CSV 处理仅依赖 Python 3 标准库。直接读取 XLSX 可选用 `openpyxl` 或用表格工具转换为 CSV，支持 macOS/Linux（`python3`）和 Windows（`py -3 -X utf8`）。
- 隐私状态：**无本地私有配置或业务数据依赖**。
- Windows PowerShell 自检：`py -3 -B -X utf8 "<SKILL_DIR>\scripts\selftest.py"`。启动器缺失时按 [运行时说明](references/script_runtime.md) 探测。将占位符替换为实际挂载目录的绝对路径。
- macOS/Linux 自检：
  ```bash
  python3 -B -X utf8 "<SKILL_DIR>/scripts/selftest.py"
  ```

## 可选的商品卡协作

“$listing-generation 参考这张 Notion 卡片写美国站文案，先给我看。” 选定版本后可说“把这一版写入刚才那张卡片”。 搭配 bookmarks-to-notion 的共享脚本，默认只读。未指定卡片时保持原有独立输入方式。
