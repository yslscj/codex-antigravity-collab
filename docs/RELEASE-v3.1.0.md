# 3.1.0

The conversation index lists current-account chat IDs and titles without opening transcripts. Search accepts a UUID or multiple title keywords. The unfiltered index uses a stable ID cursor across renames.

The bridge now tries a public Codex App Server connection or the installed Codex CLI queue when the legacy desktop pipe is missing. The native text queue carries a fixed notification with a delivery UUID. Peer text stays in the scoped inbox. A queue acknowledgement, pickup and reply have distinct receipts.

An unread notification with `wakeStatus: failed` or `unsupported` is already queued. The sender stops polling and the receipt gives a pickup instruction for the destination chat. The original receipt still returns the reply after pickup.

To interrupt an active turn, inspect the destination with `live`, then pass its exact `activeTurnId` as `interruptTurnId` on the authorized send. This requires access to the server that owns the live chat. The bridge checks the interruption result before releasing the replacement. On a desktop that only offers the text queue, normal messages can queue while remote interruption is unavailable.
