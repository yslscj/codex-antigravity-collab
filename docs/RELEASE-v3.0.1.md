## Two AI desktops. One continuous workflow.

Let Codex and Gemini in Antigravity pick up each other's work, discuss findings, and send a review back to the original conversation.

### What you can do

- Send messages in both directions and read the matching reply.
- Hand off a task with its goal, constraints, evidence paths, and existing user authorization.
- Read a complete conversation in pages without repeatedly loading the same passages.
- Keep stable message IDs, receipts, and busy-target queues across retries.
- Install with one PowerShell command and a stable, detected Node runtime path.

**No extra model API keys. No hosted relay.** Uses your installed desktop apps and their existing accounts.

### Download and install

Download **Codex-Antigravity-Collab-v3.0.1-Windows.zip** below, extract it completely, then run in its folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1
```

Requires Windows x64, signed-in Codex Desktop and standalone Antigravity, Python 3.10+, and Node 22+. Runtimes are not bundled; the installer can discover existing installations. It makes no network downloads.

Restart the `codex-reader` MCP server and Antigravity after installation. Start a new turn in Codex to load the collaboration instructions.

### Verification

- 52 Python regression tests passed.
- Desktop IPC transport tests passed.
- Windows PowerShell 5.1 installation and self-check passed.
- Node discovery passed with Node removed from PATH.
- Replaying the same live message 32 times created 0 additional messages.

The package contains no personal conversations, account tokens, message queues, or runtime binaries. SHA256 checksum is attached beside the ZIP.

[简体中文](https://github.com/yslscj/codex-antigravity-collab/blob/main/README.zh-CN.md) · [Installation guide](https://github.com/yslscj/codex-antigravity-collab/blob/main/docs/INSTALL.zh-CN.md) · [Troubleshooting](https://github.com/yslscj/codex-antigravity-collab/blob/main/docs/TROUBLESHOOTING.md)

MIT licensed. Based in part on [ESROAMER/codex-dsh-collab](https://github.com/ESROAMER/codex-dsh-collab), with original attribution preserved.
