# 推送后会话跟进

默认不创建会话定时任务。普通推送由本机 Python 进程独立监控并发送系统通知。仅在用户明确要求“推送并跟进”“完成后在对话里通知我”等会话反馈时，才启用下列步骤。一次性查询、前台等待、仅修改根 README 或明确不要跟进时均跳过。

1. 确认上游 SHA 与推送回执，按仓库和完整 SHA 查重。只为尚未结束的运行设置跟进。记录任务标识和截止时间，汇报已设置或无法设置。缺少调度能力时保留本机监控，禁止改用前台循环。
2. 每 5 分钟最多检查一次，最长 2 小时，最多 24 次。优先读取推送回执给出的状态文件，核对 `repository`、`headSha`、`updated` 和运行链接。使用临时检出时沿用实际回执路径。
3. 处于 `waiting_for_run`、`queued`、`in_progress` 或 `retry_requested` 时保持静默。状态新鲜时不再请求 GitHub。文件缺失、超过 5 分钟未更新或证据不完整时，按运行 ID 和仓库只读查询并核对 SHA。没有运行 ID 时按完整 SHA 查询对应推送工作流。禁止触发重跑、修改代码或再次推送。
4. `completed` 且 `conclusion=success` 时，核对 `verifiedChecks` 含 `Verify on macos-latest` 和 `Verify on windows-latest`。失败、取消、跳过、中立或作业不全均按实报告。遇到 `checks_unverified`、`retry_unconfirmed`、`query_error`、`monitor_timeout` 或到期未明时，报告已核实的结果和缺口。重跑请求未确认时禁止再次提交。
5. 终态或到期后只汇报一次，附完整 SHA、双端结果和运行链接，立即停用本次跟进。无法主动停用时依靠次数上限自动结束，后续不重复播报。
