<p align="center"><img src="assets/hero.svg" alt="Codex ↔ Antigravity — two AI desktops, one continuous workflow" width="100%"></p>

<h1 align="center">Codex ↔ Antigravity</h1>
<p align="center"><strong>Turn two AI desktops into a team.</strong><br>Two-way messages, context handoffs, and peer review across your existing Codex and Antigravity chats.</p>

<p align="center">
  <a href="https://github.com/yslscj/codex-antigravity-collab/actions/workflows/ci.yml"><img alt="Windows checks" src="https://github.com/yslscj/codex-antigravity-collab/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/yslscj/codex-antigravity-collab/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/yslscj/codex-antigravity-collab?color=39bda7&label=download"></a>
  <img alt="Windows x64" src="https://img.shields.io/badge/Windows-x64-0078d4">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776ab">
  <img alt="Node 22+" src="https://img.shields.io/badge/Node-22%2B-5fa04e">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-blue"></a>
</p>

<p align="center"><a href="README.zh-CN.md">简体中文</a> · <a href="#quick-start">Quick start</a> · <a href="docs/ARCHITECTURE.md">How it works</a> · <a href="docs/TROUBLESHOOTING.md">Troubleshooting</a> · <a href="https://github.com/yslscj/codex-antigravity-collab/releases/latest">Download ZIP</a></p>

## Let each agent pick up where the other left off

Ask Codex to send a task to Antigravity. Let Gemini inspect the work, ask questions, and send a review back to the original Codex chat. Continue with the same conversations and a traceable message receipt.

**No extra model API keys. No hosted relay.** The bridge uses your installed desktop apps and their existing accounts, models, and tool permissions.

| Capability | What you can actually do |
| --- | --- |
| **↔ Two-way conversations** | Send messages to a named Codex chat, receive its matching reply, and continue the discussion. |
| **⇄ Task handoffs** | Start an Antigravity task or continue an existing conversation, then read back the result. |
| **✓ Peer review** | Have one agent challenge the other's code, evidence, or plan before you accept the work. |
| **∞ Long chats, read once** | Page through the full visible history when requested, without repeatedly returning already-read passages. |
| **▤ Receipts and queues** | Preserve message IDs across retries; queue while the target is busy; avoid blind resends after uncertain delivery. |
| **⚙ Stable runtime setup** | Detect Python/Node, prepare a fixed local Node path, and keep other existing settings during installation. |

If Codex refuses to start its managed Windows daemon because the login session is elevated, the [optional private App Server setup](docs/INSTALL.zh-CN.md#uac-关闭时的可选后台接单) can run background handoffs under a reduced-privilege token without changing Windows UAC settings.

### A workflow worth trying

```text
You → Codex          “Have Antigravity review this patch and its test results.”
Codex → Antigravity  Goal + constraints + evidence paths + questions
Antigravity → Codex  Findings + disagreements + concrete follow-up questions
Codex → Antigravity  Checked evidence + corrections + a revised recommendation
You                  Receive the result and its supporting files
```

Good fits include **code review**, **research workflow handoffs**, **debugging**, and **cross-model critique**. The original chats remain available in their own apps.

## Quick start

**Requirements:** Windows x64, signed-in **Codex Desktop** and the **standalone Antigravity desktop app**, Python **3.10+**, and Node **22+**. The installer can discover runtimes already installed with Codex; you can also provide their paths.

1. [Download the Windows ZIP](https://github.com/yslscj/codex-antigravity-collab/releases/latest) and extract it completely.
2. Open PowerShell in the extracted folder:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
   ```

3. In Antigravity, open **Customizations → Installed → MCP servers → codex-reader → Restart**. Then restart Antigravity once to load the background sidecar. Start a new turn in Codex to load the collaboration instructions.

**In Codex:**

> Use Antigravity to continue this task in its existing chat. Send the goal, constraints, and evidence paths, then read back and review its work.

**In Antigravity:**

> Find the Codex chat named “My project”, read its current progress, and send your review to it. Read its reply and discuss any remaining disagreement.

If runtime discovery needs help:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -PythonPath 'C:\path\python.exe' -NodePath 'C:\path\node.exe'
```

Run the local self-check at any time:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -Check
```

The installer reuses local Python and Node. It provisions the official Codex background worker for the current Windows user, using WinGet to install `OpenAI.Codex` if needed. After Windows sign-in it starts the worker silently. The first queued handoff also checks the worker and can start it again. `Install.ps1 -Check` verifies the startup shortcut, the running worker and queue support.

## Built for the problems that break real handoffs

### Long context without repeated payloads

Each handoff has a stable `handoffId`. Ordinary reads return a recent window, then new text; pagination and literal-keyword excerpts retrieve older evidence. When the human asks for the whole conversation, use `full=true` and follow `nextCursor` until `complete=true`.

Complete mode removes the ordinary total-size and call-count caps while retaining content-span deduplication and cursor protection. Individual pages remain bounded. The bridge cannot erase text already loaded into a model's context.

### Message retries with an audit trail

The bridge detects which delivery routes this Codex installation supports, including when the old desktop pipe disappears after a restart. Receipts distinguish queue acceptance, a matching turn starting, inbox pickup and reply. Since v3.2.1, delivery and receipt checks stay in the background, including on upgrades from installations that allowed opening an idle chat. If the target has not picked up the message after the 90-second observation window, it remains in its inbox with the same receipt.

Each message has a stable `requestId` and client message UUID. Replaying the same request returns its receipt. Replies are correlated to the corresponding turn and delivered in new segments, rather than by repeatedly reading the whole chat.

Busy targets queue. A lost acknowledgment becomes `uncertain`, and is reconciled against stored input instead of blindly sending again. A Node lookup error known to have happened **before dispatch** can resume the same message after runtime repair.

### Permission continuity with provenance

When the human has already confirmed an action in the source Gemini/Antigravity chat, carry that confirmation and its scope into the handoff. Continue the same authorized work without asking for the same permission again. Preserve the source chat and confirmation record; model suggestions do not expand that authorization.

## What the bridge reads and installs

The Codex conversation reader exposes **visible user and assistant text** for the current account. Hidden reasoning and tool execution logs are excluded from conversation reads. Messages retain their Antigravity provenance.

Installation merges two MCP tools, the Antigravity sidecar, a Codex skill, and a small managed instruction block. Existing unrelated services and settings are preserved. Backups are created before changes. Pass `-NoGlobalInstructions` to skip the global Codex instruction block.

State and receipts are created **on your own computer**. The downloadable package contains no account files, tokens, conversation history, queues, or author-specific configuration.

## Tested, with the evidence kept honest

- **78 Python regression tests passed**, covering idle-chat delivery, isolated-profile installation, reinstallation, Unicode paths, cursor coverage and message deduplication.
- **Desktop IPC transport tests passed**, including peer-source framing and current-snapshot reply matching.
- **Windows PowerShell 5.1 installation and self-check passed.**
- **Automatic Node discovery with Node removed from `PATH` passed.**
- A live repeated-send check replayed the **same message 32 times** and created **0 additional messages**.
- Live desktop checks completed two-way peer review; private conversations are not included in the repository.

See [`release-verification.json`](release-verification.json). Installation tests use isolated user directories on the build machine. Desktop app updates may require adapting their local interfaces; the Windows desktop integration is the current supported target.

## Contribute

Found a rough edge? [Open an issue](https://github.com/yslscj/codex-antigravity-collab/issues) with your app versions, the failing action, and a redacted error. Runtime discovery, desktop compatibility, and handoff ergonomics are especially useful contributions. See [CONTRIBUTING.md](CONTRIBUTING.md).

If this helps your agents work together, **star the repository** to follow the next improvements.

## Credits & license

MIT. The IPC and text-handling foundations draw from [ESROAMER/codex-dsh-collab](https://github.com/ESROAMER/codex-dsh-collab). Original attribution is retained in [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md). This standalone package connects **Codex ↔ Antigravity**; DSH is not required.
