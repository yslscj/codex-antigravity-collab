"""Receive Antigravity peer data in the current Codex chat."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from codex_messaging import IDENT, ROOT, UUID, Outbox
from codex_reader import redact
from local_codex_store import LocalCodexStore


def database():
    if os.environ.get('CODEX_MESSAGING_STATE'):
        return Path(os.environ['CODEX_MESSAGING_STATE'])
    config = Path.home()/'.gemini/config/mcp_config.json'
    if config.is_file():
        server = json.loads(config.read_text(encoding='utf-8-sig')).get('mcpServers', {}).get('codex-reader', {})
        configured = server.get('env', {}).get('CODEX_MESSAGING_STATE')
        if configured:
            return Path(configured)
    return ROOT/'message-outbox.sqlite3'


def receive(box, thread, request=None, delivery=None):
    box.store_factory().thread(thread)
    with box.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        ready = ' AND (interrupt_turn IS NULL OR interrupt_confirmed=1)'
        if delivery:
            if not UUID.fullmatch(delivery):
                raise ValueError('Invalid delivery UUID.')
            row = db.execute("SELECT * FROM outbox WHERE thread=? AND message_id=? AND state='inbox'"+ready,(thread,delivery)).fetchone()
        elif request:
            row = db.execute("SELECT * FROM outbox WHERE thread=? AND request=? AND state IN ('inbox','inbox_read')"+ready,
                             (thread, request)).fetchone()
        else:
            row = db.execute("SELECT * FROM outbox WHERE thread=? AND state='inbox'"+ready+" ORDER BY created,request LIMIT 1",
                             (thread,)).fetchone()
        if row is None:
            return {'status': 'empty'}
        envelope = json.loads(row['envelope'])
        db.execute("""UPDATE outbox SET state='inbox_read',updated=?,
                   notify_state=CASE WHEN notify_state IN ('pending','waiting_for_transport') THEN 'already_picked_up' ELSE notify_state END
                   WHERE request=?""",(time.time(),row['request']))
        return {'status':'received', 'source':'Antigravity', 'sourceSessionId':row['source'],
                'handoffId':row['scope'], 'requestId':row['request'], 'threadId':thread,
                'replyTo':envelope.get('replyTo'), 'peerMessage':envelope['message']}


def respond(box, thread, request, text):
    if not IDENT.fullmatch(request) or not text.strip() or len(text)>12000:
        raise ValueError('Expected a request ID and a nonempty reply of up to 12000 characters.')
    box.store_factory().thread(thread)
    text = redact(text)
    with box.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT state,reply_text FROM outbox WHERE thread=? AND request=?', (thread,request)).fetchone()
        if row and row['state']=='inbox_replied' and row['reply_text']==text:
            return {'status':'already_replied','requestId':request}
        if not row or row['state'] != 'inbox_read':
            raise ValueError('This chat has no open, received message with that ID.')
        db.execute("UPDATE outbox SET state='inbox_replied',reply_text=?,reply_offset=0,updated=? WHERE request=?",
                   (text,time.time(),request))
    return {'status':'replied','requestId':request}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action',required=True)
    choice=commands.add_parser('receive').add_mutually_exclusive_group()
    choice.add_argument('--request-id', help='Recover one already claimed, unanswered message.')
    choice.add_argument('--delivery-id', help='Claim exactly the unread message named by a native notification.')
    commands.add_parser('reply').add_argument('request_id')
    args = parser.parse_args()
    thread = os.environ.get('CODEX_THREAD_ID') or os.environ.get('CODEX_SESSION_ID','')
    if not UUID.fullmatch(thread):
        raise ValueError('Run this helper from the receiving Codex chat.')
    path = database()
    if not path.is_file():
        raise ValueError('The configured collaboration database is missing.')
    box = Outbox(path, LocalCodexStore)
    if args.action=='receive':
        result = receive(box, thread, args.request_id, args.delivery_id)
    else:
        result = respond(box, thread, args.request_id, sys.stdin.read(12001))
    print(json.dumps(result,ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, RuntimeError) as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(1)
