# Contributing

Useful contributions include desktop-version compatibility, reproducible delivery failures, runtime discovery, installer portability, and handoff ergonomics.

## Run checks on Windows

Use Python 3.10+ and Node 22+. From the repository root:

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = (Join-Path $PWD 'server')
$env:COLLAB_TEST_NODE = (Get-Command node).Source
python -m unittest discover -s tests -p 'test_*.py'
node tests/codex_peer_test.mjs
```

The installer tests use isolated user directories. They start an MCP handshake and inspect its tool definitions; they do not dispatch messages to live chats.

If you change packaged files, regenerate `SHA256SUMS.txt` with `python scripts/build_manifest.py` before running the installation tests. Avoid adding account files, local runtime binaries, state databases, chat transcripts, or generated logs to Git.

For a pull request, state the concrete failure, the changed behavior, and how you verified it. Preserve request identity across retries and keep peer provenance intact.
