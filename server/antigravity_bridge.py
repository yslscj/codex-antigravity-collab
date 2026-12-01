"""Local Antigravity sidecar and command-line client. Uses the host's agentapi."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from uuid import UUID


APP = Path.home() / ".gemini/antigravity"
DATA = APP / "sidecar_data/codex-collab/data"


def uid(raw):
    return str(UUID(raw))


def database():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "bridge.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS health (id INTEGER PRIMARY KEY, seen REAL);
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, body TEXT,
            created REAL NOT NULL, state TEXT NOT NULL, result TEXT
        );
    """)
    return db


def health(db):
    row = db.execute("SELECT seen FROM health WHERE id=1").fetchone()
    return {"online": bool(row and time.time() - row[0] < 12)}


def command():
    shim = shutil.which("agentapi")
    if not shim:
        raise RuntimeError("Host did not supply agentapi")
    path = Path(shim)
    if path.suffix.lower() in (".bat", ".cmd"):
        # Invoke the exact executable in Google's launcher as argv. User text
        # must never reach cmd.exe, which would interpret shell metacharacters.
        match = re.fullmatch(r'\s*@echo off\s+"([^"\r\n]+\.exe)" agentapi %\*\s*',
                             path.read_text(encoding="utf-8-sig"), re.I)
        if not match or not Path(match[1]).is_absolute():
            raise RuntimeError("Unrecognized agentapi launcher")
        return [match[1], "agentapi"]
    return [str(path)]


def serve():
    if not os.getenv("ANTIGRAVITY_EXECUTABLE_DATA_DIR"):
        raise RuntimeError("Start this worker through the Antigravity sidecar host")
    db = database()
    while True:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR REPLACE INTO health VALUES(1,?)", (time.time(),))
            job = db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
            if job:
                if time.time() - job["created"] > 60:
                    db.execute("UPDATE jobs SET state='expired',body=NULL WHERE id=?", (job["id"],))
                    continue
                db.execute("UPDATE jobs SET state='dispatching',body=NULL WHERE id=?", (job["id"],))
        if not job:
            time.sleep(.4)
            continue
        body = json.loads(job["body"])
        try:
            op = body["op"]
            if op == "append":
                args = ["send-message", uid(body["session"]), body["text"]]
            elif op in ("new", "new_model"):
                args = ["new-conversation"]
                if op == "new_model":
                    args.append("--model=" + body["model"])
                args.extend(["--", body["text"]])
            elif op == "metadata":
                args = ["get-conversation-metadata", uid(body["session"])]
            else:
                raise ValueError("Unknown operation")
            # The host can update its launcher while a sidecar stays alive.
            # Resolve the current official launcher for each dispatch.
            run = subprocess.run(command() + args, shell=False, capture_output=True, timeout=45,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            result = (run.stdout + run.stderr).decode("utf-8", "replace").strip()
            state = "accepted" if run.returncode == 0 else "error"
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            result, state = type(exc).__name__, "uncertain"
        with db:
            db.execute("UPDATE jobs SET state=?,result=? WHERE id=?", (state, result, job["id"]))


def receipt(db, rid):
    row = db.execute("SELECT id,state,result FROM jobs WHERE id=?", (rid,)).fetchone()
    if not row:
        raise ValueError("Unknown request ID")
    return dict(row)


def submit(db, args):
    body = {"op": args.op}
    if args.op == "new" and args.model:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", args.model):
            raise ValueError("Expected a model tier or model identifier")
        body.update(op="new_model", model=args.model)
    if args.op != "new":
        body["session"] = args.session
    if args.op != "metadata":
        body["text"] = Path(args.file).read_text(encoding="utf-8-sig")
        if not body["text"].strip() or "\x00" in body["text"] or len(body["text"].encode("utf-16-le")) > 60000:
            raise ValueError("Expected a nonempty prompt within the Windows argument limit")
    raw = json.dumps(body, ensure_ascii=False)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT fingerprint FROM jobs WHERE id=?", (args.request_id,)).fetchone()
        if row and row[0] != digest:
            raise ValueError("Request ID already bound to a different operation")
        if not row:
            if not health(db)["online"]:
                raise ValueError("Antigravity sidecar offline")
            db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,NULL)",
                       (args.request_id, digest, raw, time.time(), "queued"))
    for _ in range(100):
        status = receipt(db, args.request_id)
        if status["state"] not in ("queued", "dispatching"):
            break
        time.sleep(.2)
    return status


def read(session, after):
    path = APP / "brain" / session / ".system_generated/logs/transcript.jsonl"
    messages = []
    cursor = -1
    with path.open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                break
            row = json.loads(line)
            index = row["step_index"]
            if index <= after:
                continue
            if row.get("status") in {"ERROR", "FAILED", "CANCELLED", "CANCELED", "SKIPPED"}:
                # Terminal tool failures must not hide later visible replies.
                cursor = index
                continue
            if row.get("status") != "DONE":
                if row.get('type') == 'GENERIC':
                    # Async/abandoned tool steps never contribute visible text.
                    # Their RUNNING marker must not hide later completed replies.
                    cursor = index
                    continue
                break
            cursor = index
            kind, content = row.get("type"), row.get("content")
            if kind == "USER_INPUT" and isinstance(content, str):
                text = content.partition("<USER_REQUEST>")[2].partition("</USER_REQUEST>")[0].strip()
                if text:
                    messages.append(dict(index=index, role="user", text=text))
            elif kind == "SYSTEM_MESSAGE" and isinstance(content, str):
                forwarded = re.search(
                    r"<SYSTEM_MESSAGE>\s*\[Message\] timestamp=\S+ sender=system "
                    r"priority=\S+ content=(.*?)\s*</SYSTEM_MESSAGE>\s*$", content, re.S)
                if forwarded:
                    messages.append(dict(index=index, role="notification", text=forwarded[1].strip()))
            elif kind == "PLANNER_RESPONSE" and isinstance(content, str) and content.strip():
                messages.append(dict(index=index, role="assistant", text=content.strip()))
    return dict(session=session, cursor=max(cursor, after), messages=messages)


def main():
    parser = argparse.ArgumentParser()
    subs = parser.add_subparsers(dest="op", required=True)
    for op in ("serve", "health", "new", "append", "read", "metadata", "receipt"):
        p = subs.add_parser(op)
        if op in ("append", "read", "metadata"):
            p.add_argument("session", type=uid)
        if op in ("new", "append", "metadata", "receipt"):
            p.add_argument("--request-id", required=True, type=uid)
        if op in ("new", "append"):
            p.add_argument("--file", required=True)
        if op == "new":
            p.add_argument("--model", help="Host model tier or exact model/effort variant ID")
        if op == "read":
            p.add_argument("--after", type=int, default=-1)
    args = parser.parse_args()
    if args.op == "serve":
        serve()
        return
    if args.op == "read":
        result = read(args.session, args.after)
    else:
        db = database()
        if args.op == "health":
            result = health(db)
        elif args.op == "receipt":
            result = receipt(db, args.request_id)
        else:
            result = submit(db, args)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
