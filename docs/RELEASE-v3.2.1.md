# v3.2.1 · 后台接手 / Background handoffs

Gemini 发消息后，Codex 可以在后台接手。3.2.0 曾在用户开启选项后，于投递延迟时自动打开目标窗口。3.2.1 移除了这个操作，旧设置也失效。目标暂未接手时，消息留在同一收件箱，原编号仍可用于领取和回信。

下载 Windows ZIP，运行 `Install.ps1`，然后在反重力中重新加载 `codex-reader` MCP 服务。升级保留消息和回执。

Delivery, the 90-second observation window, receipt polling and retries run in the background. The bridge no longer opens Codex or selects a desktop chat. Upgrades remove the former window-activation setting. After installation, reload the sending MCP service so the running process uses the fix.
