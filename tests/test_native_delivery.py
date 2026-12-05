from contextlib import nullcontext, closing
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import json
import time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
import uuid

import native_delivery as native
from test_messaging import SOURCE
import test_local_store as fixture
from codex_messaging import Outbox, prefer_inbox
from peer_inbox import receive

class Owner:
    def __init__(self,thread,turn):
        self.thread,self.turn=thread,turn
        self.methods=[]
        self.active=True
        self.observed={}
    def call(self,method,params):
        self.methods.append((method,params))
        if method=='thread/loaded/list':
            return {'data':[self.thread]}
        if method=='thread/read':
            return {'thread':{'id':self.thread,'status':{'type':'active' if self.active else 'idle'}}}
        if method=='thread/turns/list':
            return {'data':[{'id':self.turn,'status':'inProgress' if self.active else 'interrupted'}]}
        if method=='turn/interrupt':
            self.active=False
            return {}
        if method=='turn/start':
            return {'turn':{'id':str(uuid.uuid4())}}
        raise AssertionError(method)


class Native(unittest.TestCase):
    def test_queue_without_resume_or_with_failed_resume(self):
        for flags, warning, expected in [
            ('--thread --message', '', 'unsupported'),
            ('--thread --message --resume', 'Warning: message was queued, but could not resume thread TEST', 'failed'),
            ('--thread --message --resume', 'unrelated warning', 'unconfirmed'),
        ]:
            with self.subTest(expected=expected), patch('native_delivery.queue_command',return_value=('codex','--resume' in flags)), patch('native_delivery.subprocess.run',return_value=Mock(returncode=0,stderr=warning)):
                status,note=native.cli_queue('TEST','test')
                self.assertEqual(status,'native_queued')
                self.assertEqual(native.queue_wake_status(note),expected)
    def setUp(self):
        self.turn=str(uuid.uuid4())
        self.row={'thread':fixture.TARGET,'interrupt_turn':self.turn,'message_id':str(uuid.uuid4()),'envelope':'private body'}
        self.server=Owner(fixture.TARGET,self.turn)
        self.enqueue=Mock(return_value=('native_queued','accepted'))
    def deliver(self):
        return native.deliver(self.row,connection=lambda:nullcontext(self.server),enqueue=self.enqueue)
    def test_native_route_never_needs_the_legacy_pipe(self):
        with patch('native_delivery.queue_command',return_value=('codex',True)), patch('codex_messaging.push_pipe_missing',side_effect=AssertionError):
            self.assertTrue(prefer_inbox())

    def test_queue_capabilities_refresh_after_cli_upgrade_and_failed_probe(self):
        with tempfile.TemporaryDirectory() as temp:
            exe=Path(temp)/'codex.exe'
            exe.write_bytes(b'fixture')
            with patch('codex_reader.executable',return_value=str(exe)), patch('native_delivery.subprocess.run',side_effect=[
                OSError(), Mock(returncode=0,stdout='--message --thread'), Mock(returncode=0,stdout='--message --thread --resume')]) as probe:
                self.assertIsNone(native.queue_command())
                self.assertEqual(native.queue_command(),(str(exe),False))
                self.assertEqual(native.queue_command(),(str(exe),False))
                exe.write_bytes(b'upgraded fixture executable')
                self.assertEqual(native.queue_command(),(str(exe),True))
                self.assertEqual(probe.call_count,3)

    def test_explicitly_unsupported_native_start_switches_once(self):
        self.server.active=False
        self.row['interrupt_turn']=None
        original=self.server.call
        def refuse(method,params):
            if method=='turn/start':
                raise native.RpcError(method,{'code':-32602,'message':'unsupported input'})
            return original(method,params)
        self.server.call=refuse
        self.assertEqual(self.deliver()[0],'native_queued')
        self.enqueue.assert_called_once()

    def test_source_socket_replaced_or_wrong_owner_uses_default(self):
        for wrong in (OSError('socket moved'), nullcontext(Owner('unrelated',self.turn))):
            with self.subTest(wrong=type(wrong).__name__), patch.dict('os.environ',{'CODEX_PEER_CONTROL_SOCKET':'old.sock'}), patch('native_delivery.owner',side_effect=[wrong,nullcontext(self.server)]) as connect:
                self.assertEqual(native.inspect(fixture.TARGET)['activeTurnId'],self.turn)
                self.assertEqual([c.args for c in connect.call_args_list],[('old.sock',),()])

    def test_interrupt_exact_then_start_without_peer_text_in_signal(self):
        self.assertEqual(self.deliver()[0],'started')
        changes=[(m,p) for m,p in self.server.methods if m.startswith('turn/')]
        self.assertEqual([m for m,_ in changes],['turn/interrupt','turn/start'])
        self.assertEqual(changes[0][1]['turnId'],self.turn)
        self.assertEqual(changes[1][1]['input'],[])
        self.assertNotIn('private body',str(changes))
        self.enqueue.assert_not_called()

    def test_inspect_prefers_active_private_owner_over_idle_desktop(self):
        desktop = Owner(fixture.TARGET, str(uuid.uuid4()))
        desktop.active = False
        env = {'CODEX_PEER_CONTROL_SOCKET': 'desktop.sock', 'CODEX_PEER_PRIVATE_APP_SERVER': 'private.sock'}
        with patch.dict('os.environ', env), patch.object(native, 'owner', return_value=nullcontext(desktop)), \
                patch.object(native, 'private_owner', return_value=nullcontext(self.server)) as connect:
            self.assertEqual(native.inspect(fixture.TARGET)['activeTurnId'], self.turn)
            connect.assert_called_once_with('private.sock')

    def test_interrupt_goes_only_to_matching_private_turn(self):
        desktop = Owner(fixture.TARGET, str(uuid.uuid4()))
        env = {'CODEX_PEER_CONTROL_SOCKET': 'desktop.sock', 'CODEX_PEER_PRIVATE_APP_SERVER': 'private.sock'}
        with patch.dict('os.environ', env), patch.object(native, 'owner', return_value=nullcontext(desktop)), \
                patch.object(native, 'private_owner', return_value=nullcontext(self.server)):
            self.assertEqual(native.deliver(self.row, enqueue=self.enqueue)[0], 'started')
        self.assertEqual([m for m, _ in self.server.methods if m in ('turn/interrupt','turn/start')],
                         ['turn/interrupt','turn/start'])
        self.assertTrue(desktop.active)
        self.enqueue.assert_not_called()
    def test_stale_turn_never_cancels_or_sends(self):
        self.row['interrupt_turn']=str(uuid.uuid4())
        self.assertEqual(self.deliver()[0],'interrupt_not_applied')
        self.assertFalse(any(m.startswith('turn/') for m,_ in self.server.methods))
        self.enqueue.assert_not_called()
    def test_unreachable_owner_queue_only_for_normal_messages(self):
        unavailable=Mock(side_effect=OSError())
        self.assertEqual(native.deliver(self.row,connection=unavailable,enqueue=self.enqueue)[0],'interrupt_unavailable')
        self.enqueue.assert_not_called()
        self.row['interrupt_turn']=None
        self.assertEqual(native.deliver(self.row,connection=unavailable,enqueue=self.enqueue)[0],'native_queued')
        self.assertNotIn('private body',str(self.enqueue.call_args))
    def test_lost_start_ack_never_falls_back(self):
        original=self.server.call
        def drop(method,params):
            if method=='turn/start':
                raise TimeoutError()
            return original(method,params)
        self.server.call=drop
        self.assertEqual(self.deliver()[0],'uncertain')
        self.enqueue.assert_not_called()


class Storage(unittest.TestCase):
    def test_existing_failed_wake_receipt_explains_pickup(self):
        self.box.enqueue(self.a,lambda *_:True,str)
        self.notifier.return_value=('native_queued','Warning: message was queued, but could not resume thread TEST')
        self.box.notify_once()
        receipt=self.box.receipt(self.a,str)
        self.assertEqual(receipt['wakeStatus'],'awaiting_turn')
        self.assertEqual(receipt['initialWakeStatus'],'failed')
        self.assertFalse(receipt.get('stop'))
        self.assertEqual(receive(self.box,fixture.TARGET)['status'],'received')
        picked=self.box.receipt(self.a,str)
        self.assertEqual((picked['status'],picked['pickupStatus'],picked['initialWakeStatus']),('inbox_read','received','failed'))
        self.assertNotIn('wakeStatus',picked)

    def ready_observation(self):
        self.box.enqueue(self.a,lambda *_:True,str)
        self.box.notify_once()
        with self.box.connect() as db:
            db.execute('UPDATE outbox SET native_queued_at=?,observe_after=0',(time.time()-25,))

    def test_legacy_opt_in_stays_background_after_delay_and_worker_restart(self):
        self.ready_observation()
        with patch.dict('os.environ',{'CODEX_PEER_OPEN_IDLE_CHAT':'1'}),patch('os.startfile',create=True) as opener:
            with ThreadPoolExecutor(3) as pool:
                list(pool.map(lambda _:self.box.observe_native_once(),range(6)))
            other=Outbox(self.box.path,lambda:self.store,notifier=self.notifier)
            with other.connect() as db:
                db.execute('UPDATE outbox SET observe_after=0')
            other.observe_native_once()
            opener.assert_not_called()
            self.assertNotIn('desktopOpenStatus',other.receipt(self.a,str))
            with other.connect() as db:
                db.execute('UPDATE outbox SET native_queued_at=?,observe_after=0',(time.time()-95,))
            self.assertFalse(other.observe_native_once())
            self.assertTrue(other.receipt(self.a,str)['stop'])
            self.assertEqual(receive(other,fixture.TARGET)['status'],'received')
            self.assertEqual(receive(other,fixture.TARGET)['status'],'empty')
            opener.assert_not_called()
        self.notifier.assert_called_once()

    def test_detects_exact_notice_turn_and_suppresses_open(self):
        self.ready_observation()
        row=self.box.row('h','r')
        with closing(sqlite3.connect(self.store.history)) as db:
            for i,notice in enumerate([native.signal_text(str(uuid.uuid4())),native.signal_text(row['message_id'])]):
                item=json.dumps({'content':[{'type':'text','text':notice}]},ensure_ascii=False)
                db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?)',(fixture.TARGET,'observed'+str(i),'new'+str(i),100+i,'userMessage',item))
            db.commit()
        with patch.dict('os.environ',{'CODEX_PEER_OPEN_IDLE_CHAT':'1'}),patch('os.startfile',create=True) as opener:
            self.assertTrue(self.box.observe_native_once())
            self.assertFalse(self.box.observe_native_once())
            opener.assert_not_called()
        receipt=self.box.receipt(self.a,str)
        self.assertEqual((receipt['wakeStatus'],receipt['turnId']),('turn_started','observed1'))

    def test_busy_unconfirmed_or_already_received_chat_never_opens(self):
        self.ready_observation()
        with closing(sqlite3.connect(self.store.history)) as db:
            db.execute("UPDATE thread_turns SET status='inProgress'")
            db.commit()
        with patch.dict('os.environ',{'CODEX_PEER_OPEN_IDLE_CHAT':'1'}),patch('os.startfile',create=True) as opener:
            self.box.observe_native_once()
            self.assertEqual(receive(self.box,fixture.TARGET)['status'],'received')
            self.assertFalse(self.box.observe_native_once())
            opener.assert_not_called()

    def test_no_focus_for_old_rows_or_disabled_setting(self):
        self.ready_observation()
        with patch.dict('os.environ',{'CODEX_PEER_OPEN_IDLE_CHAT':'0'}),patch('os.startfile',create=True) as opener:
            self.box.observe_native_once()
            with self.box.connect() as db:
                db.execute('UPDATE outbox SET native_queued_at=NULL,observe_after=NULL,created=0')
            self.assertFalse(self.box.observe_native_once())
            self.assertTrue(self.box.receipt(self.a,str)['stop'])
            opener.assert_not_called()

    def test_search_finds_keyword_beyond_title_preview(self):
        with closing(sqlite3.connect(self.store.state)) as db:
            db.execute('UPDATE threads SET name=? WHERE id=?',('长标题'*100+'unique suffix',fixture.TARGET))
            db.commit()
        self.assertEqual([r['id'] for r in self.store.listing({'searchTerm':'suffix unique'})['data']],[fixture.TARGET])
    def setUp(self):
        self.fixture=fixture.Tests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.store,self.home=self.fixture.store,self.fixture.home
        (self.home/'brain'/SOURCE).mkdir(parents=True)
        self.addCleanup(patch.stopall)
        patch.dict('os.environ',{'ANTIGRAVITY_BRAIN':str(self.home/'brain')}).start()
        patch('codex_messaging.prefer_inbox',return_value=True).start()
        self.notifier=Mock(return_value=('native_queued','accepted'))
        self.box=Outbox(self.home/'box.sqlite3',lambda:self.store,notifier=self.notifier)
        self.a={'action':'send','sourceSessionId':SOURCE,'threadId':fixture.TARGET,'handoffId':'h','requestId':'r','message':'test'}
    def test_two_workers_32_duplicates_one_native_wake(self):
        for _ in range(32):
            self.box.enqueue(self.a,lambda *_:True,str)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _:self.box.notify_once(),range(8)))
        self.assertEqual(self.notifier.call_count,1)
        self.assertEqual(self.box.receipt(self.a,str)['notificationState'],'native_queued')
        mid=self.box.row('h','r')['message_id']
        self.assertEqual(receive(self.box,'second',delivery=mid)['status'],'empty')
        self.assertEqual(receive(self.box,fixture.TARGET,delivery=mid)['status'],'received')
        self.assertEqual(receive(self.box,fixture.TARGET,delivery=mid)['status'],'empty')

    def test_preflight_outage_then_recovery_across_restart(self):
        self.notifier.side_effect=[('unavailable','queue absent'),('native_queued','accepted')]
        self.box.enqueue(self.a,lambda *_:True,str)
        self.box.notify_once()
        self.assertEqual(self.box.receipt(self.a,str)['notificationState'],'waiting_for_transport')
        self.assertFalse(self.box.notify_once())
        another=Outbox(self.box.path,lambda:self.store,notifier=self.notifier)
        with another.connect() as db:
            db.execute('UPDATE outbox SET next_attempt=0')
        another.notify_once()
        self.assertFalse(self.box.notify_once())
        self.assertEqual(another.receipt(self.a,str)['notificationState'],'native_queued')
        self.assertEqual([call.args[0]['message_id'] for call in self.notifier.call_args_list],
                         [self.box.row('h','r')['message_id']]*2)

    def test_manual_pickup_or_expiry_ends_connection_rechecks(self):
        self.notifier.return_value=('unavailable','queue absent')
        for rid in ('pickup','expired'):
            self.box.enqueue(dict(self.a,requestId=rid,message=rid),lambda *_:True,str)
            self.box.notify_once()
            if rid=='pickup':
                self.assertEqual(receive(self.box,fixture.TARGET,delivery=self.box.row('h',rid)['message_id'])['status'],'received')
            else:
                with self.box.connect() as db:
                    db.execute('UPDATE outbox SET created=0,next_attempt=0 WHERE request=?',(rid,))
            self.assertFalse(self.box.notify_once())
        self.assertEqual(self.notifier.call_count,2)
        self.assertEqual(self.box.row('h','expired')['notify_state'],'unavailable')

    def test_post_dispatch_uncertainty_is_never_retried(self):
        self.notifier.return_value=('uncertain','ack lost')
        self.box.enqueue(self.a,lambda *_:True,str)
        self.box.notify_once()
        with self.box.connect() as db:
            db.execute('UPDATE outbox SET next_attempt=0')
        self.assertFalse(self.box.notify_once())
        self.notifier.assert_called_once()

    def test_recheck_limit_persists_and_keeps_original_message_available(self):
        self.notifier.return_value=('unavailable','Codex not yet running')
        self.box.enqueue(self.a,lambda *_:True,str)
        for _ in range(4):
            with self.box.connect() as db:
                db.execute('UPDATE outbox SET next_attempt=0')
            self.assertTrue(self.box.notify_once())
        self.assertFalse(self.box.notify_once())
        result=self.box.receipt(self.a,str)
        self.assertEqual(result['notificationState'],'unavailable')
        self.assertTrue(result['stop'])
        self.assertEqual(receive(self.box,fixture.TARGET)['peerMessage'],'test')
    def test_interrupted_worker_preserves_uncertainty(self):
        self.box.enqueue(self.a,lambda *_:True,str)
        with self.box.connect() as db:
            db.execute("UPDATE outbox SET notify_state='dispatching',updated=0")
        self.box.notify_once()
        self.assertEqual(self.box.receipt(self.a,str)['notificationState'],'uncertain')
        self.notifier.assert_not_called()
    def test_unconfirmed_interrupt_cannot_be_picked_up(self):
        a=dict(self.a,interruptTurnId=str(uuid.uuid4()))
        with self.assertRaisesRegex(ValueError,'Verify the active turn'):
            self.box.enqueue(a,lambda *_:True,str)
        self.box.enqueue(a,lambda *_:True,str,lambda *_:True)
        self.notifier.return_value=('interrupt_not_applied','changed')
        self.box.notify_once()
        self.assertTrue(self.box.receipt(a,str)['stop'])
        self.assertEqual(receive(self.box,fixture.TARGET)['status'],'empty')
    def test_index_pages_survive_rename_and_timestamp_changes(self):
        first=self.store.listing({'limit':1})
        with closing(sqlite3.connect(self.store.state)) as db:
            db.execute("UPDATE threads SET name='zz',updated_at=100 WHERE id=?",(first['data'][0]['id'],))
            db.commit()
        second=self.store.listing({'limit':1,'cursor':first['nextCursor']})
        self.assertEqual({first['data'][0]['id'],second['data'][0]['id']},{fixture.TARGET,'second'})
        self.assertIsNone(second['nextCursor'])
    def test_empty_title_fallback_and_uuid_lookup(self):
        with closing(sqlite3.connect(self.store.state)) as db:
            db.execute('ALTER TABLE threads ADD COLUMN title TEXT')
            db.execute("UPDATE threads SET name='',title='回执 松塔' WHERE id=?",(fixture.TARGET,))
            db.commit()
        store=fixture.LocalCodexStore(self.home)
        self.assertEqual(store.listing({'searchTerm':'松塔 回执'})['data'][0]['id'],fixture.TARGET)
        self.assertEqual(store.listing({'searchTerm':fixture.TARGET})['data'][0]['name'],'回执 松塔')
