<p align="center"><a href="assets/social-preview.zh-CN.png"><img src="assets/social-preview.zh-CN.png" alt="让 Codex 和 Gemini 接着干。Codex 执行任务并核查结果，反重力继续分析并提出意见。" width="100%"></a></p>

<h1 align="center">Codex ↔ 反重力</h1>
<p align="center"><strong>让两个 AI 桌面，真正接着干。</strong><br>双向消息 · 任务接续 · 互相审查 · 长对话去重读取</p>

<p align="center"><a href="https://github.com/yslscj/codex-antigravity-collab/actions/workflows/ci.yml"><img alt="Windows 自动检查" src="https://github.com/yslscj/codex-antigravity-collab/actions/workflows/ci.yml/badge.svg?branch=main"></a></p>

<p align="center"><a href="README.md">English</a> · <a href="https://github.com/yslscj/codex-antigravity-collab/releases/latest">下载 Windows 安装包</a> · <a href="docs/INSTALL.zh-CN.md">完整安装说明</a> · <a href="docs/TROUBLESHOOTING.md">常见问题</a></p>

把任务从 Codex 交给反重力，让 Gemini 结合已有上下文继续做，再把意见发回原来的 Codex 聊天。双方可以追问、互审和修正，你能沿着同一项任务看清来回过程。

**沿用已有桌面账号与模型，不需要额外填写模型 API Key，也不需要部署中转服务。**

## 它能替你接上哪些环节

| 你要做的事 | 这个桥怎么接 |
| --- | --- |
| **把任务交给另一个模型** | Codex 后台新建或续接反重力会话，传递目标、约束、证据路径和验收要求。 |
| **让它们直接讨论** | 反重力按聊天名找 Codex，发消息、查对应答复，再继续下一轮。 |
| **让一个模型审另一个的工作** | 围绕代码、实际数据和计划提出具体分歧，收到核查意见后再修正。 |
| **完整读长聊天** | 明确要求完整读取时分段覆盖全部可见正文，同一段不反复塞进上下文。 |
| **发送失败后继续** | 保留消息编号、回执和已读游标，避免换编号重复发送。 |
| **装到另一台电脑** | 自动寻找运行环境并固定 Node 路径，合并已有配置并保留备份。 |

## 三步上手

需要 **Windows x64、已登录的 Codex 桌面版和反重力独立桌面版**，以及 Python 3.10+、Node 22+。安装器会尝试从现有环境和 Codex 运行时寻找它们。

1. [下载 ZIP](https://github.com/yslscj/codex-antigravity-collab/releases/latest)，完整解压。
2. 在解压目录打开 PowerShell，运行：

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
   ```

3. 在反重力「自定义扩展 → 已安装 → MCP 服务 → codex-reader」重启服务，再完整退出并重开反重力一次，加载后台协作桥。Codex 发起一个新回合加载说明。

**对 Codex 说：**

> 用反重力接手这项任务，在原对话继续。把目标、约束和证据路径交给它，回读后帮我核查结果。

**对反重力说：**

> 找到 Codex 中「我的项目」这个聊天，读取当前进度，把你的意见发给它，收到回复后继续讨论。

环境没有自动找到时，可指定本机路径：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -PythonPath 'C:\path\python.exe' -NodePath 'C:\path\node.exe'
```

安装器复用本机 Python 和 Node，优先使用已有的 Codex 后台服务。缺少完整运行包时，会通过 WinGet 安装官方 `OpenAI.Codex`。Windows 登录后服务静默启动，派单前还会检查服务是否在线，必要时自动拉起。运行 `Install.ps1 -Check` 可核对登录启动项、后台服务和队列能力。

## 为真实接续处理的几个问题

**电脑重启后也能接续。** 插件会按本机 Codex 支持的接口投递。原来的通信管道消失时，插件会尝试可用的桌面服务或消息队列。回执分别显示消息入队、目标聊天开始处理、领取和回信。从 v3.2.1 起，投递和查回执都在后台进行。目标暂时没有接手时，消息保留在原收件箱，你可以继续操作当前窗口。[后台接手说明](docs/INSTALL.zh-CN.md#空闲聊天自动接手)

**长聊天不用反复读。** 每项任务保留一个 `handoffId`；普通读取先给近期窗口，再给新增正文。用户要求完整读取时，使用 `full=true` 沿 `nextCursor` 读到 `complete=true`，不受普通模式累计字符和次数上限阻挡，仍保留去重。插件不能清除已经进入模型上下文的旧内容。

**消息有编号，有回执。** 每条消息保留 `requestId`，相同消息的重试只返原回执。目标正在工作时排队；确认丢失时标记 `uncertain`，核对实际送达记录后再处理，不盲目补发。回读只领取这条消息对应的新答复。

**用户确认过的同一授权继续有效。** 从 Gemini／反重力接续时携带源聊天和用户确认记录，同一范围直接沿用，不换个软件再问一遍。模型自己新增的建议不扩大原授权。

**本机配置不会跟着压缩包流走。** 发布包不含作者的聊天、账号、令牌、历史数据库、消息队列或运行日志。安装只合并本插件需要的服务、工具、规则和技能，保留其他配置与备份。

## 已验证的结果

- 78 项 Python 回归测试通过，涵盖空闲聊天唤起、消息去重、隔离安装、重复安装和中文路径。
- Windows 自带 PowerShell 5.1 安装、自检通过。
- Node 不在 `PATH` 时，自动发现运行环境通过。
- 同一条真实消息重复请求 32 次，新增消息 0 条。
- 已在实际桌面会话完成双向互审；仓库不公开私人对话。

验证摘要见 [release-verification.json](release-verification.json)。安装测试使用本机隔离用户目录。当前面向 Windows 桌面版；其他系统、Gemini 网页和 ChatGPT 网页不属于这个安装包的目标。

## 一起改进

遇到问题请[提 Issue](https://github.com/yslscj/codex-antigravity-collab/issues)，附应用版本、失败操作和脱敏错误。欢迎改进桌面版本兼容、运行环境发现与接续体验；详见 [贡献说明](CONTRIBUTING.md)。

用得顺手的话，欢迎点个 **Star**，一起把跨模型协作打磨得更顺。

MIT 开源。桌面 IPC 与文本处理基础来自 [ESROAMER/codex-dsh-collab](https://github.com/ESROAMER/codex-dsh-collab)，原始许可和署名保留在 [LICENSE](LICENSE) 与 [NOTICE.md](NOTICE.md)。本项目只提供 Codex ↔ 反重力协作，不需要安装 DSH。
