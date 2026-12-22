---
name: github-ci-notify
description: 普通项目推送到 GitHub 时，确认推送成功后在本机跟踪 Actions，并顺带提醒其他项目未解决的 CI 失败。也用于“之前哪个项目 CI 失败了”。只提交本地、拉取、非 GitHub 项目跳过。技能仓库的推送交给 sync-skills。
metadata:
  repository: "https://github.com/goEdward/agent-skills"
  source_path: "skills/github-ci-notify"
---

# GitHub 推送后的 CI 提醒

仅在本机记录结果。推送本身遵循当前项目的授权与流程，不能用本技能代替其测试、提交或推送。技能仓库已有专用监控，不要重复启动。

- 用户问“之前还有哪些失败”时，执行下方 `list`。结果是本机最后一次观察到的异常，不代表当前线上状态。空列表仅表示没有本地记录。
- 普通项目成功推送后，从已核实的推送回执取得 GitHub 目标仓库、目标分支和完整提交号。每个使用 Actions 的目标分别执行一次 `start`，它会同时读取本地提醒。无工作流、已有专用监控或无需后台跟进时仅执行一次 `list`。推送失败、未确认或用户禁止检查时不启动。
- 将脚本路径换成该技能的实际绝对路径，参数分开传递。先验证 Python 3.10+，Windows 可用 `py -3`。

```sh
python3 "<skill-dir>/scripts/ci_watch.py" start "<owner/repo>" "<branch>" "<full-sha>"
python3 "<skill-dir>/scripts/ci_watch.py" list
```

回复当前推送结果后附一行历史提醒，列出仓库、分支、短提交号及运行链接。多个项目按运行链接去重。仅在当前用户的私有会话显示，公开或共享场合只报数量。没有记录时省略。若监控不可用，说明缺口，保留推送结果。

不要为其他项目发网络请求、重跑、改代码或阻塞当前任务。除非明确要求，不等待 CI，不创建对话定时任务。数据保留与监控范围见 [README](README.md)。
