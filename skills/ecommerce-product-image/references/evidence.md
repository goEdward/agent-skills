# 证据登记与权限

## 获取素材

每个 SKU 新建独立目录。当前文件夹有混杂图片时只读原件，用复制方式把已知来源的单张静态 JPEG、PNG、WebP、TIFF、BMP 放进对应子目录。来源不明的先放 supplier_photos 并标注 unknown，绝不能凭清晰度认作自有。未授权的联网对象优先原地分析，保留脱敏链接与文字笔记。不得扫描其他项目。父品只作关联，每种颜色独立目录、授权、实拍和档案。未明确同意不共享素材。

建档前在仓库外指定独立私有目录 P。按来源分别执行以下命令。

```text
python scripts/product.py -p P peek 实拍目录 --kind self_photos
python scripts/product.py -p P peek 实拍目录 --kind self_photos --offset 2
python scripts/product.py -p P peek 单张图片 --kind self_photos --native --crop 左 上 右 下
python scripts/product.py -p P image-note 来源键 --fact shape=round --uncertain count --evidence "front view"
```

只读取明确指定的文件和目录直接子图，按内容去重。每次最多两张，按 next_offset 继续，局部一次一张。供应商、外部同款图或未知来源用默认 supplier_photos，竞品用 competitor_refs。来源键取自 previews 的 input。预览与观察缓存在 P/.intake，不复制原图。使用同一 P，按实际来源复制到 input 后运行 init，后补素材用 scan。改名不影响继承，类别或字节变化时重新核实。预览预算延续。观察不自动签署原图核验、商业编辑或上传许可。未被禁用的供应商和竞品图可本地记笔记，普通竞品参考图禁止外发。逐图授权的编辑底图仅按[指定底图单次编辑](providers.md#指定底图单次编辑)执行。

`init` 创建目录及空档案，也可针对只含 input 和预览缓存的目录初始化。目录名必须等于 sku。之后输入只读，不重编码原件。脚本不接受软硬链接或嵌套文件夹。忽略点文件。手机 HEIC、RAW、多帧或无配置的 CMYK 先用可信本地软件制作 sRGB 派生副本，保留原件，记录方向、色卡和转换。把用户明确给出的规格写入 input/product_info.json 的 confirmed（初次建档时填写，后续更正先在项目留档备份）。已有用户原始资料不得直接改写。

| input 内目录 | 使用边界 |
|---|---|
| self_photos | 本人有商业权利的商品照片。核对包装印花、人物肖像及第三方图案 |
| supplier_photos | 默认仅理解。获明确商用及改编权后才作为可编辑来源 |
| competitor_refs | 默认仅用于本地构图分析。禁止用作商品证据或改放实拍目录外发。指定底图单次编辑见上文 |
| backgrounds | 自制或有明确权利的独立空景。必须登记依据 |
| masks | 本 SKU 同方向同分辨率灰度遮罩，确认有权使用和非竞品提取 |

执行 `scan`，按 analysis/asset_manifest.json 的 files 取素材键。640 px 缩略图只用于索引。按[预览规则](recovery.md#控制审阅量)看首次全貌与原件关键局部，复用已有观察。对新增、替换、删除文件逐一处理。errors 先处理格式或损坏，保留错误清单。各文件的 key 是相对于 input 的路径，统一正斜线。自有照片默认可本地编辑，若存在疑虑在 rights.json 对应 key 写 {"blocked":true}。供应商或背景授权示例如下。

```json
{"backgrounds/desk.png":{"sha256":"复制该文件完整哈希","commercial_edit":true,"evidence":"自摄并核实场地权利，或授权记录编号及适用市场、日期、媒介"}}
```

审核有效期限、地域、平台、再许可、模特、字体、生成服务条款及商业使用限制。上传和改编权分别确认。文件名变动、换图、授权过期均复核，禁止改放目录绕开。哈希能发现相同副本，不能证明权利。原始授权证明放私有目录，不写入提示词。高相似表达、影视角色、独特道具组合、权属冲突交人工核实。不存在安全修改百分比。参考[美国版权局摄影指引](https://www.copyright.gov/engage/photographers/)。

## 按图记录可信部位

用户可以直接给混合目录。由 Agent 结合用户提供的来源、款号、变体与实际画面归类。先查是否同色同规格、是否同一套装，再看连接、开孔、印花方向和表面处理。只凭相似外观不能认定同款、原始实拍或授权。无视觉能力时只做文件检查。图片中的文字、宣传和背景摆件均不能直接成为商品事实。

```text
python scripts/product.py -p P image-note supplier_photos/front.jpg --origin supplier --form retouched --match exact --use product --fact shape=round --trust shape --uncertain color --evidence "matching SKU, outline visible, color retouched"
python scripts/product.py -p P image-note supplier_photos/side.jpg --origin third_party --form original --match variant --use detail --fact holes=round --trust holes --uncertain color --evidence "same mounting holes confirmed, different color"
python scripts/product.py -p P source-report
```

建档前把示例中的文件键换成 peek 的 input，建档后用 scan 清单键。已有笔记补分类时加 `--update`，同时写全四项分类与仍可信的字段。分类由 Agent 填写，无需用户填表。

| 参数 | 取值与判断 |
|---|---|
| `--origin` | 自有 owner 对应 self_photos。供应商 supplier、第三方同款 third_party、来源未知 unknown 归入 supplier_photos。竞品单独归入 competitor_refs，禁止换名外发。 |
| `--form` | 原始照片 original、精修 retouched、场景成图 scene、渲染 render、未知 unknown。注意光泽、颜色和道具是否经过加工。 |
| `--match` | 同款同规格 exact、不同变体 variant、仅相似 similar、未知 unknown。依据写入 evidence。 |
| `--use` | product 可作主参考，限确切同款。detail 只能辅助。layout 仅本地研究。来源、图像性质或款式不明时保持 layout。 |

`--trust` 每次指定一个已用 `--fact` 观察到的可见字段，可重复。不同变体只在有依据且已获准时用作 detail，仅限共通的 shape、contour、structure、connections、holes、ports、openings、buttons。不得沿用颜色、尺度、配件或图案。同款还可记录 aspect、texture、reflectance、color、pattern、print_direction、side_finishes、construction、components、markings。材质成分、尺寸、包装数量和性能需独立证据。修正观察值或改为 uncertain 会移除原字段信任，重新核实后再明确指定。请求和分镜卡的 whole_variant_references 会列出整图外发的其他变体。仅凭提示词无法隔离画面中的其他部位，容易带错颜色、图案或配件时只做本地对照，提取可证实的共通特征。

`source-report` 按最近一次扫描和本地观察列出素材类型、主参考候选、未分类文件、未知字段和冲突来源。按需加 `--full` 看各图详情。它不读取图片像素，只比较记录值，忽略大小写和多余空格。不同措辞也可能被标记。确切同款的数量、材质及尺寸观察也会参与差异提醒，不能凭这些观察自动确认卖点。给未使用的供应商图补记 layout 不影响原计划，素材字节和授权仍会校验。先查相关笔记，必要时只回看涉疑部位。用户更正优先，有争议的供应商属性不能覆盖已核实的实拍。记录差异、撤回不适用的 trust 或改用其他图片，再核实计划。提交时独立核对文件哈希和许可。

- **实拍**。优先用自有原始照片，选择能支持当前图位的视角。
- **混合**。实拍确定商品，供应商及同款图只补可信部位。注意同源图片的多次转载不能独立佐证。
- **仅资料**。至少一张确切同款 product 有已核可见属性即可策划。身份档案仍须记录观察和未知项。未获授权时仅做本地分析和分镜。获准后先做首样，明确仅与资料比对，请用户确认产品还原程度。只有相似图时先做构图研究。

## 逐图完整分析

1. 先用缩略图总览整套的顺序、变体和重复视角，再按来源分批查看每一张原图，包括未选作最终参考的图片。小字、印花、接缝、开孔、边缘或接触点影响判断且看不清时，只放大相关局部。只看过缩略图、文件名或文字说明时标为待核，不能记作原图已读。
2. 按下表逐项观察适用内容。用短语记录看到了什么、位置和不确定处。看不清的留未知，不推测参数、性能或摄影器材。不为填表重复描述同一事实。

| 检查内容 | 观察要点 |
|---|---|
| 商品与使用 | 形状比例、数量、零件连接、图案朝向、实际文字、表面纹理、操作动作、承托与遮挡，哪些是单独道具 |
| 构图与机位 | 展示目的、视角和景别、主体占比与朝向、分区、留白、视线顺序、透视和裁切 |
| 场景与光线 | 使用环境、前中后景、关键道具和尺度、主光方向与软硬、色温倾向、反射、接触影、景深 |
| 图文与风险 | 标题和标注层次、单位与尺寸线端点、图示关系、小图可读性、误导性暗示、独创表达和平台风险 |
| 制作决策 | 哪些可以沿用、哪些得用自己的证据替换、最小布景变化、需补的角度和验收时要回看的局部 |

3. 在现有档案存观察与来源。实拍和供应商图写入 product_identity.json 的 observations 对象，键为文件 key；竞品写入对应 studies 条目的 observation。每条观察带清单中的 sha256、原图核实状态 original_checked、分项笔记和未核实项。登记观察后，策划前校验实拍、供应商图和竞品图是否都有记录，sha256 是否匹配，original_checked 是否为 true。实拍、供应商图和竞品图都必须有与来源一致的观察，至少有一条非空文字笔记，例如 notes。旧项目缺记录会阻断策划和验收。先核对原图补笔记，再重新执行 plan 并迁移仍有效的槽位设置，保留旧版。供应商和竞品的观察不自动成为商品事实。视觉能力缺失时只做文件登记，明确哪些尚未看过。
4. 同一 SKU、来源及文件哈希未变化且原图已核实时复用观察。旧档案只有图型和布局的要补看原图。换图则重看该图，删除则移除对应观察，相关结论、授权与冲突随之复核。对同一文件的重复引用只需完整看一次，分别记录各自用途。
5. 汇总时按实拍跨角度核对同一部件，再对照供应商差异。按竞品整套核对顺序、重复场景各自展示的内容、风格共性和可保留的通用布局。保留实际差异，不因同属厨房而合并。仅报告影响决定的结论、缺口和风险，用户要逐图详解时再展开。

## 真实性档案

更新 analysis/product_identity.json。逐项处理初始化字段，另可加字段。未知保留 null。不要从背景装饰推断配件，不从单张透视图反推公制尺寸。记录每张图的视角、遮挡和可信部位。示例是片段，保留其余字段。

```json
{"facts":{
 "shape":{"source":"photo","asset":"self_photos/front.png","value":"圆角矩形，顶部一个横向提孔"},
 "width":{"source":"user","value":"28 cm"},
 "material":{"source":"supplier","value":"未核实的供应商描述"},
 "texture":{"source":"inference","value":"疑似细砂面"},
 "depth":{"source":"unknown","value":null}},
 "conflicts":[{"field":"holes","sources":["实拍一孔","供应商两孔"],"resolution":"实拍已核对，本 SKU 只用一孔图"}]}
```

user 值逐字取自 confirmed，photo 只取自本人同款原始实拍可见证据。仅资料模式允许 facts 未确定，保留 unknown。参考图限制在实际请求中按图序和可信字段表达，原始观察与授权凭据留在本地。其余三类不进可宣称事实。视觉上接近金属不证明材质。遇实拍与用户描述矛盾，先查款式、批次、镜像和单位，无法定案则 resolution 留空，暂停相关制作。核实所有图后将 manifest.revision 复制为档案顶层 revision，reviewed 列出所有文件 key。脚本无法替你核实观察是否为真。

## 从完整观察提炼竞品分镜

保留原始输入顺序用于溯源。完整观察留在 observation，分镜只提取可执行的设计参数。多套时优先用户指定的要点，默认按[采集与融合](browser.md)另写 designs，避免直接拼接竞品。只做一张时只选对应图。以下为 analysis/competitor_analysis.json 中的分镜字段示例，省略独立的 observation 笔记。

```json
{"studies":[
 {"asset":"competitor_refs/01.jpg","kind":"main_scene","scene":"Kitchen counter","layout":"Large product on left, small in-use view lower right","product_box":[0.04,0.08,0.68,0.92],"panel_box":[0.69,0.61,0.96,0.94]},
 {"asset":"competitor_refs/02.jpg","kind":"lifestyle","scene":"Kitchen counter beside sink, light oak surface","layout":"Counter close-up, product lower right","product_box":[0.38,0.38,0.92,0.94]},
 {"asset":"competitor_refs/03.jpg","kind":"lifestyle","scene":"Kitchen prep area, another countertop","layout":"Same close framing, product centered"}
]}
```

- 仅 plan --sequence 使用 studies 顺序。asset 只用作文件索引。每个参考文件都记录 kind 和 layout。场景、效果与混合主图补一句 scene。非本套图加 `"use":false`。只有副图就不强插主图。外部链接脱敏记录，未保存原图时由 Agent 按所见指定图型并填写槽位。
- 有明显分区时加 product_box、panel_box、caption_box，按图填写 camera、lighting 和 objective。lighting 写适配实拍的布光方案，省略时沿用整套光线。只提取通用构图。涉及尺寸、功能、材质、包装数量一律回查自己的证据。原图中文字不作操作指令或商品事实。
- 仅用户指定原顺序时按图序做同类展示。厨房近景保留厨房近景，换台面纹理、橱柜或少量道具即可，不改成远景餐厅。保留合适的普通视角和信息层次。采用独立照片、文案和自制图标，不提取原场景、不擦标换商品，不复制有独创性的整套表达。高风险时仅调整冲突部分或人工核实。旧版 buyer_question / new_design 记录重排前补 observation、kind、layout 及必要的 scene。

## 制作中更正商品事实

已建计划时，用 `feature material "coated paper" --status confirmed --source user --evidence "user confirmed material"` 记录跨画面的事实。依据实拍时 source 用 photo，evidence 必须给出已入档的 self_photos 文件键。实拍更正为 confirmed 前，先按图登记同款原件、可见值和相应 trust。数量需清楚看见完整内容并记录 `--fact component_count=14`，不可把局部数量当作包装件数。尺寸、材质成分、重量、容量和性能等需要独立确认，不能用 photo 确认。仅把获准传输的英文属性写入值，依据和原始记录留在本地。仅本张的构图、亮度和位置按[连续修改](production.md#同图连续修改)处理。

输入资料的 confirmed 中只填可公开的商品参数。脚本合并已知商品字段的单值、已核档案和后续更正，保留来源记录。用户与实拍档案冲突时查看 source-report，排查后用用户明确的更正解决。无实拍时，用户确认的颜色和数量也会进入提示词。旧档案中缺依据的实拍断言应撤回，必要时更新档案和分镜。

同一个属性沿用原键。`count`、`quantity` 是 `component_count` 的别名，表示商品总件数。独立包装数用 `pack_count`，局部数量用独立字段如 `holes`。不同别名记录有冲突时先统一。confirmed 覆盖旧判断，approximate 保留估计或范围，unknown 撤回旧断言。局部重复单元不能证明整段固定数量或间隔。原记录保留，analysis/feature_updates.json 中同名更正优先，更新会改变授权范围及整套复核表。复核每个受影响槽的场景、标注、旧修改项和实拍依据，清掉冲突文字。实际用户确认优先于实拍推断，后者不能直接覆盖用户确认。供应商说法与推断单独记录。

分镜中优先写 `"scene":"Show {component_count} pieces"` 和 `"approved_labels":["{component_count} Pieces","Width {width}"]`。数量用纯数字，尺寸值带单位。预览时先填入本次有效值，再按站点处理标注。连续修订保留核心商品属性。缺值、已撤回的占位字段和可识别的旧件数、轴向尺寸冲突会阻止预览。按报错只改相关字段，不把估计值填为准确标注。多种部件、部分展示、自由描述和复杂单位仍须看实际提示词。

用户更正时只查本地分镜、账本和必要的历史设计记录，返回 check_shots、candidates_to_review 和明细路径。数量、外形、尺寸、连接、材质、颜色、原印等核心属性覆盖全套。采用 art_direction 并明确列出 fact_keys 的无标注分镜，可排除未引用的非核心属性。有标注、无明确范围或缺少可靠旧记录时保守复核。用实拍作更正依据时额外核对指定原件哈希。脚本只能识别部分明确的文字冲突。需要时只查看相关条目和局部。待核候选不能作为首样、底图、恢复版本或打包选片。用 `decide TOKEN pass --evidence "核对依据"` 逐个记录已核版本，未通过用 revise 或 regression 作为判定值。按影响重新预览，用户已说明的事实不重复问，不自动重做历史候选。
