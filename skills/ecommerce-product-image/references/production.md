# 接口整图制作

## 项目与分镜

执行过 scan 并完成档案后，用 `plan` 读取[原创分镜](browser.md)，仅按原顺序时用 `plan --sequence`。显式传图型会覆盖参考顺序。没有竞品时七图仅作可删减的备选。可用 `plan white`、`plan main detail contents`、`plan lifestyle lifestyle` 或明确需要时 `aplus full dual`，类型来自 [shots.json](../templates/shots.json)。每次 plan 备份旧计划并生成新的 Listing 分镜，同一档案保留现存 A+。aplus 只追加模块，续做单张不要重跑。档案、权限或输入变化会使旧计划失效，重新生成后逐项迁移仍有效的设计，不要手改 profile 哈希。新项目默认 1:1、2000×2000。保留旧项目已定稿和自定义尺寸，已有项目如需采用新规格，改目标槽的 size 为 [2000,2000]。先写 settings 的 market、language、size，A+ 按具体模块改尺寸。

先在 designs 写独立分镜。CLI 的 plan 和 aplus 默认 C，每槽一个候选。按任务选择 C 或多角度 D。只使用有依据的视角，主图固定 Strict。效果图、混合主图不生成，需证据的效果留待核验。不要沿用旧项目本地路线，重做时仅迁移有效事实和构图。白底、场景、尺寸、细节均将实际商品完整交给接口。无可用接口时保留已完成的识别和分镜。

在 analysis/image_plan.json 的 shots 内逐槽完善 source、source_role、roles、objective、scene、layout、art_direction、fact_keys、ready。roles 是其余同款图路径到用途的映射。每张核实身份及构图后才置 ready 为 true。art_direction 包含镜头、布局、光线和不可改动的结构。isolated 可隔离系列布景。文字仅用 approved_labels 字符串数组，先逐字核实事实和单位，再写明对应的标线位置。主图与白底禁加标注，保留实物原印。不要把多张局部特写当成多件商品。

按[接口步骤](providers.md)生成及选片。已有成图的局部返工按下文执行。计费前检查授权是否仍有效。

## 同图连续修改

1. 先打开用户指向的候选、相关实拍和上次修改记录。按用户标注、消息中实际展示的文件及 logs/live.json 找到同槽 token。不可按最新文件时间猜测。若多个候选无法区分，展示小图让用户指定。区分“改这张”和“重新设计”。前者固定画面，后者才重新构图。诊断阶段只读。
2. 在已有外发许可内核对修改底图可发往同一源站。第一次用 `revise PT01 --base <候选token> --upload-to <已授权源站> --keep "Framing, spacing, lettering and background" --change finish "Reduce glare on the front face only"`。本地仅更新计划，旧计划按哈希留存。明确指定底图不代表批准向整套复用。
3. 继续时用 `revise PT01 --change color "Slightly deepen the blue on the front face"`，沿用底图和已记录的光泽要求。同一属性更新同名字段，避免相反要求叠加。撤销某项用 --drop 配合仍需的改动。用户明确改以另一版为准或要求回退时才换 --base，核实该版本的保留项并补充需要继续的要求。修坏的版本不能自动成为下一轮底图。已确认的整体结构变化要同步到商品档案和后续分镜。保留“大概、接近、略微”等限定，不把局部样本固化成精确周期或所有列完全一致。
4. 用 `generate PT01 --provider <原模型>` 预览，按[授权流程](providers.md)核对新 scope 和请求预览。第一张输入必须是 edit_source 对应的成图，接着是 references 中一至两张原始实拍。已有单独的视觉基准时，第三张为 visual_anchor，实拍选一张。核对 corrections 和 preserve，禁止沿用已冲突的旧画面描述。保留图像原始标记，不得上传未授权内容。每次只提交一张。首张修订完成并经用户认可后，更新基准记录再继续余图。
5. 比较三项，目标是否改善、前几轮修正是否保留、未指定区域是否发生改变。看轮廓、物件位置、次序、镜头、材质、文字和背景，分别写出证据。退步即留在原底图，不用新坏图继续。两轮同因无进展即停，单底图至多三次。不得为绕限切换底图。无蒙版整图编辑不能保证未选区域逐像素不变，诚实说明剩余差异。

## 保留通过版和回退

逐轮按[验收表](quality.md)记录 decide。用户指明某个旧版本时可用 `restore <token>` 本地恢复。核对哈希后切换工作版本，存在兼容的 reports/recipes 快照时一并恢复该槽设计。recipe_restored 为 false 时仅恢复工作选择，需按记录核实当前设计。恢复不改变账本、外发许可、整套基准或已交付文件。检查本轮仍要保留的要求。继续修改已通过版本时明确指定该版本为 --base，核实同站外发。仅回退无需付费。

局部修改仅在已验证的 GPT 接口明确支持且已获许可时使用已有蒙版。服务配置须声明 capabilities.mask_edit 为 true。计划槽的 edit_mask 中写 file、sha256、target_sha256 和 upload_to，分别绑定 assets/masks 下的 PNG 文件名、文件哈希、编辑底图哈希和完整授权源站。蒙版为 RGBA，与实际发送的第一张图片同尺寸，透明区域可改，不透明区域应保持。更换底图后重新核对。不支持或未获准时不传蒙版，明确整图编辑的局限。不要在本地绘制替代品。
