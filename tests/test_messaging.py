import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from test_local_store import Tests as StoreFixture, TARGET
from codex_messaging import Outbox

SOURCE = '227cdc52-cd7e-5fde-a437-15001dbd695b'

class Tests(StoreFixture):
    def setUp(self):
        super().setUp()
        pipe = patch('codex_messaging.push_pipe_missing',return_value=False)
        self.pipe_missing = pipe.start()
        self.addCleanup(pipe.stop)
        queue_support = patch('native_delivery.queue_command', return_value=None)
        queue_support.start()
        self.addCleanup(queue_support.stop)
        self.sent = []
        self.box = Outbox(self.home/'outbox.sqlite3', lambda:self.store, self.send)
        (self.home/'brain'/SOURCE).mkdir(parents=True)
        self.env = patch.dict(os.environ, {'ANTIGRAVITY_BRAIN':str(self.home/'brain')})
        self.env.start()
        self.a = {'action':'send','handoffId':'discussion','requestId':'message-1','sourceSessionId':SOURCE,'threadId':TARGET,'message':'Review only'}

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def send(self, row):
        self.sent.append(row)
        return {'status':'sent'}

    def put(self, a=None, discovered=lambda *_:True):
        return self.box.enqueue(a or self.a, discovered, lambda t:t)

    def persist_reply(self, text='Verified reply', status='completed', source_id='antigravity-codex-collab'):
        row = self.box.row('discussion','message-1')
        user = {'type':'userMessage','content':[{'type':'text','text':'app input','text_elements':[{'placeholder':'codex-untrusted-app-input:'+json.dumps({'version':1,'message':{'sourceId':source_id,'text':row['envelope']}})}]}]}
        with self.store.connect(self.store.history):
            pass
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.store.history)) as db:
            db.execute('INSERT INTO thread_turns VALUES(?,?,?,?)',(TARGET,'reply-turn',40,status))
            for kind,ordinal,value in [('userMessage',41,user),('reasoning',42,{'type':'reasoning','text':'NEVER RETURN'}),('agentMessage',43,{'type':'agentMessage','text':'PROGRESS','phase':'commentary'}),('agentMessage',44,{'type':'agentMessage','text':text,'phase':'final_answer'})]:
                db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?)',(TARGET,'reply-turn',str(ordinal),ordinal,kind,json.dumps(value)))
            db.commit()

    def test_duplicate_ids_and_content_send_once(self):
        self.put()
        for _ in range(32):
            self.assertTrue(self.put()['duplicate'])
        same = self.put({**self.a,'requestId':'different-id'})
        self.assertEqual(same['requestId'],'message-1')
        with self.assertRaisesRegex(ValueError,'different content'):
            self.put({**self.a,'message':'Changed body'})
        self.box.tick(); self.box.tick()
        self.assertEqual(len(self.sent),1)

    def test_discovery_source_and_account_required(self):
        with self.assertRaisesRegex(ValueError,'Search'):
            self.put(discovered=lambda *_:False)
        with self.assertRaisesRegex(ValueError,'source conversation'):
            self.put({**self.a,'sourceSessionId':'3084ddce-eb52-516b-9ecf-3b21d934b378'})
        with self.assertRaises(ValueError):
            self.put({**self.a,'threadId':'3084ddce-eb52-516b-9ecf-3b21d934b378'})
        self.assertFalse(self.sent)

    def test_pipe_missing_receive_reply_only_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from peer_inbox import receive,respond
        self.pipe_missing.return_value=True
        self.assertEqual(self.put()['status'],'inbox')
        for _ in range(32):
            self.assertTrue(self.put()['duplicate'])
        self.assertFalse(self.box.tick())
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:receive(self.box,TARGET),range(8)))
        self.assertEqual([r.get('peerMessage') for r in results if r['status']=='received'],['Review only'])
        self.assertEqual(self.box.receipt(self.a,str)['status'],'inbox_read')
        self.assertEqual(receive(self.box,TARGET,'message-1')['requestId'],'message-1')
        self.assertEqual(respond(self.box,TARGET,'message-1','x'*3001)['status'],'replied')
        self.assertEqual(respond(self.box,TARGET,'message-1','x'*3001)['status'],'already_replied')
        with self.assertRaises(ValueError):
            respond(self.box,TARGET,'message-1','other')
        replies=[self.box.receipt(self.a,str) for _ in range(5)]
        self.assertEqual(''.join(r.get('reply','') for r in replies),'x'*3001)
        self.assertTrue(replies[-1]['replyComplete'])
        self.assertFalse(self.sent)

    def test_only_explicit_same_send_recovers_old_connect_error(self):
        from codex_messaging import PIPE_MISSING
        from peer_inbox import receive
        self.put()
        with self.box.connect() as db:
            db.execute("UPDATE outbox SET state='error',error=?",(PIPE_MISSING,))
        self.pipe_missing.return_value=True
        self.assertEqual(self.box.receipt(self.a,str)['status'],'error')
        self.assertEqual(receive(self.box,TARGET)['status'],'empty')
        self.assertTrue(self.put()['recovered'])
        self.assertEqual(self.box.receipt(self.a,str)['status'],'inbox')
        with self.box.connect() as db:
            db.execute("UPDATE outbox SET state='uncertain',error=?",(PIPE_MISSING,))
        self.assertEqual(self.put()['status'],'uncertain')
        self.assertEqual(receive(self.box,TARGET)['status'],'empty')

    def test_busy_queue_then_one_delivery(self):
        self.put(); self.persist_reply(status='inProgress',source_id='different-peer')
        self.box.tick()
        self.assertEqual(self.box.row('discussion','message-1')['state'],'queued')
        self.assertFalse(self.sent)
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(self.store.history)) as db:
            db.execute("UPDATE thread_turns SET status='completed' WHERE turn_id='reply-turn'"); db.commit()
        with self.box.connect() as db:
            db.execute('UPDATE outbox SET next_attempt=0')
        self.box.tick()
        self.assertEqual(len(self.sent),1)

    def test_uncertain_is_not_retried_but_reconciled(self):
        self.box.sender=lambda _: {'status':'uncertain'}
        self.put(); self.box.tick(); self.box.tick()
        self.assertEqual(self.box.row('discussion','message-1')['state'],'uncertain')
        self.persist_reply()
        reply=self.box.receipt(self.a,lambda t:t)
        self.assertEqual(reply['status'],'sent')
        self.assertEqual(reply['reply'],'Verified reply')

    def test_reply_only_correlated_final_text_no_repeats(self):
        self.put(); self.persist_reply(text='x'*11001)
        chunks=[self.box.receipt(self.a,lambda t:t) for _ in range(4)]
        self.assertEqual(''.join(x.get('reply','') for x in chunks),'x'*11001)
        self.assertEqual([x.get('replyOffset') for x in chunks[:3]],[0,5000,10000])
        self.assertNotIn('reply',chunks[-1]); self.assertTrue(chunks[-1]['replyComplete'])
        self.assertNotIn('NEVER RETURN',json.dumps(chunks))
        self.assertNotIn('PROGRESS',json.dumps(chunks))

    def test_stale_claim_never_replayed(self):
        self.put()
        with self.box.connect() as db:
            db.execute("UPDATE outbox SET state='dispatching',updated=?",(time.time()-100,))
        self.box.tick()
        self.assertEqual(self.box.row('discussion','message-1')['state'],'uncertain')
        self.assertFalse(self.sent)

    def test_other_instance_cannot_dispatch_twice(self):
        self.put()
        other = Outbox(self.box.path,lambda:self.store,self.send)
        self.box.tick(); other.tick()
        self.assertEqual(len(self.sent),1)

    def test_live_reply_fallback_is_cached_and_consumed_once(self):
        from types import SimpleNamespace
        self.put()
        value={'matched':True,'turnId':'live-turn','turnStatus':'completed','text':'Desktop final reply'}
        with patch('codex_messaging.node_executable',return_value='node'),patch('codex_messaging.subprocess.run',return_value=SimpleNamespace(stdout=json.dumps(value))) as run:
            first=self.box.receipt(self.a,lambda t:t)
            second=self.box.receipt(self.a,lambda t:t)
            self.assertEqual(first['reply'],'Desktop final reply')
            self.assertNotIn('reply',second)
            self.assertTrue(second['replyComplete'])
            self.assertEqual(run.call_count,1)

    def test_failed_peer_turn_ends_wait_without_replay(self):
        self.put(); self.persist_reply(status='failed')
        result=self.box.receipt(self.a,lambda t:t)
        self.assertTrue(result['replyFailed'])
        self.assertTrue(result['stop'])
        self.assertFalse(self.sent)

    def test_runtime_preflight_error_resumes_original_message_only(self):
        self.put()
        original=self.box.row('discussion','message-1')['message_id']
        with self.box.connect() as db:
            db.execute("UPDATE outbox SET state='error',error='Node runtime unavailable. Configure CODEX_PEER_NODE; no message was sent.'")
        with patch.object(self.box,'start'),patch.object(self.box,'live_reply',return_value=None),patch('codex_messaging.node_executable',return_value='node'):
            value=self.box.execute({'action':'receipt','handoffId':'discussion','requestId':'message-1'},lambda *_:True,lambda t:t)
        self.assertEqual(value['status'],'queued')
        self.assertEqual(self.box.row('discussion','message-1')['message_id'],original)
        self.box.tick();self.box.tick()
        self.assertEqual(len(self.sent),1)

    def test_uncertain_is_not_requeued_by_runtime_repair(self):
        self.put()
        with self.box.connect() as db:
            db.execute("UPDATE outbox SET state='uncertain',error='Node runtime unavailable.'")
        with patch.object(self.box,'start'),patch.object(self.box,'live_reply',return_value=None),patch('codex_messaging.node_executable',return_value='node'):
            value=self.box.execute({'action':'receipt','handoffId':'discussion','requestId':'message-1'},lambda *_:True,lambda t:t)
        self.assertEqual(value['status'],'uncertain')
        self.assertTrue(value['stop'])
        self.box.tick();self.assertFalse(self.sent)

if __name__=='__main__':
    unittest.main(verbosity=1)
