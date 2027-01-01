# A+ 数量与双端分镜

默认四屏，按独立购买问题减至三屏或增至五屏。三屏适合简单、低复杂度产品。第四屏须回答新问题，第五屏只有在仍有独立且有证据的利益时加入。换场景、重复已说清的卖点、重复铺陈图案不能单独构成新增屏。不要用竞品页数或平台上限凑数量。

每屏记下买家问题、主结论、可见证据、视觉概念、精简文字和构图。Listing 已讲清的信息若再次放入 A+，须增加大尺度、情绪、过程或视觉证据。人物、赠礼或社交场景需由产品定位支持，不是默认配置。

桌面和手机属于同一屏，需把请求数和交付文件数分开计算。共享母图是一请求、两文件。独立分镜是两请求、两文件。默认命令 `aplus` 建四个 premium full 槽，共四请求、八文件。`--estimate` 只在本地显示屏数、逐屏请求、交付文件、可用余额和缺口，不建槽、不生成、不授权超支。额度不足时直接报告可做范围及差额，然后等待。禁止反复询问加额。

使用 `--outline` 时，在私有 `analysis/aplus-outline.json` 提供数组，每项必需 `question`, `takeaway`, `evidence`, `visual`, `layout`。布局允许 `center`, `scene`, `closeup`, `side-copy`, `columns`, `steps`, `spread`。可选 `people` 值为 `synthetic`, `real`, `none`, `illustration`, `unknown`。可选 `motifs` 列出该屏可见的不同图案。如需重复款，须提供 `repeat_reason` 说明已核实的重复关系。

横向大图、人物或简单特写可尝试共用母图。左右图文、步骤、多栏和横向铺排按风险优先为桌面、手机单独构图，让竖版阅读层级和文字大小重新排布。共享母图安全区只能作为辅助，不能代替预览判断。大幅主视觉可以少字或无字。数字、步骤和规格要清楚。按款清点商品图案，生成模型不得复制卡片填版面。用户指定分端构图时优先照做。

```bash
python scripts/product.py -p P aplus --estimate full full full full
python scripts/product.py -p P aplus --estimate --outline
python scripts/product.py -p P aplus --outline
python scripts/product.py -p P reuse --ref TOKEN --evidence "用户确认商品一致" --upload-to ORIGIN --aplus --outline
```

实测或追加时复用已批准的商品成图和本项目已授权的模型、素材、计费方式。设计改动不重置任何账本。预算不足则完成离线分镜后停在生图前。

## 情人节纹身贴实例

对这款已认可 A+，五屏保留理由分别是品牌节日主视觉、孩子交换贺卡的使用时刻、32 人每人 5 张的分装算法、80 款各两份的配对价值、转印四步。它们各自回答不同问题，且有不同商品/动作证据。普通小件无需照搬五屏。若某款已有全部 80 个花样的清晰 Listing 图，则 A+ 不再机械重复全款目录。
