# Background handoffs after Windows sign-in · 登录后静默接单

Windows setup now provisions the official Codex worker, verifies queue/resume support and installs a per-user silent login shortcut. Before submitting a queued handoff, the plugin checks the worker and starts it again if needed. Receipt checks continue to use the original message ID.

完整解压 Windows ZIP 后运行 `Install.ps1`，按提示重载反重力。以后登录 Windows，无需点开目标 Codex 聊天。安装器在缺少运行包时会通过 WinGet 安装官方 `OpenAI.Codex`。运行 `Install.ps1 -Check` 能看到启动项、服务和队列能力的检查结果。双方需有有效登录，反重力需运行才能派单和查看回信。

[中文安装说明](https://github.com/yslscj/codex-antigravity-collab/blob/v3.2.2/docs/INSTALL.zh-CN.md)
