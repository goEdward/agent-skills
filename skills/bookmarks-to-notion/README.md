# bookmarks-to-notion

将**浏览器书签**、**未收藏的已打开标签页**或**直接发送的链接**中的电商选品整理、同款归并，按规范格式同步到 Notion 选品数据库（对本地浏览器纯只读，不修改书签文件）。

## 核心能力

- **前置 Notion 检测**：执行前先验证 Notion 插件/MCP 是否已安装并登录，未就绪时先提示安装登录。
- **三种灵活来源**：
  1. **浏览器书签文件夹**（Chrome / Edge / Chromium，只读 `Bookmarks` 文件）；
  2. **未收藏的已打开标签页**（macOS 原生只读列出窗口标签页并筛出亚马逊/1688 链接，不抢焦点、不改标签）；
  3. **直接发送的链接**（聊天粘贴一条或多条链接及备注即可处理）。
- **灵活存放位置**：每次可确认目标 Notion 数据库与状态分组（默认 `新品-待确认`）。
- **批内与增量历史查重**：同一链接的多个来源合并处理，保留不同批注。跨状态扫描目标 Notion 库全部卡片，并支持本机增量查重缓存（仓库外 `~/.config/agent-secrets/bookmarks-to-notion/sync-cache.json`），仅回读新增或编辑时间变化的卡片，避免重复扫描正文消耗大量上下文。已入库的链接列出对应卡片并跳过。
- **规范卡片格式与前台指标补齐**：商品高清主图作封面、中英文简短标题、沿用数据库默认模板、自动抓取亚马逊前台核心指标（售价、月销标签、评分评论数、重量及克重换算、尺寸、BSR、上架时间、类目）；原批注与前台参考空行隔开，多链接卡片在「备注」仅保留 1 条代表款指标，其余各链接指标附在对应链接之后。
- **按选品方向归并**：同一任务按适用对象、功能和用户区分的系列分组，颜色、配件、套装件数和各自评价通常留在同卡。明确要求单独跟进时拆卡。独立 1688 选品单列，配套供货跟随竞品。明确续做时可追加到本任务卡片，旧项目需要明确指定。
- **重点款置顶**：优先款的主图用作新卡封面，批注、前台参考和竞品链接排在前面。多个重点款仅在主体款式差异明显、值得独立选款时考虑拆卡，颜色或小配件变化通常合并。
- **受控并行与恢复（1.9.0）**：支持独立后台页时从 2 页开始，稳定后最多 3 页。遇亚马逊人机验证暂停该站，请用户在原页处理，其他独立工作继续。同任务保留进度，同库批量建卡，截图按规格和线路绑定。按阶段汇报实测时间。详见[批量执行](references/batch.md)。
- **先分组再定价**：默认每张卡选一款测算两条线路，分组变化时复用仍适用的结果。默认写入前展示确认表，配置了 `safe` 时按入口的条件执行。
- **FBA 定价和截图**：给新建或已有选品卡测算同站点的两条头程线路，将结果和各自的卖家精灵截图写到「定价」对应栏。缺采购成本时可按目标净利率反推每条线路的采购上限。德国卡航放在海运对应栏并标明线路。详见 [FBA 定价与截图](references/fba-pricing.md)。
- **补查商品规格**：卡片缺数据时回到原商品链接，核对选中的变体和销售包装件数，读取报价和详情规格。分别保留商品尺寸与包装尺寸。批量定价时照常处理资料齐全的卡片，缺项清单只列仍需补齐的输入。

## 可选本地默认配置（不入库）

在 `notion.marketplaceDatabases` 中按商品域名配置目标库。将示例的 `databaseId` 换成正式数据库 ID（不要填外层页面或视图 ID）。例如“把德国站和美国站链接存到 Notion”会分库查重，德国站缺配置时先询问。“只查德国站浏览历史”不触发同步。已有卡片单独定价保持原位置。

如需记住常用浏览器与默认 Notion 数据库，可复制 `templates/config.example.json` 到仓库外路径：

```text
~/.config/agent-secrets/bookmarks-to-notion/config.json
```

在已有配置中追加或合并 `pricing` 与 `workflow`。各站点的两条线路分别填 `cnyPerKg` 和 `label`，用 `targetNetMarginPercent` 设置缺采购成本时的目标净利率百分数。将 `enabled` 设为 `true` 后，链接入库默认启动测算。单次明确要求「这次不算利润」可跳过，也可在关闭默认测算时单次指定测算。真实费率只存本机。

可选免打扰策略（默认保守，按需在本地 `config.json` 开启）：
- `workflow.autoConfirm`: 默认 `"always_ask"`（每次写入前展示确认表）；设为 `"safe"` 时，在查重无缺口、明确新建无歧义、不改写旧卡且无极端价差的高置信度场景下自动直写，仅遇异常红线暂停确认。
- `pricing.fallbackToItemSpecs`: 默认 `"ask"`；设为 `"conservative"` 时，竞品页均缺 `Package` 字段但有 `Item` 尺寸/重量时，自动选同组偏重/完整的一组做保守试算并醒目标注假设，拿样实测后再复核。

## 脚本命令行用法

```bash
# 1. 列出本机 Chromium 系浏览器 Profile 与书签文件夹
python3 scripts/bookmarks_tool.py list-folders --browser chrome --profile "<配置目录名>"

# 2. 导出指定书签文件夹（自动清洗 Amazon / 1688 链接）
python3 scripts/bookmarks_tool.py export --browser chrome --profile "Profile 1" --folder "选品文件夹/准备上"

# 3. 读取未收藏的已打开标签页（仅 macOS 且已明确允许读取该浏览器所有配置的窗口时使用，无法限定 Profile 时请粘贴链接）
python3 scripts/bookmarks_tool.py list-tabs --browser chrome --all-profiles --only-products

# 4. 直接清洗用户发来的链接列表
python3 scripts/bookmarks_tool.py parse-urls "https://www.amazon.com/dp/B0EXAMPLE1?th=1" "https://detail.1688.com/offer/123456789012.html"

# 5. 本机增量查重缓存（对比 Notion 行元数据，仅返回需回读的变更卡片；写入核验后刷新缓存）
python3 scripts/bookmarks_tool.py cache-diff < rows.json
python3 scripts/bookmarks_tool.py cache-update < updated_cards.json

# 6. 同一目标库查重并生成归并候选。输入包含 incoming 和 existing 两个数组。
python3 scripts/bookmarks_tool.py check-links --plan < links.json

# 7. 批量算头程或采购上限，输入示例见 FBA 定价与截图。
python3 scripts/fba_pricing.py batch < quotes.json

# 8. 可选的并发调度模块离线测试（Node.js 22+，无需安装第三方包）
node --test scripts/batch.test.mjs
```

### 仅返回本批命中

给 cache-diff 的 JSON 增加与 check-links 相同的 incoming 数组。省略它或使用 --full 保留原全量输出。显式空数组不返回历史链接。数据库范围、变更页、已移除页和分页核验不变。回读全部 stale_pages 后，把回读链接和 cached_existing 合并交给 check-links。更新已有卡片或清理时，将本次 cache-diff 的 base_revision 原样放在 cache-update 请求顶层，冲突时重新查重和回读。缓存更新仍需使用整张卡的完整链接，不得拿筛选结果覆盖缓存。若返回 rebuild_required，保留原缓存并在新路径从完整卡片重建，禁止用部分读取结果覆盖。输入变化、短链解析完成或更换数据库后重新查重。

## 触发回归用例（参考）

| 示例请求 | 预期行为 |
| --- | --- |
| 把工作浏览器里「准备上」的书签整理同步到 Notion | 触发 `bookmarks-to-notion`，检 Notion 登录态，确认来源与 Notion 目标位置 |
| 把我浏览器现在打开的几个亚马逊选品标签页整理放到 Notion | 触发 `bookmarks-to-notion`（标签页模式） |
| 这几个亚马逊链接放到 Notion，放一起就行 | 触发 `bookmarks-to-notion`，合为一张卡。默认定价已开启时按代表规格测算，缺资料时列明缺项和截图状态 |
| 这几个亚马逊链接放到 Notion，这次只存链接 | 触发 `bookmarks-to-notion`，本次跳过定价 |
| 再把这批书签同步到 Notion，有的我已经移到其他状态了 | 触发 `bookmarks-to-notion`，跨状态核对旧卡链接，列出已同步的链接，只处理剩余项 |
| 接着整理刚才那批选品，这几条同类链接放一起 | 按用户指定范围合并，单条评价跟随链接，符合条件的本任务卡片可列为追加候选 |
| 这批推车配件书签整理到 Notion，优先观望的也记下来 | 同系列同用途按组建卡，保留单条评价，核对适配范围 |
| 把这批推车防雨罩存到 Notion，重点看两款 | 优先款置顶，同版不同颜色合并，罩体结构明显不同可分卡 |
| 刚才同步 Notion 的商品验证好了，继续剩下的 | 核对原页与进度，单页恢复，已核实内容按需复用 |
| 只问亚马逊为什么弹验证，不整理选品 | 不触发 `bookmarks-to-notion` |
| 只比较这两款防雨罩的样式，不用存到 Notion | 不触发 `bookmarks-to-notion` |
| 这是另一批新选品，沿用原来的数据库 | 精确查重后按本任务归并新建，跳过历史卡片的同款查找 |
| 这几条和以前做过的选品一起整理，找到对应旧卡再追加 | 在明确授权的范围内查找旧卡，核对同款并展示拟追加目标 |
| 从 Notion 新品找一款，按海运和空运算利润，把截图放进定价栏。缺采购价时按目标净利率反推 | 触发 `bookmarks-to-notion`（已有卡片定价），预览两条线路的采购上限与目标栏 |
| 给这批 Notion 新品算 FBA，尺寸去原链接的商品规格里查 | 核对变体与销售包装件数。存在包装字段时用包装数据。只找到产品展开尺寸时保留它并具体标明缺少的包装数据，继续处理其他可算的卡片 |
| 帮我查一下我上周在浏览器里看过的一篇技术文章 | 不触发 `bookmarks-to-notion`（应交由 `web-access` 查历史） |
| 帮我把这份会议纪要整理成 Notion 文档 | 不触发 `bookmarks-to-notion`（应交由通用 Notion 技能） |
| 只用卖家精灵算一下这个商品的利润，不用同步到 Notion | 不触发 `bookmarks-to-notion` |

## 商品卡文案协作

[共享协议](references/listing-card.md)与 `scripts/listing_card.py` 提供独立的栏目提取、局部变更计划、回读校验和本机 ST 变更检测。无需额外服务。仅在授权后用 Notion 连接器写入。选品建卡不会自动启动其他技能。
