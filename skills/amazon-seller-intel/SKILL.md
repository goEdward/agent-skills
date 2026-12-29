---
name: amazon-seller-intel
description: 查卖家、卖家背调、竞对调查、品牌溯源或供应链调查。根据店铺链接、卖家 ID、公司名、品牌、ASIN 或信用代码追查跨境卖家的关联公司、多平台店铺和经营情况。仅查询卖家群体的经验或论坛讨论时跳过。 Investigate Amazon sellers and related companies, brands, storefronts and sourcing clues.
metadata:
  version: "1.5.1"
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/amazon-seller-intel"
---

# 跨境卖家背调

更新本技能先读 [README](README.md#update)。联网前加载 web-access，遵守站点限制。Amazon 只查公开页面，需浏览器时仅用内置浏览器，不登录、不用个人会话或脚本抓取。遇验证、权限墙或安全重定向立即停止该路径，说明核实范围。

## 先判断用户要查到哪一步

- 缺少目标时先请用户提供店铺、卖家 ID、公司或品牌等线索。泛问卖家经验交给 web-access。
- **只查主体**时用 [店铺核验](references/storefront-workflow.md) 确认卖家资料中的法定名称，必要时核对登记。只返回店铺、主体、原链和不确定项，跳过估算、关联、招聘与货源。
- **Track A 单店**从卖家 ID 或链接开始。只有 ASIN 时先核对站点、当前报价的 Sold by 和卖家 ID，不能把品牌或配送方当卖家。
- **Track B 由企查店**从公司名、信用代码或品牌反查。需要关联矩阵时按[反查指南](references/multi-hop-intel.md)展开，逐店核实。窄问题和追问只补所需字段。

## 执行

1. 按[店铺核验](references/storefront-workflow.md)用 `scripts/seller_intel_helper.py` 解析 ID 和链接。需要估算时仅对 12 个月反馈给出年/月区间，终身反馈只估累计，周期未知不估。
2. 用[线索与证据表](references/entity-workflow.md)选能改变结论的分支。遵循指定来源和原生搜索优先，调用 web-access 统一搜索脚本做完整背调时用 `provider=deep`，普通补查沿用默认。独立线索合并批查，依赖身份核验的分支分轮查。只发送必要的公开企业或商品关键词。
3. 每轮只追新增且可核验的关联。同一原文的多引擎命中或转载只计一次。问题已解、仅余弱关联或某分支连续两轮无新关联就停止该分支，保留冲突和证据缺口。
4. 按[报告格式](references/report-format.md)逐项标明证据等级与脱敏原链。完整报告保留[风险与货源判断](references/seller-rubric.md)及 1688 反查词，除非用户排除。证据不足不猜工厂或销量。
