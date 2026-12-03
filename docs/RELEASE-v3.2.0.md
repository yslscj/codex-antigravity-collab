# v3.2.0 · 空闲聊天接手 / Idle chat handoffs

**从 v3.0.1 升级**　电脑重启后，插件会重新判断这台 Codex 支持哪些投递方式。旧管道消失时可以切换到可用的桌面服务或原生队列。按聊天标题关键词或聊天编号查找目标，再用同一张回执追踪消息从入队、开轮到领取和回信。重复查回执不会再次投递。

**Windows 可选设置**　在发送端 `codex-reader` 的环境变量中设置 `CODEX_PEER_OPEN_IDLE_CHAT=1`。后台通知已入队且 20 秒后目标仍然空闲时，插件可以打开该聊天一次。需要打断正在工作的聊天时，先核对当前回合编号。打断需要能访问持有该聊天的桌面服务。

[中文安装说明](https://github.com/yslscj/codex-antigravity-collab/blob/v3.2.0/docs/INSTALL.zh-CN.md) · [下载中文宣传图](https://raw.githubusercontent.com/yslscj/codex-antigravity-collab/v3.2.0/assets/social-preview.zh-CN.png)

**Upgrading from v3.0.1** adds title and ID lookup, capability-based routing when the old desktop pipe disappears, and targeted interruption on servers that own the active turn.

After a native queue acknowledgment, the bridge watches the target chat for the exact delivery notice. A failed CLI resume can coexist with a successful desktop turn. The receipt reports the observed turn, pickup and reply separately. Receipt polling never submits a second notice.

On Windows, setting `CODEX_PEER_OPEN_IDLE_CHAT=1` in the sending MCP service opts into a foreground fallback. After 20 seconds, an unread notification with no observed turn can activate its verified idle local chat once through the documented `codex://threads/<id>` link. The worker only observes new submissions for up to 90 seconds. An open request does not prove that a turn has started. The inbox remains available after the observation period.
