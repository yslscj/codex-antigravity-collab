"""Durable, transactional delivery limits. No model/provider dependencies."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

MAX_BODY = 6000
TOTAL_BODY = 12000
MAX_WIRE = 8000
MAX_CALLS = 24
BLOCK_SECONDS = 60


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY, body INTEGER NOT NULL DEFAULT 0, calls INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS full_usage(scope TEXT PRIMARY KEY, body INTEGER NOT NULL DEFAULT 0, calls INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS discovered(scope TEXT, thread TEXT, archived INTEGER, PRIMARY KEY(scope,thread));
                CREATE TABLE IF NOT EXISTS live_turns(scope TEXT, thread TEXT, turn TEXT, PRIMARY KEY(scope,thread));
                CREATE TABLE IF NOT EXISTS baselines(scope TEXT, thread TEXT, message TEXT, length INTEGER, hash TEXT, PRIMARY KEY(scope,thread,message));
                CREATE TABLE IF NOT EXISTS spans(scope TEXT, thread TEXT, message TEXT, start INTEGER, end INTEGER, hash TEXT, PRIMARY KEY(scope,thread,message,start,end,hash));
                CREATE TABLE IF NOT EXISTS requests(scope TEXT, key TEXT, snapshot TEXT, result_id TEXT, streak INTEGER DEFAULT 0, blocked_until REAL DEFAULT 0, PRIMARY KEY(scope,key));
                CREATE TABLE IF NOT EXISTS continuations(token TEXT PRIMARY KEY, scope TEXT, thread TEXT, action TEXT, keyword TEXT, payload TEXT, next_token TEXT, consumed INTEGER DEFAULT 0);
            """)

    @contextlib.contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def transaction(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def enter(self, scope, key, full=False):
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO deliveries(id) VALUES(?)", (scope,))
            state = db.execute("SELECT * FROM deliveries WHERE id=?", (scope,)).fetchone()
            if full:
                db.execute("INSERT OR IGNORE INTO full_usage(scope) VALUES(?)", (scope,))
                db.execute("UPDATE full_usage SET calls=calls+1 WHERE scope=?", (scope,))
            else:
                db.execute("UPDATE deliveries SET calls=calls+1 WHERE id=?", (scope,))
            if not full and state["body"] >= TOTAL_BODY:
                return self.notice("budget_exhausted", state, stop=True)
            if not full and state["calls"] >= MAX_CALLS:
                return self.notice("call_limit", state, stop=True)
            previous = db.execute("SELECT * FROM requests WHERE scope=? AND key=?", (scope, key)).fetchone()
            if previous and previous["blocked_until"] > time.time():
                return {"status": "blocked_no_progress", "stop": True, "reference": previous["result_id"], "note": "Repeated unchanged request blocked. Do not retry in this turn; use the existing result."}
        return None

    @staticmethod
    def notice(status, state, stop=False):
        return {"status": status, "stop": stop, "bodyCharsUsed": state["body"], "bodyCharsLimit": TOTAL_BODY, "note": "Use the delivered text and its source references. A new handoff is for a new human task, not a retry."}

    def status(self, scope):
        with self.connect() as db:
            row = db.execute("SELECT * FROM deliveries WHERE id=?", (scope,)).fetchone()
            full = db.execute('SELECT body,calls FROM full_usage WHERE scope=?', (scope,)).fetchone()
            return {"status": "status", "handoffId": scope, "bodyCharsUsed": row["body"] if row else 0, "bodyCharsLimit": TOTAL_BODY, "callCount": row["calls"] if row else 0, "callLimit": MAX_CALLS, "perCallBodyLimit": MAX_BODY, "fullBodyCharsUsed": full['body'] if full else 0, "fullCallCount": full['calls'] if full else 0, "fullBodyCharsLimit": None, "fullCallLimit": None}

    def discovered(self, scope, thread):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM discovered WHERE scope=? AND thread=?", (scope, thread)).fetchone() is not None

    def observe_turn(self,scope,thread,turn):
        with self.transaction() as db:
            db.execute('INSERT OR REPLACE INTO live_turns VALUES(?,?,?)',(scope,thread,turn))

    def observed_turn(self,scope,thread,turn):
        with self.connect() as db:
            return db.execute('SELECT 1 FROM live_turns WHERE scope=? AND thread=? AND turn=?',(scope,thread,turn)).fetchone() is not None

    def cursor(self, token, scope, thread, action, keyword):
        with self.connect() as db:
            row = db.execute("SELECT * FROM continuations WHERE token=?", (token,)).fetchone()
            allowed_actions = {action, action.removesuffix(':full')} if action.endswith(':full') else {action}
            if not row or (row["scope"], row["thread"], row["keyword"]) != (scope, thread, keyword) or row['action'] not in allowed_actions:
                raise ValueError("Cursor does not belong to this handoff, chat, action and keyword.")
            if row["consumed"]:
                return {"consumed": True, "nextCursor": row["next_token"]}
            return json.loads(row["payload"])

    def search(self, scope, key, value, full=False):
        snapshot = digest(encoded(value))
        with self.transaction() as db:
            state = db.execute("SELECT * FROM deliveries WHERE id=?", (scope,)).fetchone()
            previous = db.execute("SELECT * FROM requests WHERE scope=? AND key=?", (scope, key)).fetchone()
            if previous and previous["snapshot"] == snapshot:
                return self.no_progress(db, scope, key, previous)
            result_id = uuid.uuid4().hex
            result = {"status": "ok", "resultId": result_id, **value}
            size = len(encoded(value))
            if not full and state["body"] + size > TOTAL_BODY:
                return self.notice("budget_exhausted", state, stop=True)
            for chat in value["chats"]:
                db.execute("INSERT OR REPLACE INTO discovered VALUES(?,?,?)", (scope, chat["threadId"], int(chat["archived"])))
            db.execute("UPDATE full_usage SET body=body+? WHERE scope=?" if full else "UPDATE deliveries SET body=body+? WHERE id=?", (size, scope))
            self.record(db, scope, key, snapshot, result_id)
            return result

    @staticmethod
    def record(db, scope, key, snapshot, result_id):
        db.execute("INSERT OR REPLACE INTO requests VALUES(?,?,?,?,0,0)", (scope, key, snapshot, result_id))

    @staticmethod
    def no_progress(db, scope, key, previous):
        streak = previous["streak"] + 1
        blocked = streak >= 3
        db.execute("UPDATE requests SET streak=?,blocked_until=? WHERE scope=? AND key=?", (streak, time.time() + BLOCK_SECONDS if blocked else 0, scope, key))
        return {"status": "blocked_no_progress" if blocked else "unchanged", "stop": True, "reference": previous["result_id"], "note": "No new text. Use the previous result; do not repeat this request."}

    def error(self, scope, key, error):
        with self.transaction() as db:
            prior = db.execute("SELECT * FROM requests WHERE scope=? AND key=?", (scope, key)).fetchone()
            fingerprint = "error:" + digest(error)
            if prior and prior["snapshot"] == fingerprint:
                return self.no_progress(db, scope, key, prior)
            result_id = uuid.uuid4().hex
            self.record(db, scope, key, fingerprint, result_id)
            return {"status": "source_error", "stop": True, "resultId": result_id, "message": error[:500], "note": "Resolve the source error; do not retry unchanged arguments."}

    @staticmethod
    def uncovered(db, scope, thread, message, text, start, end):
        intervals = [(start, end)]
        rows = db.execute("SELECT start,end,hash FROM spans WHERE scope=? AND thread=? AND message=?", (scope, thread, message))
        for row in rows:
            a, b = row["start"], row["end"]
            if b > len(text) or digest(text[a:b]) != row["hash"]:
                continue
            intervals = [(x, y) for left, right in intervals for x, y in ((left, min(right, a)), (max(left, b), right)) if x < y]
        return intervals

    def deliver(self, scope, key, thread, action, messages, provider_cursor, max_chars, *, keyword="", cursor_token=None, head=False, full=False):
        """messages are chronological. Full text stays local; only selected spans leave."""
        with self.transaction() as db:
            state = db.execute("SELECT * FROM deliveries WHERE id=?", (scope,)).fetchone()
            if not full and state["body"] >= TOTAL_BODY:
                return self.notice("budget_exhausted", state, stop=True)
            # A cursor is consumed atomically with budget and content accounting.
            if cursor_token:
                c = db.execute("SELECT consumed,next_token FROM continuations WHERE token=?", (cursor_token,)).fetchone()
                if c and c["consumed"]:
                    return {"status": "unchanged", "stop": True, "nextCursor": c["next_token"], "note": "This page was already delivered."}
            candidates = []
            for index, message in reversed(list(enumerate(messages))):
                text, message_id = message["text"], message["id"]
                start, end = message.get("start", 0), message.get("end", len(text))
                baseline = db.execute("SELECT length,hash FROM baselines WHERE scope=? AND thread=? AND message=?", (scope, thread, message_id)).fetchone() if head else None
                if baseline:
                    if len(text) == baseline["length"] and digest(text) == baseline["hash"]:
                        continue
                    if len(text) >= baseline["length"] and digest(text[:baseline["length"]]) == baseline["hash"]:
                        start = max(start, baseline["length"])
                for left, right in reversed(self.uncovered(db, scope, thread, message_id, text, start, end)):
                    candidates.append((index, message, left, right))
            snapshot = digest(encoded([(m["id"], digest(m["text"])) for m in messages]) + str(provider_cursor))
            previous = db.execute("SELECT * FROM requests WHERE scope=? AND key=?", (scope, key)).fetchone()
            if not candidates and previous:
                return self.no_progress(db, scope, key, previous)
            budget = min(max_chars, MAX_BODY) if full else min(max_chars, MAX_BODY, TOTAL_BODY - state["body"])
            output, pending, delivered, used = [], [], [], 0
            for index, message, left, right in candidates:
                room = budget - used
                if room <= 0:
                    pending.append((index, {**message, "start": left, "end": right}))
                    continue
                begin = max(left, right - room)
                piece = {"id": message["id"], "role": message["role"], "text": message["text"][begin:right], "start": begin, "end": right}
                if begin > 0 or right < len(message["text"]):
                    piece["partial"] = True
                # Reserve room for metadata and stop long chains of tiny messages.
                while len(encoded(output + [piece])) > MAX_WIRE - 1200 and begin < right:
                    excess = len(encoded(output + [piece])) - (MAX_WIRE - 1200)
                    begin = min(right, begin + max(1, (excess + 1) // 2))
                    piece.update(text=message["text"][begin:right], start=begin, partial=True)
                if begin == right:
                    pending.append((index, {**message, "start": left, "end": right}))
                    continue
                output.append(piece)
                used += len(piece["text"])
                delivered.append((message["id"], begin, right, digest(piece["text"])))
                if begin > left:
                    pending.append((index, {**message, "start": left, "end": begin}))
            next_token = None
            if pending or provider_cursor:
                next_token = uuid.uuid4().hex
                pending.sort(key=lambda pair: (pair[0], pair[1].get("start", 0)))
                payload = {"messages": [m for _, m in pending], "providerCursor": provider_cursor}
                db.execute("INSERT INTO continuations VALUES(?,?,?,?,?,?,NULL,0)", (next_token, scope, thread, action + (':full' if full else ''), keyword, encoded(payload)))
            if cursor_token:
                db.execute("UPDATE continuations SET consumed=1,next_token=? WHERE token=?", (next_token, cursor_token))
            if head:
                for message in messages:
                    db.execute("INSERT OR REPLACE INTO baselines VALUES(?,?,?,?,?)", (scope, thread, message["id"], len(message["text"]), digest(message["text"])))
            for message_id, start, end, fingerprint in delivered:
                db.execute("INSERT OR IGNORE INTO spans VALUES(?,?,?,?,?,?)", (scope, thread, message_id, start, end, fingerprint))
            db.execute("UPDATE full_usage SET body=body+? WHERE scope=?" if full else "UPDATE deliveries SET body=body+? WHERE id=?", (used, scope))
            result_id = uuid.uuid4().hex
            self.record(db, scope, key, snapshot, result_id)
            output.reverse()
            scan_more = (action == 'excerpt' or full) and not output and bool(next_token)
            result = {"status": "ok" if output else "scan_more" if scan_more else "unchanged", "resultId": result_id, "threadId": thread, "messages" if action == "read" else "matches": output, "nextCursor": next_token, "bodyCharsReturned": used, "bodyCharsUsed": state["body"] + used, "bodyCharsLimit": TOTAL_BODY, "mode": "delta" if head and previous else "window", "truncatedBefore": bool(next_token), "stop": (not output and not scan_more) or state["body"] + used >= TOTAL_BODY, "note": "Only new text is returned. Cursor retrieves older undelivered text; do not reread unchanged pages or create a new handoff for a retry."}
            if full:
                full_state = db.execute('SELECT body FROM full_usage WHERE scope=?', (scope,)).fetchone()
                result.update(bodyCharsUsed=full_state['body'], bodyCharsLimit=None, mode='full_unique', stop=not output and not scan_more, complete=next_token is None)
            if len(encoded(result)) > MAX_WIRE:
                raise RuntimeError("Internal response size cap exceeded; transaction rolled back.")
            return result
