# Loon App 去广告

用于定位单个 App 漏掉的广告、搜索并验证开屏规则，再按用户授权发布到 GitHub。可直接说“抓包某个 App”“开屏广告还在”或“搜索网上的 Loon 规则”。在 Codex 也可用 `$loon-app-adblock`，支持技能命令的客户端可用各自的命令入口。

具备 Loon 管理与抓包连接时可从客户端操作。没有连接时，可在 Loon 手动抓包并提供脱敏摘要，验证仍需设备端复现。共享入口不依赖某一操作系统或客户端。

常用发布仓库可写在本机 `~/.config/agent-secrets/loon-app-adblock/publish.json`，文件结构见 [模板](templates/publish.example.json)。实测成功后会提示发布，收到授权后才推送。
