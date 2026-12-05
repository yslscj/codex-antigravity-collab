# Codex ↔ 反重力协作 v3.2.3

这是 Windows x64 上 **Codex 桌面版与 Antigravity（反重力）独立桌面版**的双向协作包。包含已修复的消息发送、回执回读、长对话去重读取和 Node 路径问题；不需要安装 DSH。

## 安装

1. 在朋友自己的电脑安装并登录 Codex 桌面版和反重力独立桌面版。
2. 完整解压本包，在解压目录打开 PowerShell，运行：

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
   ```

3. 按输出提示，在反重力「自定义扩展 → 已安装 → MCP 服务 → codex-reader → 更多操作」重启该服务；再完整退出并重新打开反重力一次，加载 Codex → 反重力的后台协作桥。在 Codex 发起一个新回合以加载协作说明。

安装器会寻找 Python 3.10+（含 `pythonw.exe`）和 Node 22+，用本机 Node 建立固定路径。后台唤醒需要支持 `queue --resume` 的 Codex CLI。首次安装缺少该运行包时，安装器会通过当前用户的 WinGet 安装官方 `OpenAI.Codex`。在受限网络中可以预装该包。若仅需基础插件，可显式传入 `-SkipBackgroundWake` 跳过新后台服务的配置，自检会显示 `not-configured`。

若自动查找失败，指定朋友电脑上实际存在的路径：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -PythonPath 'C:\path\python.exe' -NodePath 'C:\path\node.exe'
```

没有可用环境时，先安装 Python 3.10+ 和 Node.js 22+，重新打开 PowerShell 后重试。原生 Windows 的协作接口用于本机桌面聊天；本包不连接 Gemini 网页版或 ChatGPT 网页版。

## 安装后怎样使用

在 Codex 中说：

> 用反重力接手这项任务，在原对话继续，完成后回读并核查结果。

在反重力中说：

> 搜索 Codex 中「我的项目」这个聊天，读取当前进度，把你的意见发给它，收到回复后继续讨论。

反重力使用 `codex_conversations` 搜索/读取，使用 `codex_send_message` 发送/查回执。Codex 使用安装的 `codex-antigravity-collab` 技能通过后台桥派发与回读。已有聊天沿用实际模型；指定新模型时先使用反重力当前支持的完整型号。

用户明确要求完整读取时使用 `full=true`，沿原 `handoffId` 和 `nextCursor` 读到 `complete=true`。完整模式没有普通交接的累计字符/次数上限；已交付片段仍然去重。

每项任务保留一个 `handoffId`，每条消息保留一个 `requestId`。同编号同正文的重试只返回原回执；目标忙时排队；回执只交付该消息对应的新答复。`uncertain` 时不换编号重发。Node 缺失导致的明确未发送错误，在运行环境修好后可用原编号 `receipt/wait` 恢复。

## 配置与自检

### 空闲聊天自动接手

安装器会启动当前用户的 Codex 后台服务，并在 Windows 的「启动」目录注册一个名为 `Codex Antigravity Background Handoffs` 的快捷方式。登录后由无窗口的 `pythonw.exe` 拉起服务。首次投递和以后每次需要队列唤醒时都会检查服务，进程中途停止也可恢复。反重力运行且双方账号有效时，可以直接派单给未打开的聊天。

消息入队、开始处理、领取、回信分别记在回执上。90 秒观察结束后仍可用原编号查回信。后台服务无法启动时，自检会报告失败；已提交但结果不明的通知保留原编号。

### UAC 关闭时的可选后台接单

如果 `codex app-server daemon start` 提示必须从非提权终端运行，可以选用本地 App Server。请在安装器使用的 Python 环境中安装以下两个包。登录启动项使用隔离模式，依赖应装在该环境中，例如专用虚拟环境。

```powershell
& 'C:\path\python.exe' -m pip install pywin32 websocket-client
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -PrivateAppServer -PythonPath 'C:\path\python.exe'
```

这条路径使用已安装的 Codex 桌面版及其 `queue --resume --remote`，只监听当前 Windows 用户可访问的本地套接字。启动器用 Windows 的普通用户级 SAFER 令牌运行 App Server，保留同一个用户和 `CODEX_HOME`，无需修改 UAC，也无需由安装器通过 WinGet 获取托管运行包。新版 Codex 桌面版、含 `pythonw.exe` 的 Python 以及支持 Unix 套接字的 Windows `curl.exe` 均需可用。

`-Check` 返回 `backgroundWake: private-ready` 表示该套接字和登录启动项已就绪。重新安装会沿用已配置的后台方式，保留原有回执。如果已配置默认托管守护进程，请先处理原后台配置再切换，以免运行两个后台进程。

### 本机文件

安装默认写入当前用户目录：

- `%LOCALAPPDATA%\CodexAntigravityCollab`：程序、固定 Node 运行环境和本机新建的协作状态。
- `~/.gemini/config/mcp_config.json`：合并 `codex-reader`，保留其他服务。
- `~/.gemini/config/config.json`：添加本插件两个工具的精确授权，保留其他设置。
- `~/.gemini/config/sidecars/codex-collab/sidecar.json`：Codex → 反重力的后台桥。
- `~/.gemini/config/rules/codex-conversations.md`：反重力使用说明。
- `~/.codex/skills/codex-antigravity-collab`：Codex 协作技能。
- `~/.codex/AGENTS.md`：加入一段有标记的协作入口与授权继承规则，保留原文。可用 `-NoGlobalInstructions` 跳过此项。

所有将修改的配置都有备份，位置显示在安装结果的 `backup` 字段。重复安装会保留原来的读取去重与消息回执状态。已在 Gemini/反重力由用户明确确认的同一任务授权，接续时直接沿用；交接保留源聊天及确认记录。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -Check
```

自检验证 Node、MCP 工具、登录启动项、后台服务和队列能力。`backgroundWake: ready` 表示服务和启动入口就绪。真实领取和回复另看派单回执。

## 本包内容

安装器会按接收者电脑生成路径。回归用例位于 `tests/`，发布文件的摘要在 `SHA256SUMS.txt`。聊天、账户文件、访问令牌、历史数据库、派发队列和运行日志都留在各自电脑上。

原 IPC 协作代码的来源和 MIT 许可保存在 `NOTICE.md`、`LICENSE`。
