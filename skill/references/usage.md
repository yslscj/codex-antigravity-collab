# 反重力后台桥调用

Python 与桥路径由安装器填写：

```powershell
& '{{PYTHON}}' -X utf8 '{{BRIDGE}}' health
& '{{PYTHON}}' -X utf8 '{{BRIDGE}}' read '<反重力会话UUID>' --after <cursor>
& '{{PYTHON}}' -X utf8 '{{BRIDGE}}' append '<反重力会话UUID>' --request-id '<唯一UUID>' --file '<UTF-8任务文件绝对路径>'
& '{{PYTHON}}' -X utf8 '{{BRIDGE}}' receipt --request-id '<原UUID>'
& '{{PYTHON}}' -X utf8 '{{BRIDGE}}' metadata '<反重力会话UUID>' --request-id '<唯一UUID>'
```

仅在用户要求新会话时：

```powershell
& '{{PYTHON}}' -X utf8 '{{BRIDGE}}' new --request-id '<唯一UUID>' --file '<UTF-8任务文件绝对路径>'
```

用户指定模型时，可给 new 添加 `--model '<当前反重力支持的完整型号>'`。已有会话 append 沿用原模型。

UUID 可由当前工作上下文或反重力桌面原聊天地址取得。新会话的原始 UUID 位于派发回执的 response.newConversation.conversationId。按实际返回结构核对，不以会话标题推测 UUID。

read 返回 cursor 与可见 messages。把 cursor 推进到本次返回值并继续使用同一聊天；没有新增文本时保留原结果。不要把异步工具 RUNNING 标记误当作所有后续模型回复都不可读。已有实现会跳过无可见正文的 GENERIC 工具步骤。

后台桥必须由反重力的 sidecar 宿主启动，不能自己从终端运行 serve 来替代它。health 离线时检查反重力是否打开、安装后的 sidecar 是否加载；仅在安装/维护或确有故障时重启相关服务。
