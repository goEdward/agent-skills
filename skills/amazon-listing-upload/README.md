# Amazon Listing Upload 0.1

<a id="update"></a>
**更新本技能**：按[仓库统一更新协议](https://github.com/goEdward/agent-skills/blob/main/README.md#update-protocol)执行。本地有仓库时先读根 README 的同名章节。先核对来源和各客户端已装清单，再拉取、按原模式预览和刷新挂载及受管规则，保护个人配置，验证并汇报。

macOS、Windows 共用 Python 3.10+ 和 openpyxl。Codex、Antigravity、Claude 均使用共享入口。把官方空白表和产品资料交给助手，说“帮我填德国站亚马逊新品父子变体模板”。上传后说“排查这份上架处理报告，给我修改建议”。“只帮我写五点”不触发。

个人配置位于 ~/.amazon-listing-upload/profile.json，可从 templates/profile.example.json 初始化。可选键见 references/workflow.md，sku_suffix 表示父体后缀，units 按 US、DE 指定长度和重量单位。配置、缓存、计划和审计仅本地保存。示例数据为虚构值。运行 python3 -m unittest discover -s tests 验证。初版依赖人工核实模板规则，未连接后台。

变更记录：0.1 加入计划确认、空白表缓存、单位换算、定点写入、回读和使用后排查。

更名记录：统一使用 amazon-listing-upload，保留离线填表和排查流程。

## 可选的商品卡协作

“用这张 Notion 卡片的最新文案填德国站模板，只预览。” 只读取商品卡，不写回。 搭配 bookmarks-to-notion 的共享脚本，默认只读。未指定卡片时保持原有独立输入方式。
