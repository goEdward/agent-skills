# 从链接到原创分镜

收到 Amazon 竞品链接与商品图任务时由宿主主动执行以下步骤。只有链接也可以先交参考分析。不要要求用户下载、命名或填写表格。仅支持公开页面的内置浏览器，遵守当前客户端联网技能与站点限制，不登录、不用个人会话。无可用内置浏览器时使用本地参考，标注缺口。禁止跳过验证或改用个人浏览器。只操作本任务新建页面，用后关闭。

## 图库速览

收到素材即启动公开页加载，等页面时看实拍。地址较多时可用 `python scripts/references_inbox.py 地址或ASIN …` 离线去重，可选 `--project 已有SKU目录` 仅查图库缓存。无需初始化项目或安装影像依赖。盲测跳过旧项目缓存。结果只表示本地文件，仍需核实当前变体与时效。失败项单列，其他页继续。

优先并行查看各品的主图和可见缩略图序列，按展示用途归类。只打开决定构图的代表大图和看不清的差异项。缩略图不能证明细节，未展开的部分不计入全套统计。只做 Listing 时跳过 A+ 和品牌故事，除非用户指定或图库不足以判断。记录各来源最值得借鉴的场景和取舍。首轮无需批量下载、转码、落盘或建档。已有可复用的页面观察在本轮后续沿用，避免重复导航。遇验证或慢页先标缺口。

## 制作阶段按需采集与缓存

1. 先按站点和变体运行 `links 地址或ASIN …`。裸标识默认美国，其他站传规范公开地址。短链在允许的浏览器核实。核对返回的 verified_files、analysis/browser_sources.json 与当前变体，命中且来源仍适用就复用。用户要求刷新、变体变化或缺图时只补相关页。状态不全继续其他来源。
2. 能力允许时同时开 2–3 个独立任务页。每页先核实标题、当前选中变体和商品标识。依据可见控件展开图库及折叠项。一次宿主脚本按序操作可见图片项，页面求值只读可见 DOM。排除视频、广告、推荐、评论、其他变体和加载占位。首图可直接读，切图等待可见大图 currentSrc 更新、complete 和有效自然尺寸，避免固定睡眠。重复地址或加载失败只补查一次，记下漏项。大图和缩略图标识可能不同。
3. 每页优先一次列出已观察的页面资源，按已确认的可见大图地址和顺序匹配后批量保存。需要 A+ 与品牌故事时定向滚动加载，单独核对模块及变体。缺批量能力时只在内置浏览器逐项补缺，禁止读取隐藏脚本、私有状态、猜原图地址或另行下载。受限时记录目视观察和缺口。浏览器临时包立即按来源归档，禁止散放工作区、下载目录或项目根目录。每站同名标识用不同文件名。

   links 预建 incoming/商品标识/ 下的 listing、aplus、brand。页面交接写 incoming/pages.json，示例如下。首图 main 和 gallery 归 listing，basic、premium 或不确定级别的 aplus 归 aplus，brand 单列。文件名限英文数字、短横线和下划线。旧平铺记录只兼容导入。

```json
[{"url":"EXAMPLE001","current":"EXAMPLE001","variant_checked":true,"status":"ok",
 "assets":[{"file":"EXAMPLE001/listing/01.jpg","section":"main","selected":true},
           {"file":"EXAMPLE001/aplus/01.png","section":"premium","selected":true}]}]
```

4. 状态可用 ok、partial、blocked、unavailable。没有可保存图时用后三种并留空 assets。运行 `ingest`，检查返回的 pages、skipped 和 scan。脚本只导入已核变体且选中的图片至 input/competitor_refs，按文件哈希去重并保留多来源关联。仅浏览器层负责实际访问。核对同图不同分辨率、轻微裁切等近重复，低清或不相关样本记 use=false。报告每个链接采集到的图库和 A+ 数量、缺失项，不将品牌故事混入商品模块。

每个来源在 analysis/browser_notes.json 记录采集起止、缓存命中、变体、图序、缺失原因、实际采用的槽位。并发按起止算墙钟耗时，勿把各页用时相加。优先完成图库分析，不让非关键模块阻塞分镜。先看总览，再读关键原图，没看原图不得标已核验。

## 融合规则

逐图记录见 [evidence.md](evidence.md)。以手动指定的偏好决定方向，同款研究信息表达、同类研究场景、跨类仅借鉴通用视觉手法。按买家问题选出最有用的表现方式，去掉重复、冲突或不适用于本品的元素。整体风格只定一次。竞品分析保存四项结论，观察到的展示目的、可泛化的视觉方法、需要避开的独特表达、为本商品重新设计的场景与构图。把“近景展示垂落”“尺寸一眼可读”这类功能性观察改写成新方案，重新选择道具、机位、背景、配色关系与元素位置。避免照搬文案、花纹、独创布景或整套版式。商品事实仅取自自有证据。

竞品仅供本地研究，实际请求只传获授权的同款实拍。

上传前检查来源、服务商内容条款、图中个人信息和商业敏感信息。用户可以授权本次操作，但其授权本身不能证明竞品图片来源权利。对权利状态不确定或高风险的素材，优先用本地分析结论替代直接图像输入。逐图记录选择理由、角色、哈希和目的地。`inspired_by` 追踪本地研究来源，只有在预览 references 清单中出现的图片才会上传。

由你在 analysis/competitor_analysis.json 的 studies 同级写 designs，按独立目标排序。每项需 kind、objective、layout，场景另填 scene，inspired_by 可列多张未排除的参考键。`inspired_by` 只追踪本地研究来源，不代表生成输入。仅目视的观察另存 analysis/browser_notes.json，不填虚构文件名。示例为一条原创分镜。

```json
{"kind":"lifestyle","objective":"Show how much space the item occupies","scene":"Side-lit reading corner with a plain wood shelf","layout":"Product right of center, clear footprint","inspired_by":["competitor_refs/front.jpg","competitor_refs/detail.jpg"]}
```

默认 plan 读 designs。没有 designs 时须显式列出需要的图型，避免套用固定模板。指定参考重点优先体现在 designs。只有用户要求一一对应才整理 studies 中的 use 和顺序并运行 plan --sequence，品牌及 A+ 参考不得自动占 Listing 槽。
