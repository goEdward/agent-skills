# 免费官方核验入口与避坑清单

## 1. 各国免费官方数据库速查

| 地区 | 专利（外观 / 发明） | 商标 | 版权 |
| :--- | :--- | :--- | :--- |
| **美国 (US)** | [USPTO Patent Public Search](https://ppubs.uspto.gov/pubwebapp/) / [Google Patents](https://patents.google.com/)（2001 年起外观链接后缀须为 `S1`，如 `USD984061S1`） | [USPTO Trademark Search](https://tmsearch.uspto.gov/) / [TSDR](https://tsdr.uspto.gov/) | [US Copyright Public Records](https://publicrecords.copyright.gov/) |
| **中国 (CN)** | [国知局专利检索系统](https://pss-system.cponline.cnipa.gov.cn/) / [佰腾网](https://www.baiten.cn/)（Google Patents 查 `CN...S` 外观常缺图） | [中国商标网](https://wcjs.sbj.cnipa.gov.cn/) | [中国版权保护中心](https://www.ccopyright.com.cn/) |
| **欧盟 / 欧洲 (EU/DE)** | [EUIPO eSearch（支持以图搜图）](https://euipo.europa.eu/eSearch/) / [Espacenet](https://worldwide.espacenet.com/) | [TMview](https://www.tmdn.org/tmview/) / [DPMA（德国）](https://register.dpma.de/) | 各国无统一公开库，依赖原图反搜 |
| **英国 (UK)** | [UK IPO Design Search](https://www.registered-design.service.gov.uk/find/) | [UK IPO Trademarks](https://trademarks.ipo.gov.uk/ipo-tmtext) | 同上 |
| **日本 (JP)** | [J-PlatPat](https://www.j-platpat.inpit.go.jp/) | [J-PlatPat](https://www.j-platpat.inpit.go.jp/) | — |
| **全球综合** | [WIPO Global Design DB](https://designdb.wipo.int/designdb/en/index.jsp) / [PATENTSCOPE](https://patentscope.wipo.int/) | [WIPO Global Brand DB](https://branddb.wipo.int/) | Google Lens / TinEye 反向识图 |
| **TRO / 联邦卷宗** | [Justia 联邦法庭卷宗](https://dockets.justia.com/) / [CourtListener](https://www.courtlistener.com/) | [SellerDefense 卖家防御](https://sellerdefense.cn/) / [麦家支持](https://www.maijiazhichi.com/) | 查 `Schedule A` 真实案号与代理律所 |

## 2. 亚马逊前台辅助信号交叉评估（上架时间 × 卖家结构 × 视觉 IP）

单独看“上架时间久”或“卖的人挺多”都不能当安全免死金牌，必须结合同款 FBA 卖家数量、首条真实图评日期与**主图视觉 IP 识别**交叉判断：

| 亚马逊前台特征 | 真实含义 | 风险初判与动作 |
| :--- | :--- | :--- |
| **外观酷似影视/动漫/游戏角色（即便多家 `Generic` 白牌同步在售）** | 文案“去敏”躲机审、尚未集中收网的 IP 擦边窗口期 | 🔴 **极高风险（一票否决公模降级）**；传入 `--suspected-ip` 查原 IP 版权与全类目商标，勿跟卖，仅可彻底去 IP 特征原创改款 |
| **上架久（≥2 年）+ 多家不同品牌 FBA 稳定在售** | 行业公模/通货概率高 | 🟢 **风险较低**；仍须排查 TRO“养肥再杀”、20 年期发明专利、商标词与欧盟不实审抢注 |
| **上架久（≥2 年）+ 仅 1～2 家 FBA 垄断 / 其余多为 FBM** | 别人进不去，大概率有专利护城河 | 🔴 **极高风险**；直接反查这 1～2 家品牌/公司名下专利，勿盲目跟进 |
| **上架短（<1 年）+ 仅 1～2 家独卖 / 外观新颖** | 高度疑似私模且处于**审查盲区期** | 🔴 **高风险**；官方库查不到也大概率在 `Pending`，建议改核心轮廓后再上 |
| **上架短（<1 年）+ ≥4 家同款 / 多店共用公模主图（已排除角色 IP）** | 近期起量的工厂现货公模（仍有盲区） | 🟡 **中低风险**；问厂确认无买断专利后可小批试水，**严禁搬运公模套图（防图片版权）** |
| **上架日期很早，但近期评论才出现该款产品图** | 疑似**老链接换款 / 合并僵尸** | ⚠️ **时间信号失效**；以最早出现该款实拍图评的日期为准 |

## 3. 社区高频实战技巧

1. **视觉看图识“去敏 IP”**：社媒爆款（如钩针杯垫、毛绒摆件、3D 打印玩具）常以 `Generic` 白牌上架并删掉影视/角色词来绕过关键词机审。务必肉眼查看主图细节（非自然解剖特征如松鼠长剑齿、热映新片梗图表情与配色），挖出原 IP 后用 `--suspected-ip` 核查版权与全类目商标。
2. **顺藤反查“卖家主体 + 商标持有人”**：盲搜产品通用词容易漏查；给链接时先从卖家主页抓取注册公司名（`Business Name`），并用品牌名查 USPTO（含已失效 `Dead` 记录），挖出背后公司/个人持有人后再反查其名下全部专利与商标。若详情页缺失 `Date First Available` 或品牌为 `Generic`，可用 **ASIN 前缀批次 + 最早评论日期 + 搜索页同款评论分布** 反推上架窗口。
3. **比对搜索页主图哈希识公模**：在亚马逊搜索结果页比对同款产品的主图文件名/URL ID，若多家不同店铺共用同一套图片，基本可判定为工厂公模通货——但**千万别跟着搬运套图**，必须自行实拍防图片版权投诉。
4. **分层查 TRO 实锤（别被科普文误导）**：泛搜“产品名 + TRO”多为科普软文；实操先查 `site:sellerdefense.cn` / `site:maijiazhichi.com` 与 `site:dockets.justia.com "Schedule A"` 确认有无真实案号，再查 `wearesellers.com` / Reddit 卖家实操反馈，并结合微信搜一搜检索「产品/IP 中英文名 + 侵权 / 专利 / TRO」。
5. **外观专利规避底线**：美国外观专利以“普通消费者整体视觉是否易混淆”为准。**仅改颜色、材质或贴自家 Logo 不能规避侵权**；需要改变核心轮廓、比例或关键结构部件，改款后重新检索复核。
6. **注意 4 大天然盲区**：
   - **审查公开盲区**：专利从提交申请到公开/下证通常有数月至 18 个月空窗期，任何数据库都查不到未公开申请；主力链接需定期复查。
   - **造型外观“标题极简”盲区**：杯垫、玩偶、摆件等美国外观专利标题往往只写 `Coaster`、`Toy` 等抽象词，正文不含具体动物或材质词，文本查 0 命中绝不等于无专利，须辅以图搜。
   - **版权与未解封 TRO 盲区**：包装花纹、IP 形象、字体及直接搬运竞品主图极易触发版权投诉，且美国联邦法院密封 TRO 案件（Sealed Docket）在冻结前无公开记录。
   - **AI 幻觉风险**：切勿仅靠大模型凭记忆回答“有没有专利”，必须以脚本拉回的官方记录与官方链接为准。
