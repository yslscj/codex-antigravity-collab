# v3.2.3 · Private Windows background handoffs

This release includes xdzhu's optional private App Server for Windows. An unopened Codex chat can receive a handoff through the same user's local socket. Antigravity retrieves the reply with the original request ID.

- The private login shortcut loads dependencies from the selected Python environment. The installer checks that the isolated interpreter can import pywin32.
- Live status and interruption check the private server for the requested thread and turn. They also support a chat that the desktop already owns.
- If the socket directory fails its permissions check, the launcher reports the error without writing into that directory.

The default installation continues to use the managed daemon. For private mode, follow the [Windows instructions](INSTALL.zh-CN.md#uac-关闭时的可选后台接单). Install both `pywin32` and `websocket-client` in the selected Python environment.
