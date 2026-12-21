# 推送后原会话定时跟进契约（跨客户端共享）

本文件定义推送技能仓库后的**平台无关**原会话定时跟进契约。各客户端仅需把“定时触发”和“终态停用”映射到自身原生调度工具，不得修改核心判定逻辑。

## 默认触发与跳过条件

- **默认启用**：`commit-push` 确认上游提交并启动后台监控进程后，若当前客户端具备会话内定时唤醒能力，**默认自动**为本次完整 SHA 设立原会话定时跟进，并在推送汇报中附带调度回执（无需用户每次额外口头授权）。
- **跳过条件**：
  1. 本次仅修改根 `README.md`（已自动跳过 CI）；
  2. 用户明确要求前台等待（`--wait-ci`）或明确要求关闭自动跟进；
  3. 当前客户端缺少可用的会话内定时调度工具（在回复中如实说明，后台桌面监控仍继续工作）。

## 统一检查流程

- **周期与上限**：每 **5 分钟** 检查一次，最长 **2 小时**（最多 24 次触发）。以同一仓库路径 + 完整 SHA 查重，不重复创建。不要写入客户端内部私有数据库。
- **数据源与核验**：
  1. 优先读取推送回执提供的本地状态文件 `.git/sync-ci-<完整SHA>.json`，核对 `headSha` 与预期仓库及完整提交一致；
  2. 当状态进入终态（`completed` / `query_error` / `monitor_timeout` / `retry_unconfirmed` / `checks_unverified`）或持续未更新时，调用 `gh run view <runId>` / `gh run list --commit <完整SHA>` 核实 GitHub 实际运行与双端作业结果（`Verify on macos-latest`、`Verify on windows-latest`）；
  3. 仅做只读查询；GitHub 托管 macOS 运行器未分配的重试由后台 `ci_monitor.py` 负责，会话跟进任务不重复触发重跑。
- **状态分支**：
  - `retry_unconfirmed` 表示重跑请求结果未知。先查实际运行，不重复提交。跳过、中立和取消分别报告，均不算通过。
  - `waiting_for_run` / `queued` / `in_progress` / `retry_requested`：保持跟进，不刷屏重复播报；
  - **终态通过**：在原会话回报完整 SHA、双端作业结果与运行链接，随即**停用**本次定时跟进；
  - **失败 / 监控异常 / 到期仍未明**：回报实际状态、可见失败原因与运行链接，询问是否拉取日志闭环修复，随即**停用**本次定时跟进。
- **停用降级**：若所在客户端不支持编程式停用调度，使用有限次数调度并在已汇报终态后让剩余触发保持静默。

## 客户端调度原语映射

| 客户端 | 设立 5 分钟跟进（≤ 2h） | 汇报终态后停用 | 说明 |
|---|---|---|---|
| **Antigravity** | `schedule`（`CronExpression: "*/5 * * * *"`, `MaxIterations: 24`, `IsDaemon: false`） | `manage_task(Action="kill", TaskId=...)` | 见 [Antigravity 适配说明](../agents/antigravity/README.md#推送后会话跟进) |
| **Codex** | 当前会话的定时跟进 / heartbeat 工具 | 停用该 heartbeat（或有限次数后静默） | 见 [Codex 适配说明](../agents/codex/README.md#推送后会话跟进) |
| **其他 / 无定时工具** | 跳过会话跟进 | 无 | 汇报中说明能力缺口，保留后台 `ci_monitor.py` + 桌面通知 |
