# amazon-seller-intel

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。不要只复制文件或用单项 `--only` 代替完整清单。

> **源仓库**：https://github.com/goEdward/agent-skills（路径 `skills/amazon-seller-intel`）  
> **AI 更新方式**：选中本 Skill 对 AI 说“按源仓库更新 `amazon-seller-intel`，严禁覆盖本地隐私配置”即可。

全站点跨境卖家与公司「滚雪球递归背调」Skill（从任意有限线索出发，尽可能挖全公司背景、持有品牌、多平台电商店铺、业务打法特点与 1688 货源词），一份源码同时适配 **Antigravity / Codex / Claude Code** 及 **macOS / Windows**。

## 1.5.1 按需背调

只查主体时止于法定名称核验。完整背调通过 web-access 的 `deep` 模式补查，按需查贸易记录、社媒、用工和评价。合并同源证据，按关联强度分级，无新增线索时结束分支。无需另配密钥。配合 web-access 3.5.0 可批查不同站点、按结果编号回读，旧版按线索单查。

触发示例「从这家店的卖家 ID 查关联公司和货源」。只核主体示例「仅核实这家店的法定名称」。不触发示例「卖家论坛都在讨论什么」。

## 核心能力

- **全站点支持**：自动识别全球亚马逊站点（US / CA / MX / UK / DE / FR / IT / ES / NL / SE / PL / BE / JP / AU / SG / AE / SA / IN / BR 等），映射标准 `marketplaceID` 与本土参考邮编。
- **高命中率路由与省 Token 预算**：内置高命中率站点优先级表（企查查精确门牌 / `trademarkia`·`justia`·`uspto.report` 搜索 / `wildberries`·`coupang` 品牌中转 / `oag.ca.gov`）、字段级紧凑 DOM 提取（砍掉 70% 导航页脚噪声）、企查查未登录节流与早停预算（单店 `≤2` 浏览器 + `≤4` 搜索）。
- **防风控取数流程**：浏览器层复用 `web-access` 路由，优先通过卖家主页点击进入店铺商品页，降低人机验证触发概率；遇 `I am human` / CAPTCHA 严禁绕过，如实报告已取范围；单轮取数完毕自动关闭新建标签页。
- **确定性体量估算**：通过 `scripts/seller_intel_helper.py` 按站点留评率区间估算年/月单量、GMV 区间与卖家分层，避免拍脑袋。
- **任意有限线索入口与两档路由（由店查企 + 由企查店）**：
  - 支持输入任意亚马逊站点卖家链接 / Seller ID、中国公司中英文名、统一社会信用代码、品牌名或单个 ASIN。
  - **轻量单店模式（默认）**：输入亚马逊卖家链接或 Seller ID，快速完成体量估算（含首页 `bought in past month` 月销徽章）、按线索核实关联、IP 风险评估与 1688 反查词。
  - **递归深挖 / 由企查店模式**：输入公司名/品牌名或发现多平台/多主体线索时，用**新旧注册地址 + 英文非标拼写 + 信用代码 + 强制公示平台（Wildberries / Coupang / 欧盟页）反向抓品牌词 + `uspto.report` 整企商标 + 加州 65 / TTAB 公告**滚雪球递归穿透全平台店铺（Amazon / AliExpress / Wildberries / Coupang / eBay / Walmart / SHEIN / 独立站等），并输出**可点击表 + 一键复制导出块**。
- **多跳交叉穿透（地址 + 品牌 + 商标 + 同楼 + 招聘）**：
  - 用卖家页精确门牌地址反查企查查，破解生僻字拼音企业名；
  - 抽取头部爆款 ASIN 实际挂牌 Brand 反查 USPTO/EUIPO 商标持有人，穿透“店铺主体与商标主体分离”的跨省双主体架构与多平台铺货（eBay / Walmart / SHEIN 等）；
  - 排查同门牌（一址多照）与同栋楼近邻弱线索；
  - 交叉核验企查查招聘栏与 BOSS 直聘在招信息，辅助判断团队分工，不直接推算人数。
- **IP 风险与 1688 供应链反查**：自动区分知名强 IP / 流行文化通用梗 / 组合商标词陷阱 / 局部外观擦边，并按固定规则输出去营销词后的 **1688 底层反查词与打样建议**。
- **单店 & 多店对比**：输入 1 个链接输出深度背调；输入 2 个及以上链接自动追加横向对比表与矩阵号关联度判断。

## 依赖与测试

- `scripts/seller_intel_helper.py` 仅使用 Python 3 标准库，支持 macOS/Linux（`python3`）与 Windows（`py -3` / `python`）。
- 浏览器访问与联网核验复用已安装的 `web-access` Skill。
- 隐私状态：**无本地私有配置或业务数据依赖**。
- 运行单元测试：
  ```bash
  python3 -m unittest discover -s tests
  ```
