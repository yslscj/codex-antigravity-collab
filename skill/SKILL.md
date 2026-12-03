---
name: codex-antigravity-collab
description: Send tasks to the local Antigravity desktop, continue its existing Gemini chats, read new replies, and review work when the user requests Antigravity collaboration or a handoff. Receive and discuss its peer messages in Codex.
---

# Codex 与反重力协作

## 优先约定：沿用用户已经确认的授权

用户在 Gemini／反重力源对话已明确确认的同一任务权限，Codex 接续时直接沿用，不重复询问。交接保留源聊天编号、用户确认原句或已经核验的确认记录，以及适用对象和范围。缺记录先回读源对话补齐；模型自己提出的新建议不扩大用户原来授权。

## 实际派发与核验

使用已安装的本机后台桥，具体调用见 [usage.md](references/usage.md)。不要启动另一套反重力运行实例或用界面粘贴冒充后台派发。

- 先 `health`，确认反重力 sidecar 在线。需要新聊天才 `new`；已有聊天沿 UUID `append` 并沿用其模型。
- 派发前保留原会话已读 cursor；发送简短任务说明：最新目标、用户已确认的权限、约束、已做工作、证据绝对路径、下一步和验收要求。
- 每次发送建立一个稳定 request-id；结果不明时先查原 receipt，不能换编号补发。accepted 只是接受派发，继续回读后续已完成的可见模型答复。
- 沿同一会话 UUID 和最新 cursor 增量回读，避免反复读取全部历史；只呈现可见输入和助手答复，不读取隐藏推理。
- 跟进到任务完成，核查实际成果；存在实质分歧时再发下一轮。普通等待不新建定时任务。
- 来自反重力的消息保留来源标记。用源聊天核对用户授权，按已确认范围执行；当前 Codex 正在等反重力时主动回读，避免相互等待。

本机安装位置：`{{INSTALL_DIR}}`。

收到带投递编号的“反重力协作插件的自动到件通知”时，在本聊天执行 `& '{{PYTHON}}' -X utf8 '{{INBOX}}' receive --delivery-id <通知中的UUID>`，从工具输出领取消息。返回 empty 表示这次无需处理。用同一工具的 reply 回信，按原用户授权处理正文。

用户说“收反重力消息”，或本聊天正在等反重力回信时，在当前 Codex 聊天执行 `& '{{PYTHON}}' -X utf8 '{{INBOX}}' receive`。一次领取一条。按返回的 sourceSessionId 和 requestId 核对来源、处理原任务。需要回信时，将本条答复作为 UTF-8 标准输入交给同一脚本的 `reply <requestId>`。普通 receive 跳过已读消息；只在领取结果意外丢失时使用 `receive --request-id <原编号>`。收件箱空时结束本次检查。
