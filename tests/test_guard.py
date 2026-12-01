"""Offline integration tests: no provider calls; real SQLite, MCP handlers and cursor logic."""
import concurrent.futures
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

import codex_reader as reader
from delivery_guard import Ledger, TOTAL_BODY, MAX_WIRE, encoded

THREAD = '9bf28fd0-eaf2-5beb-bcac-7915ef404af1'
OTHER = '7cd2d91a-0b85-535f-8b1c-b6564dfdb2fe'
REPORT = {}


class FakeReader:
    messages = []
    calls = 0
    failure = None
    pages = None
    def __enter__(self):
        return self
    def __exit__(self, *_):
        pass
    def call(self, method, params):
        FakeReader.calls += 1
        if FakeReader.failure:
            raise RuntimeError(FakeReader.failure)
        if method == 'thread/list':
            return {'data': [{'id': THREAD, 'name': '长对话压力测试', 'updatedAt': 1}, {'id': OTHER, 'name': '另一对话', 'updatedAt': 1}], 'nextCursor': None}
        if FakeReader.pages is not None:
            return FakeReader.pages[params.get('cursor')]
        return {'data': [{'items': [{'id': m['id'], 'type': 'userMessage' if m['role'] == 'user' else 'agentMessage', **({'content': [{'type': 'text', 'text': m['text']}]} if m['role'] == 'user' else {'text': m['text']})} for m in FakeReader.messages]}], 'nextCursor': None}


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name) / 'state.sqlite3'
        reader._LEDGER = Ledger(self.state)
        self.original = reader.Reader
        self.audit = reader.audit
        reader.Reader = FakeReader
        reader.audit = lambda *_: None
        FakeReader.messages = []
        FakeReader.calls = 0
        FakeReader.failure = None
        FakeReader.pages = None
        self.scope = 'receiver-chat/task-1'
        self.call('search', title='长对话')

    def tearDown(self):
        reader.Reader = self.original
        reader.audit = self.audit
        self.temp.cleanup()

    def call(self, action, scope=None, **args):
        return reader.execute({'action': action, 'handoffId': scope or self.scope, **args})

    def read(self, **args):
        return self.call('read', threadId=THREAD, **args)

    def test_32_reads_do_not_accumulate_body(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'user', 'text': '甲' * 50000}]
        responses = [self.read() for _ in range(32)]
        text = sum(sum(len(m['text']) for m in r.get('messages', [])) for r in responses)
        wire = sum(len(encoded(r)) for r in responses)
        self.assertEqual(text, 6000)
        self.assertTrue(all(not r.get('messages') for r in responses[1:]))
        self.assertIn('blocked_no_progress', {r['status'] for r in responses})
        self.assertIn('call_limit', {r['status'] for r in responses})
        self.assertLess(wire, 14000)
        self.assertLess(FakeReader.calls, 10)
        REPORT['repeated32'] = {'calls': 32, 'bodyChars': text, 'serializedResultChars': wire, 'largestResultChars': max(len(encoded(r)) for r in responses), 'sourceCallsIncludingSearch': FakeReader.calls, 'statuses': {status: sum(r['status'] == status for r in responses) for status in {r['status'] for r in responses}}}

    def test_same_message_append_and_new_message_delta(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'assistant', 'text': '原始结论'}]
        self.assertEqual(self.read()['messages'][0]['text'], '原始结论')
        FakeReader.messages[0]['text'] += '；新增证据'
        delta = self.read()
        self.assertEqual(delta['messages'][0]['text'], '；新增证据')
        self.assertEqual(delta['mode'], 'delta')
        FakeReader.messages.append({'id': 'm2', 'role': 'user', 'text': '新问题'})
        self.assertEqual([m['text'] for m in self.read()['messages']], ['新问题'])

    def test_dedup_survives_restart_and_argument_order(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'user', 'text': '持久化去重'}]
        self.read()
        reader._LEDGER = Ledger(self.state)
        result = reader.execute({'threadId': THREAD, 'maxChars': 2000, 'handoffId': self.scope, 'action': 'read'})
        self.assertEqual(result['status'], 'unchanged')
        self.assertNotIn('messages', result)

    def test_keyword_and_window_share_coverage(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'user', 'text': '已有关键数字 3.14159'}]
        self.read()
        result = self.call('excerpt', threadId=THREAD, keyword='3.14159')
        self.assertFalse(result['matches'])
        self.assertEqual(result['bodyCharsReturned'], 0)

    def test_budget_spans_queries_threads_and_restart(self):
        for index in range(4):
            FakeReader.messages = [{'id': str(index), 'role': 'user', 'text': str(index) * 6000}]
            self.call('read', threadId=THREAD if index % 2 else OTHER)
        state = self.call('status')
        self.assertEqual(state['bodyCharsUsed'], TOTAL_BODY)
        reader._LEDGER = Ledger(self.state)
        self.assertEqual(self.read()['status'], 'budget_exhausted')
        REPORT['budget'] = state

    def test_independent_handoffs_do_not_steal_reads(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'user', 'text': '同一来源'}]
        self.read()
        self.call('search', scope='receiver-other/task-1', title='长对话')
        other = self.call('read', scope='receiver-other/task-1', threadId=THREAD)
        self.assertEqual(other['messages'][0]['text'], '同一来源')

    def test_long_message_pagination_no_gaps_or_duplicate_page(self):
        source = ''.join(chr(0x4e00 + i % 3000) for i in range(11000))
        FakeReader.messages = [{'id': 'long', 'role': 'user', 'text': source}]
        first = self.read(maxChars=3000)
        pieces = first['messages'][:]
        cursor = first['nextCursor']
        second = self.read(cursor=cursor, maxChars=3000)
        pieces += second['messages']
        repeat = self.read(cursor=cursor)
        self.assertEqual(repeat['status'], 'unchanged')
        self.assertNotIn('messages', repeat)
        cursor = second['nextCursor']
        while cursor:
            result = self.read(cursor=cursor, maxChars=3000)
            pieces += result.get('messages', [])
            cursor = result.get('nextCursor')
        pieces.sort(key=lambda m: m['start'])
        self.assertEqual(''.join(m['text'] for m in pieces), source)
        self.assertEqual(sum(len(m['text']) for m in pieces), len(source))
        REPORT['pagination'] = {'sourceChars': len(source), 'deliveredChars': sum(len(m['text']) for m in pieces), 'pieces': len(pieces), 'duplicatePageReturnedBody': False}

    def test_cursor_bound_to_receiver_chat_action_and_keyword(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'user', 'text': '甲' * 7000}]
        token = self.read()['nextCursor']
        with self.assertRaises(ValueError):
            self.call('excerpt', threadId=THREAD, cursor=token, keyword='甲甲')
        with self.assertRaises(ValueError):
            self.call('read', threadId=OTHER, cursor=token)

    def test_wire_budget_with_escaped_text_and_unicode(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'user', 'text': ('"\\\n😀' * 3000)}]
        result = self.read()
        self.assertEqual(result['status'], 'ok')
        self.assertLessEqual(len(encoded(result)), MAX_WIRE)
        self.assertTrue(result['nextCursor'])
        self.assertGreater(result['bodyCharsReturned'], 0)

    def test_repeated_source_errors_are_blocked(self):
        FakeReader.failure = 'source unavailable'
        responses = [self.read() for _ in range(8)]
        self.assertEqual(responses[0]['status'], 'source_error')
        self.assertIn('blocked_no_progress', {r['status'] for r in responses})
        self.assertLess(FakeReader.calls, 8)

    def test_concurrent_reads_and_budget_are_atomic(self):
        FakeReader.messages = [{'id': 'm1', 'role': 'user', 'text': '并' * 6000}]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.read(), range(4)))
        self.assertEqual(sum(r.get('bodyCharsReturned', 0) for r in results), 6000)

    def test_repeated_native_cursor_and_validation(self):
        FakeReader.pages = {None: {'data': [], 'nextCursor': 'same'}, 'same': {'data': [], 'nextCursor': 'same'}}
        self.assertEqual(self.call('excerpt', threadId=THREAD, keyword='不存在')['status'], 'source_error')
        for args in [{'action': 'send', 'handoffId': self.scope}, {'action': 'read', 'threadId': THREAD}, {'action': 'read', 'threadId': THREAD, 'handoffId': self.scope, 'maxChars': 16000}]:
            response = reader.handle({'method': 'tools/call', 'params': {'name': 'codex_conversations', 'arguments': args}})
            self.assertTrue(response['isError'])

    def test_full_unique_read_beyond_both_normal_limits(self):
        source=''.join(chr(0x4e00+i%4000) for i in range(35000))
        FakeReader.messages=[{'id':'full-long','role':'user','text':source}]
        pieces=[]
        result=self.read(full=True,maxChars=1000)
        calls=0
        while True:
            calls+=1
            self.assertNotIn(result['status'], {'budget_exhausted','call_limit','blocked_no_progress'})
            pieces+=result.get('messages',[])
            if result.get('complete'):
                break
            self.assertLess(calls,50)
            result=self.read(full=True,maxChars=1000,cursor=result['nextCursor'])
        pieces.sort(key=lambda m:m['start'])
        self.assertEqual(''.join(m['text'] for m in pieces),source)
        self.assertEqual(sum(len(m['text']) for m in pieces),35000)
        self.assertGreater(calls,24)
        repeats=[self.read(full=True) for _ in range(4)]
        self.assertTrue(all(not r.get('messages') for r in repeats))
        self.assertIn('blocked_no_progress',{r['status'] for r in repeats})
        REPORT['fullUnique']={'sourceChars':35000,'deliveredChars':35000,'pages':calls,'duplicateChars':0,'normalCapsDidNotBlock':True,'repeatRequestsStillBlocked':True}

    def test_switch_from_normal_to_full_keeps_existing_coverage(self):
        source='乙'*21000
        FakeReader.messages=[{'id':'switch-full','role':'user','text':source}]
        ordinary=self.read()
        result=self.read(full=True,cursor=ordinary['nextCursor'])
        pieces=ordinary['messages']+result.get('messages',[])
        while result.get('nextCursor'):
            result=self.read(full=True,cursor=result['nextCursor'])
            pieces+=result.get('messages',[])
        self.assertEqual(sum(len(m['text']) for m in pieces),21000)
        intervals=sorted((m['start'],m['end']) for m in pieces)
        self.assertEqual(intervals[0][0],0)
        self.assertEqual(intervals[-1][1],21000)
        self.assertTrue(all(a[1]==b[0] for a,b in zip(intervals,intervals[1:])))


if __name__ == '__main__':
    import sys
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    REPORT['testsRun'] = result.testsRun
    REPORT['success'] = result.wasSuccessful()
    path = Path(__file__).with_name('guard-test-results.json')
    path.write_text(json.dumps(REPORT, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(REPORT, ensure_ascii=False))
    sys.exit(0 if result.wasSuccessful() else 1)
