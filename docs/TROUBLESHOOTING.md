# Troubleshooting / 常见问题

## Node runtime unavailable

Run `Install.ps1 -Check`. The `CODEX_PEER_NODE` value in Antigravity's `codex-reader` MCP configuration must point to an existing `node.exe` version 22 or newer. Reinstall with `-NodePath 'C:\path\node.exe'` if needed, then restart the MCP service. Editing configuration on disk does not prove that an already-running service loaded it.

After repair, use the **original** request ID. A known pre-dispatch runtime failure can be resumed by receipt/wait. Do not generate new IDs for uncertain sends.

## Sidecar offline

The standalone Antigravity desktop must be open. Restart it once after first installation so the `codex-collab` sidecar is loaded. Run the skill's `health` command. Do not start `serve` manually as a substitute for the app's sidecar host.

## Target busy, closed, or not loaded

`queued` is not yet delivery. Keep the same request ID and use receipt/wait. Delivery and receipt checks run in the background. If no matching turn starts within the observation window, the message remains in the target inbox for later pickup.

## Gemini says the plugin is read-only

Conversation reads and writes are separate tools. Confirm that `codex-reader` exposes **both** `codex_conversations` and `codex_send_message`, and restart the service after upgrading. Search the exact destination title before sending.

## Complete conversation vs. duplicate context

When the human requests the whole conversation, set `full=true` throughout the same handoff and follow new `nextCursor` values until `complete=true`. Do not rotate `handoffId`, repeatedly reuse a consumed cursor, or submit the same whole-chat read to poll for a reply. Use message receipts for message replies.

## Source store or desktop compatibility errors

Run the self-check and include Codex/Antigravity versions in an issue. Local desktop APIs and projection formats can change. A source-read error is distinct from a context budget or a failed task in the other application.

## A message is queued but the chat stays idle

Run `Install.ps1 -Check` as the Windows user who installed the bridge. A configured installation checks the login shortcut, the local worker and `queue --resume`. Re-run the installer to restore a missing shortcut or stopped worker. For `not-configured`, run the default installer. Antigravity must be running to send or poll, and Codex needs valid account credentials. Use the original request ID to check pickup and reply.

If the managed daemon rejects the Windows terminal as elevated, `Install.ps1 -PrivateAppServer` is an opt-in alternative. It uses the locally installed Codex Desktop CLI and a current-user-only Unix socket. The worker is started with a reduced-privilege Windows token. See [setup and dependencies](INSTALL.zh-CN.md#uac-关闭时的可选后台接单). For a private worker that cannot start, check `state/private-app-server/server.log` under the bridge install directory.

## Before posting an issue

For a private login failure, run the private helper with the installation's Python interpreter and the same `-I -B` flags used by its shortcut to see the startup diagnostic on stderr. Python must load pywin32 from the selected environment. The MCP interpreter also needs websocket-client for live status and interruption. A directory rejected by the permissions check receives no diagnostic file.

Share the failing action, state, app versions, and redacted error. Remove conversation text, account files, authentication tokens, database files, and private server details. The self-check does not send chat messages:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1 -Check
```
