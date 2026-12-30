# 按需追加 A+ 套图

仅在用户明确要求制作后启动。沿用当前 SKU 的实拍证据和系列视觉语言，核实站点、权限和目标模块。默认高级版，未核实权限只作设计预览，不声称可发布。基础版由用户指定。先看已有计划，续图只改相应槽。追加不重置已消耗的请求数，不因用户同意制作 A+ 推定无限预算。

## 选模块再定画幅

从 [模块模板](../templates/aplus.json)选择需要的组合。执行 `aplus full dual carousel` 或 `aplus --tier basic header three overlay`。每个模块展开为 A-PLUS-01 等独立槽，按 group、panel 和 device 对应。指定数量及顺序由品类、证据和买家问题决定，不强制填满。以下是参考交付像素，发布前复核目标站点的当前槽位。

| 类型 | 用途 | 桌面 | 手机 | 生图画幅 |
|---|---|---|---|---|
| Premium full | 完整场景或近景 | 1464×600 | 600×450 | 21:9、4:3 |
| Premium dual | 两种用法或状态 | 两张 650×350 | 复用 | 16:9 |
| Premium carousel | 分场合展示，模板三帧 | 每帧 1464×600 | 每帧 600×450 | 21:9、4:3 |
| Basic header | 标题配图 | 970×600 | 复用 | 3:2 |
| Basic overlay | 简短文案与背景 | 970×300 | 复用 | 4:1 |
| Basic three / four | 材质、细节或分步说明 | 三张 300×300 或四张 220×200 | 复用 | 1:1 |

家纺与装饰品可从完整空间转入实拍纹理、不同铺法和搭配。工具类强调接触、安装与可验证结构。收纳类展示实际装载、尺度和取用。每屏补一个新信息。首屏要能辨认商品，避免让人物、道具或标题压住商品。Listing 已展示的细节可换角度解释使用价值。拒绝用竞品尺寸推算自有商品。

## 执行与校验

- 每槽填写 source、scene、objective、layout、headline、body、alt 和 ready。按 [providers.md](providers.md) 使用 C/D 带同款实拍生成整图。先审首屏，再并发其余独立请求。同画面手机版只有在安全裁切仍完整时复用，否则单独构图，手机不机械截取桌面中央。
- ratio 指原生请求比例，size 指交付尺寸。按目标画幅预留裁切空间，可用 focus 两个 0–1 的数指定水平和垂直裁切位置。保留原始画面，检查是否切掉关键部分、字号是否足够、两端产品事实是否一致。服务商不支持时停止对应请求，不自动切模型或拉伸。生成文字另交，优先原生字段。排查夸大声明、价格、促销、引导购买、无依据的保证和水印。
- 所有模式先展示每张候选。严格模式或用户要求设备预览时，按槽位把用户选定的候选放在 candidates/selection，执行 `proof`。reports/aplus 内提供按设备分组的 JPEG、copy.json、desktop.html 与 mobile.html。连同图片子目录打开预览，逐屏检查主题、文字、焦点和轮播顺序。预览为版式模拟，实际平台折叠、叠字和换行以后台为准。proof 不代表审核通过，严格模式仍需执行逐张与整套验收。不要将未通过的预览当成成品。

[基础模块规范](https://developer-docs.amazon.com/sp-api/docs/a-plus-content-examples) · [高级模块指南](https://m.media-amazon.com/images/G/01/BX_Marketing/2023/AMZ_Guide_Premium_A_Module_05b.pdf) · [官方内容建议](https://sellercentral.amazon.com/seller-forums/discussions/t/969ad286-38ec-4c44-8851-14dcdf7c99c2)
