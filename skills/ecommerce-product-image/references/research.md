# 设计依据与局限 · 2026-12-27

以下为原文分段核对。社区观点只作为失败假设；未下载第三方项目代码、模型权重、照片、提示词或字体，也未以供应商演示代替同条件盲测。

| 证据 | 落地选择 |
|---|---|
| [Agent Skills 规范](https://agentskills.io/specification) · [Codex 技能](https://developers.openai.com/codex/skills/) | 轻量入口、共享脚本、按工作阶段读细则，安装发现与实际选中分开验收 |
| [视觉文案项目](https://github.com/feichanggege/ecommerce-visual-copywriting-skill) · [摄影项目](https://github.com/beatra-ai/ai-product-photography-skill) | 前者侧重策划与执行卡，后者说明渲染依赖账户和点数。仅对照公开 README，未审计其完整依赖与许可证，故不复用代码或执行安装脚本 |
| [OpenAI 图像编辑](https://developers.openai.com/api/docs/guides/image-generation/) · [文件类型问题](https://github.com/openai/openai-python/issues/2341) | 多参考时核对第一张与遮罩，遮罩只引导编辑。适配器测试应含文件名与 MIME，SDK 历史问题不推断当前仍存在 |
| [Google 图像生成与编辑](https://docs.cloud.google.com/gemini/platform/models/capabilities/image-generation) | 小改图与大改场景可能有不同宽高保持表现，明确请求尺寸，再验实际返回。云官方例子不代表用户代理协议 |
| [美工对照](https://www.wearesellers.com/question/123922) · [摄影讨论](https://www.reddit.com/r/productphotography/comments/1gexpf6/ai_tools_for_generating_backgrounds_for_product/) | 作者描述尖刺变钝；摄影讨论建议标签单独保层。增加纹理放大检查、本地主体和分层文字。帖子有服务推介，不据此推荐厂商 |
| [多场景案例](https://www.wearesellers.com/question/124660) · [竞品特征提取](https://www.wearesellers.com/question/103300) | 有主体光影突兀的自报问题。保留图文拆分与缓存，拒绝无证据的功效数字、认证和前后对照。仅核对文字，未独立验证图像对比 |
| [L 站图案对齐提问](https://linux.do/t/topic/3254647) · [V2EX 实践](https://www.v2ex.com/t/1209323) | 2026-11-27 提问的回复评价人物美感，不能证明印花还原。V 站作者标题自报单价 0.16 元，回复反馈原图加载慢。采用预览缓存，不用个案定价 |
| [计费说明](https://developers.openai.com/api/docs/pricing/) · [前缀缓存](https://developers.openai.com/api/docs/guides/prompt-caching/) | 订阅和 API 分开。稳定指令放前，实际命中以 usage 为准，多轮编辑增加输入成本。当前没有用户接口的可验证单价或合格图成本 |
| [alpha 黑边案例](https://github.com/danielgatis/rembg/issues/474) · [Pillow](https://pillow.readthedocs.io/en/stable/reference/ImageOps.html) · [图像度量](https://scikit-image.org/docs/stable/api/skimage.metrics.html) | 去除背景时不把黑底混合两次。EXIF 先转正，遮罩分离，对齐后做局部核验。全图 SSIM 不作商品真实性或版权判据 |
| [ImageMagick 安全策略](https://imagemagick.org/security-policy/) · [Blender](https://docs.blender.org/manual/en/latest/render/cycles/object_settings/object_data.html) · [HN 3D 实验](https://news.ycombinator.com/item?id=37945543) | 限制外部解码器，不解析来路不明矢量。Shadow Catcher 可辅助接触影，3D 相机可控仍须核对几何。先用本地 Pillow/OpenCV 测试 |
| [Amazon 站点资料](marketplaces.md) · [版权与证据](evidence.md) · [摄影检查卡](direction.md) | 分离内部预警线、站点要求及风格。Amazon 后台登录页、OpenCV 教程与 W3C 正文未取到，未声称完整核验。 |

后续盲测用同角度同曝光实拍成对记录：原图、人工抠图、自动遮罩、局部融合、独立评审与最终采用。每次只改变一个变量，统计每种材质失败原因、单张采用成本和返工耗时。原图留私有区。
