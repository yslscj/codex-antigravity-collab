import base64
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import codex_reader as reader
from local_codex_store import LocalCodexStore, UnsupportedStore

TARGET = 'c8e50914-c60a-5075-a6d7-1a6590d76077'


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        claims = {'sub': 'different-auth-subject', 'https://api.openai.com/auth': {'chatgpt_user_id': 'user-current'}}
        token = 'header.' + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=') + '.signature'
        (self.home / 'auth.json').write_text(json.dumps({'tokens': {'account_id': 'account-current', 'id_token': token}}))
        with closing(sqlite3.connect(self.home / 'state_5.sqlite')) as db:
            db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,name TEXT,archived INTEGER,updated_at INTEGER,created_at INTEGER,history_mode TEXT,creator_account_id TEXT,creator_user_id TEXT)')
            for ident, account, user, name, updated in [(TARGET, 'account-current', 'user-current', '规划 MoS₂–TiO₂ 计算流程', 10), ('other-account', 'account-other', 'user-current', '规划 MoS₂–TiO₂ 计算流程', 11), ('other-user', 'account-current', 'user-other', '规划 MoS₂–TiO₂ 计算流程', 12), ('second', 'account-current', 'user-current', '规划 MoS₂–TiO₂ 计算流程 2', 9)]:
                db.execute('INSERT INTO threads VALUES(?,?,0,?,1,?,?,?)', (ident, name, updated, 'paginated', account, user))
            db.commit()
        with closing(sqlite3.connect(self.home / 'thread_history_1.sqlite')) as db:
            db.execute('CREATE TABLE thread_turns(thread_id TEXT,turn_id TEXT,rollout_ordinal INTEGER,status TEXT)')
            db.execute('CREATE TABLE thread_items(thread_id TEXT,turn_id TEXT,item_id TEXT,rollout_ordinal INTEGER,item_type TEXT,item_json TEXT)')
            for n in range(3):
                db.execute('INSERT INTO thread_turns VALUES(?,?,?,?)', (TARGET, 'turn'+str(n), 10*n, 'completed'))
                for kind, ident, ordinal, item in [('userMessage', 'u'+str(n), 10*n+1, {'type':'userMessage','id':'u'+str(n),'content':[{'type':'text','text':'用户 '+str(n)}]}), ('reasoning','hidden'+str(n),10*n+2,{'type':'reasoning','text':'never returned'}), ('agentMessage','a'+str(n),10*n+3,{'type':'agentMessage','id':'a'+str(n),'text':'助手 '+str(n)})]:
                    db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?)', (TARGET,'turn'+str(n),ident,ordinal,kind,json.dumps(item)))
            db.commit()
        self.store = LocalCodexStore(self.home)

    def tearDown(self):
        self.temp.cleanup()

    def test_normalized_title_and_account_scope(self):
        result = self.store.listing({'searchTerm':'规划 MoS2-TiO2 计算流程','limit':10})
        self.assertEqual([r['id'] for r in result['data']], [TARGET,'second'])
        with self.assertRaises(ValueError):
            self.store.turns({'threadId':'other-user'})

    def test_both_cursor_types_no_duplicate_or_skip(self):
        first = self.store.listing({'searchTerm':'规划','limit':1})
        second = self.store.listing({'searchTerm':'规划','limit':1,'cursor':first['nextCursor']})
        self.assertEqual(second['data'][0]['id'], 'second')
        read = self.store.turns({'threadId':TARGET,'limit':2})
        older = self.store.turns({'threadId':TARGET,'limit':2,'cursor':read['nextCursor']})
        self.assertEqual([t['id'] for t in read['data']+older['data']], ['turn2','turn1','turn0'])
        self.assertTrue(all(i['type'] in {'userMessage','agentMessage'} for t in read['data'] for i in t['items']))
        with self.assertRaises(ValueError):
            self.store.listing({'searchTerm':'other','cursor':first['nextCursor']})

    def test_database_connections_are_readonly(self):
        with self.store.connect(self.home / 'state_5.sqlite') as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute('DELETE FROM threads')

    def test_local_backend_never_launches_app_server(self):
        with patch.object(reader, 'LocalCodexStore', return_value=self.store), patch.object(reader, 'RpcReader', side_effect=AssertionError('must not launch')):
            with reader.Reader() as client:
                self.assertEqual(client.call('thread/list', {'searchTerm':'MoS2-TiO2'})['data'][0]['id'],TARGET)
                self.assertTrue(client.call('thread/turns/list', {'threadId':TARGET})['data'])

    def test_only_one_bounded_fallback(self):
        class Fallback:
            starts=0
            def __enter__(self):
                Fallback.starts+=1
                return self
            def call(self,method,params):
                return {'data':[]}
            def __exit__(self,*_):
                pass
        with patch.object(reader, 'LocalCodexStore', side_effect=UnsupportedStore('old schema')), patch.object(reader, 'RpcReader', Fallback):
            with reader.Reader() as client:
                client.call('thread/list',{})
                client.call('thread/turns/list',{'threadId':TARGET})
        self.assertEqual(Fallback.starts,1)

    def test_account_switch_is_not_cached(self):
        auth = json.loads((self.home/'auth.json').read_text())
        auth['tokens']['account_id']='account-other'
        (self.home/'auth.json').write_text(json.dumps(auth))
        switched=LocalCodexStore(self.home)
        self.assertEqual([r['id'] for r in switched.listing({'searchTerm':'规划'})['data']],['other-account'])


if __name__=='__main__':
    unittest.main(verbosity=2)
