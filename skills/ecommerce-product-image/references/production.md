# 接口整图制作

## 项目与分镜

执行过 scan 并完成档案后，用 `plan` 读取[原创分镜](browser.md)，仅按原顺序时用 `plan --sequence`。显式传图型会覆盖参考顺序。没有竞品时七图仅作可删减的备选。可用 `plan white`、`plan main detail contents`、`plan lifestyle lifestyle` 或明确需要时 `aplus full dual`，类型来自 [shots.json](../templates/shots.json)。每次 plan 备份旧计划并生成新的 Listing 分镜，同一档案保留现存 A+。aplus 只追加模块，续做单张不要重跑。档案、权限或输入变化会使旧计划失效，重新生成后逐项迁移仍有效的设计，不要手改 profile 哈希。新项目默认 1:1、2000×2000。保留旧项目已定稿和自定义尺寸，已有项目如需采用新规格，改目标槽的 size 为 [2000,2000]。先写 settings 的 market、language、size，A+ 按具体模块改尺寸。

先在 designs 写独立分镜。CLI 的 plan 和 aplus 默认 C，每槽一个候选。按任务选择 C 或多角度 D。只使用有依据的视角，主图固定 Strict。效果图、混合主图不生成，需证据的效果留待核验。不要沿用旧项目本地路线，重做时仅迁移有效事实和构图。白底、场景、尺寸、细节均将实际商品完整交给接口。无可用接口时保留已完成的识别和分镜。

在 analysis/image_plan.json 的 shots 内逐槽完善 source、source_role、roles、objective、scene、layout、art_direction、fact_keys、ready。roles 是其余同款图路径到用途的映射。每张核实身份及构图后才置 ready 为 true。art_direction 包含镜头、布局、光线和不可改动的结构。isolated 可隔离系列布景。文字仅用 approved_labels 字符串数组，先逐字核实事实和单位，再写明对应的标线位置。主图与白底禁加标注，保留实物原印。不要把多张局部特写当成多件商品。

按[接口步骤](providers.md)生成及选片。返工只修正失败槽的 repair 和必要参数，保留原档与理由，重新预览。计费前检查授权是否仍有效。
