"""Read current-account titles and visible history from Codex's local projections.

All database connections use mode=ro and query_only. Unsupported schemas fall
back to the bounded official app-server reader; no migrations are performed.
"""
import base64
import contextlib
import hashlib
import heapq
import json
import os
from pathlib import Path
import sqlite3
import time
import unicodedata


class UnsupportedStore(RuntimeError):
    pass


def normalize_title(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    text = text.translate(str.maketrans({c: '-' for c in '–—−‐‑﹘'}))
    return ' '.join(text.split())


def pack_cursor(kind, query, anchor):
    value = json.dumps({'kind': kind, 'query': query, 'anchor': anchor}, separators=(',', ':'))
    return 'local-v1:' + base64.urlsafe_b64encode(value.encode()).decode().rstrip('=')


def unpack_cursor(token, kind, query):
    try:
        prefix, encoded = token.split(':', 1)
        data = json.loads(base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)))
        if prefix != 'local-v1' or data['kind'] != kind or data['query'] != query or type(data['anchor']) is not int or data['anchor'] < 0:
            raise ValueError()
        return data['anchor']
    except Exception:
        raise ValueError('Cursor belongs to a different query or backend. Search again without that cursor.') from None


class LocalCodexStore:
    def __init__(self, home=None):
        self.home = Path(home or os.environ.get('CODEX_HOME') or (Path.home() / '.codex'))
        self.state = self.latest('state')
        self.history = self.latest('thread_history', required=False)
        try:
            auth = json.loads((self.home / 'auth.json').read_text(encoding='utf-8-sig'))
            self.account_id = auth.get('tokens', {}).get('account_id')
            token = auth.get('tokens', {}).get('id_token', '')
            payload = token.split('.')[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
            identity = claims.get('https://api.openai.com/auth', {})
            self.user_id = identity.get('chatgpt_user_id') or identity.get('user_id')
        except (OSError, ValueError, IndexError, TypeError):
            raise UnsupportedStore('Current account identity unavailable for local lookup.') from None
        if not self.account_id or not self.user_id:
            raise UnsupportedStore('Current account identity unavailable for local lookup.')
        with self.connect(self.state) as db:
            columns = {r['name'] for r in db.execute('PRAGMA table_info(threads)')}
            self.label_sql = "COALESCE(NULLIF(TRIM(name),''), NULLIF(TRIM(title),''),'')" if 'title' in columns else "COALESCE(name,'')"
            required = {'id', 'name', 'archived', 'updated_at', 'created_at', 'history_mode', 'creator_account_id', 'creator_user_id'}
            if not required <= columns:
                raise UnsupportedStore('Local title index schema is not supported by this reader.')

    def latest(self, prefix, required=True):
        paths = []
        for path in self.home.glob(prefix + '_*.sqlite'):
            number = path.stem.removeprefix(prefix + '_')
            if number.isdigit():
                paths.append((int(number), path))
        if paths:
            return max(paths)[1]
        if required:
            raise UnsupportedStore('Codex local title index is not available.')
        return None

    @contextlib.contextmanager
    def connect(self, path):
        if path is None:
            raise UnsupportedStore('Codex local history index is not available.')
        db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)
        db.row_factory = sqlite3.Row
        deadline = time.monotonic() + 3
        try:
            db.execute('PRAGMA query_only=ON')
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
            yield db
        finally:
            db.close()

    def thread(self, thread_id):
        with self.connect(self.state) as db:
            row = db.execute('SELECT id,'+self.label_sql+' AS name,history_mode,archived FROM threads WHERE id=? AND creator_account_id=? AND creator_user_id=?', (thread_id, self.account_id, self.user_id)).fetchone()
        if not row:
            raise ValueError('No chat with this ID belongs to the current Codex account.')
        return row

    def listing(self, params):
        title = normalize_title(params.get('searchTerm') or '')
        archived = bool(params.get('archived', False))
        query = hashlib.sha256(json.dumps([title, archived, self.account_id, self.user_id], ensure_ascii=False).encode()).hexdigest()
        cursor = params.get('cursor')
        legacy = bool(cursor and cursor.startswith('local-v1:'))
        offset = unpack_cursor(cursor, 'search', query) if legacy else 0
        anchor = None
        if cursor and not legacy:
            try:
                prefix, payload = cursor.split(':', 1)
                scope, rank, name, ident = json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
                if prefix!='index-v2' or scope!=query or type(rank) is not int or not all(isinstance(v,str) for v in (name,ident)):
                    raise ValueError()
                anchor = (rank,name,ident)
            except (ValueError,TypeError):
                raise ValueError('Index cursor belongs to another search or account.') from None
        limit = min(int(params.get('limit', 10)), 30)
        with self.connect(self.state) as db:
            sql = 'SELECT id,'+self.label_sql+' AS name,updated_at,created_at FROM threads WHERE creator_account_id=? AND creator_user_id=? AND archived=?'
            rows = db.execute(sql + (' ORDER BY updated_at DESC,id DESC' if legacy else ''), (self.account_id,self.user_id,int(archived)))
            if legacy:
                matches = [r for r in rows if title in normalize_title(r['name'])]
                selected = matches[offset:offset+limit]
                next_cursor = pack_cursor('search',query,offset+limit) if offset+limit<len(matches) else None
            else:
                def candidates():
                    for row in rows:
                        name = normalize_title(row['name'])
                        if title and title!=row['id'] and not all(word in name for word in title.split()):
                            continue
                        rank = 0 if title in (name,row['id']) else 1 if name.startswith(title) else 2
                        # Unfiltered indexes use the immutable ID even when a chat is renamed.
                        key = (rank,name[:240],row['id']) if title else (0,'',row['id'])
                        if anchor is None or key > anchor:
                            yield key,row
                page = heapq.nsmallest(limit+1,candidates(),key=lambda pair:pair[0])
                selected = [row for _,row in page[:limit]]
                next_cursor = None
                if len(page)>limit:
                    payload=json.dumps([query,*page[limit-1][0]],ensure_ascii=False).encode()
                    next_cursor='index-v2:'+base64.urlsafe_b64encode(payload).decode().rstrip('=')
        result = [{'id': r['id'], 'name': r['name'], 'updatedAt': r['updated_at'], 'createdAt': r['created_at']} for r in selected]
        return {'data': result, 'nextCursor': next_cursor}

    def queued_notice_progress(self, thread_id, baseline, notice):
        """Read only recent user items after enqueue. Match the entire generated notice."""
        target = self.thread(thread_id)
        if target['archived'] or target['history_mode'] != 'paginated':
            return None, False
        with self.connect(self.history) as db:
            latest = db.execute('SELECT status FROM thread_turns WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1',
                                (thread_id,)).fetchone()
            items = db.execute("""SELECT turn_id,item_json FROM thread_items
                                  WHERE thread_id=? AND item_type='userMessage' AND rollout_ordinal>?
                                  ORDER BY rollout_ordinal DESC LIMIT 32""", (thread_id, baseline))
            for item in items:
                parts = json.loads(item['item_json']).get('content', [])
                if any(part.get('type')=='text' and part.get('text')==notice for part in parts):
                    return item['turn_id'], False
        return None, bool(latest and latest[0] in ('completed','failed','interrupted','cancelled','canceled'))

    def turns(self, params):
        thread_id = params['threadId']
        metadata = self.thread(thread_id)
        if metadata['history_mode'] != 'paginated':
            raise UnsupportedStore('This legacy chat needs the official app-server history reader.')
        if params.get('sortDirection', 'desc') != 'desc':
            raise UnsupportedStore('Only recent-first local history reads are supported.')
        query = hashlib.sha256((thread_id + self.account_id + self.user_id).encode()).hexdigest()
        anchor = unpack_cursor(params['cursor'], 'turns', query) if params.get('cursor') else None
        limit = min(int(params.get('limit', 8)), 20)
        with self.connect(self.history) as db:
            required_turns = {'thread_id', 'turn_id', 'rollout_ordinal', 'status'}
            required_items = {'thread_id', 'turn_id', 'item_id', 'rollout_ordinal', 'item_type', 'item_json'}
            if not required_turns <= {r['name'] for r in db.execute('PRAGMA table_info(thread_turns)')} or not required_items <= {r['name'] for r in db.execute('PRAGMA table_info(thread_items)')}:
                raise UnsupportedStore('Local history schema is not supported by this reader.')
            where = 'thread_id=?' + (' AND rollout_ordinal<?' if anchor is not None else '')
            values = [thread_id] + ([anchor] if anchor is not None else []) + [limit + 1]
            turns = db.execute('SELECT turn_id,rollout_ordinal,status FROM thread_turns WHERE ' + where + ' ORDER BY rollout_ordinal DESC LIMIT ?', values).fetchall()
            selected = turns[:limit]
            result = []
            for turn in selected:
                items = []
                # Filter in SQL before reading JSON: reasoning and tool records never enter this reader.
                for row in db.execute('SELECT item_json FROM thread_items WHERE thread_id=? AND turn_id=? AND item_type IN (?,?) ORDER BY rollout_ordinal ASC,item_id ASC', (thread_id, turn['turn_id'], 'userMessage', 'agentMessage')):
                    item = json.loads(row['item_json'])
                    if item.get('type') in {'userMessage', 'agentMessage'}:
                        items.append(item)
                result.append({'id': turn['turn_id'], 'status': turn['status'], 'items': items})
        return {'data': result, 'nextCursor': pack_cursor('turns', query, selected[-1]['rollout_ordinal']) if len(turns) > limit and selected else None}

    def call(self, method, params):
        if method == 'thread/list':
            return self.listing(params)
        if method == 'thread/turns/list':
            return self.turns(params)
        raise ValueError('Local store only permits title and visible-history reads.')
