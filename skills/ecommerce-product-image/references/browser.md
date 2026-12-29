# 从链接到原创分镜

收到 Amazon 竞品链接与商品图任务时由宿主主动执行以下步骤。只有链接也可以先交参考分析。不要要求用户下载、命名或填写表格。仅支持公开页面的内置浏览器，遵守当前客户端联网技能与站点限制，不登录、不用个人会话。无可用内置浏览器时使用本地参考，标注缺口。禁止跳过验证或改用个人浏览器。只操作本任务新建页面，用后关闭。

## 逐页取图

1. 按用户给定站点和变体处理。去除追踪参数、签名与个人信息。用 `links "公开商品地址" "另一个公开商品地址"` 登记规范化地址，常规路径为 /dp/ 或 /gp/product/ 加商品标识。短链先在允许的浏览器中核实最终公开商品页。命令只登记和去重，随后由你在浏览器逐个打开。对无法登记的站点仅记录观察，不猜地址。
2. 核对商品标题、当前选中的规格和颜色、实际商品标识。确认加载后，在商品图库中逐个查看缩略图对应的大图，首图 main、其余 gallery。滚动至商品描述和品牌区域，待懒加载完成，查看轮播各面板。分清 Basic、Premium、From the brand。不能确定级别时用 aplus。排除视频封面、广告、其他变体、评论、推荐、占位和重复图片。A+ 可能跨变体共用，另核实画面商品。
3. 使用该浏览器允许的页面图片保存功能，仅保存已经看到、允许本地使用的素材到私有项目 incoming，文件名用英数、连字符和下划线。禁止拼接隐藏接口或用外部下载绕过限制。仅能目视时记录可见展示方法、模块顺序、来源及缺失项，不冒充取得原图。某页无 A+、需验证或缺图时继续其余允许的来源。页面交接记录由你写入 incoming/pages.json。url 和 current 分别为登记地址与核对过的当前变体规范地址。示意字段如下。

```json
[{"url":"<登记地址>","current":"<实际地址>","variant_checked":true,"status":"ok",
 "assets":[{"file":"front.jpg","section":"main","selected":true},
           {"file":"banner.png","section":"premium","selected":true}]}]
```

4. 状态可用 ok、partial、blocked、unavailable。没有可保存图时用后三种并留空 assets。运行 `ingest`，检查返回的 pages、skipped 和 scan。脚本只导入已核变体且选中的图片至 input/competitor_refs，按文件哈希去重并保留多来源关联。仅浏览器层负责实际访问。核对同图不同分辨率、轻微裁切等近重复，低清或不相关样本记 use=false。报告每个链接采集到的图库和 A+ 数量、缺失项，不将品牌故事混入商品模块。

## 融合规则

逐图记录见 [evidence.md](evidence.md)。以手动指定的偏好决定方向，同款研究信息表达、同类研究场景、跨类仅借鉴通用视觉手法。按买家问题选出最有用的表现方式，去掉重复、冲突或不适用于本品的元素。整体风格只定一次。每张说明借鉴何种方法、哪些特征不可沿用。避免照搬文案、花纹、独创布景或整套版式。商品事实仅取自自有证据。

由你在 analysis/competitor_analysis.json 的 studies 同级写 designs，按独立目标排序。每项需 kind、objective、layout，场景另填 scene，inspired_by 可列多张未排除的参考键。仅目视的观察另存 analysis/browser_notes.json，不填虚构文件名。示例为一条原创分镜。

```json
{"kind":"lifestyle","objective":"Show how much space the item occupies","scene":"Side-lit reading corner with a plain wood shelf","layout":"Product right of center, clear footprint","inspired_by":["competitor_refs/front.jpg","competitor_refs/detail.jpg"]}
```

默认 plan 读 designs。未提供设计时只按可用图型给出去重草案，必须复核。指定参考重点优先体现在 designs。只有用户要求一一对应才整理 studies 中的 use 和顺序并运行 plan --sequence，品牌及 A+ 参考不得自动占 Listing 槽。
