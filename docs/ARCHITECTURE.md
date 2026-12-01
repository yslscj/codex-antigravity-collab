# How the bridge works

```mermaid
flowchart LR
    C[Codex Desktop] -->|task + stable request ID| Q[Local sidecar queue]
    Q -->|official agentapi| A[Antigravity Desktop]
    A -->|MCP search / read| R[Current-account visible chat reader]
    A -->|MCP send / receipt| O[Persistent message outbox]
    O -->|local desktop IPC| C
    C -->|matching completed reply| O
    O -->|new reply segments| A
```

## Codex → Antigravity

The installed Codex skill calls `antigravity_bridge.py`. A local SQLite queue carries stable requests to the sidecar hosted by Antigravity. The sidecar resolves the current official `agentapi` launcher for each dispatch. Existing conversations are continued by UUID; their model settings are retained.

Visible Antigravity transcript reads advance a cursor. Completed tool failures and asynchronous `GENERIC` markers do not hide later completed assistant replies. Incomplete visible assistant responses remain unread until complete.

## Antigravity → Codex

`codex_conversations` searches current-account titles and reads visible user/assistant messages. `local_codex_store.py` uses read-only local database connections; an unsupported local store can fall back once to a bounded official app-server reader.

`codex_send_message` uses a persistent outbox and the existing desktop IPC protocol. Messages are framed as peer app input, with an independent Antigravity source ID. The target chat keeps its own model and settings.

Sending and receipt retrieval subscribe to the **current desktop snapshot**, rather than first loading complete history. Reply matching uses the stable client message UUID or the peer-source marker. This handles a live turn arriving before a local SQL projection catches up.

## State and replay behavior

| State or action | Behavior |
| --- | --- |
| Same request ID and body | Return the existing receipt. |
| Same ID with different body | Reject the conflicting request. |
| Target busy | Keep the message queued; do not interrupt it. |
| Acknowledgment lost | Mark `uncertain`; reconcile persisted input, without blind resend. |
| Runtime lookup failed before dispatch | After repair, an explicit receipt/wait can resume the same message UUID. |
| Reply already delivered | Return status rather than the same text again. |

Reading deduplication is scoped to a stable handoff and content spans. Full reads keep per-page bounds and cursor checks while lifting ordinary total-size/call caps. Model context management remains the responsibility of the receiving desktop application.

## Files

- `server/codex_reader.py`: MCP entry point and conversation reads.
- `server/codex_messaging.py`: persistent outbox, runtime selection, receipts.
- `server/codex-peer.mjs`: desktop IPC and peer-message framing.
- `server/delivery_guard.py`: budgets, cursor binding, delivered-span tracking.
- `server/local_codex_store.py`: current-account read-only projections.
- `server/antigravity_bridge.py`: sidecar queue and visible transcript reader.
- `install.py`: portable installer, backups, merges, and self-check.
