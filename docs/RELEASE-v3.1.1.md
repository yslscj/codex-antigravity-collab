# 3.1.1

The bridge selects delivery using the installed Codex CLI's capabilities. When a configured public control socket is stale or serves a different chat, the bridge checks the default public connection and verifies which server owns the target. Ordinary messages can use the native queue. Existing installations without native queue support retain their legacy route.

If no notification could be submitted, a fresh ordinary inbox message can recheck the connection after 5, 20 and 60 seconds. After a restart the bridge honors the saved deadline and drops expired retries after five minutes. A queue acknowledgment or an uncertain submission ends further dispatch attempts. Interrupt requests always target the observed turn and never enter this retry path.

Receipts report actual pickup separately from the initial wake attempt. A delayed desktop notification can arrive after the original message has already been answered.
