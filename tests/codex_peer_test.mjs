import assert from 'node:assert/strict'
import { Duplex } from 'node:stream'
import { exchangeWithCodex, registerCodexPeer, visibleMessages } from '../server/codex-peer.mjs'
import { historyWindow } from '../server/conversation-text.mjs'

const threadId = 'c7b788d5-ff82-551d-9f7d-15ae187244c0'
const pair = { threadId, sinceMs: 10 }
const messageId = 'bd48687c-8a91-5405-9b28-fe8118e87840'
const state = {
  id: threadId,
  threadRuntimeStatus: { type: 'idle' },
  turnHistory: { kind: 'canonical', history: { entitiesByKey: {
    old: { turnStartedAtMs: 2, status: 'completed', items: [{ type: 'agentMessage', text: 'before pairing' }] },
    current: {
      turnStartedAtMs: 11,
      status: 'completed',
      items: [
        { type: 'userMessage', content: [{ type: 'text', text: 'hello Codex sk-aaaaaaaaaaaaaaaaaaaaaaaa' }] },
        { type: 'userMessage', content: [{ type: 'text', text: 'app marker',
          text_elements: [{ placeholder: 'codex-untrusted-app-input:{"secret":"omit"}' }] }] },
        { type: 'reasoning', text: 'internal' },
        { type: 'agentMessage', phase: 'commentary', text: 'progress' },
        { type: 'agentMessage', phase: 'final_answer', text: 'visible answer' },
      ],
    },
  } } },
}

function fakeDesktop(snapshot, { supportsUntrustedAppInput = true, rejectStart = false } = {}) {
  const calls = []
  const connect = () => {
    const socket = new Duplex({
      read() {},
      write(frame, _encoding, done) {
        const request = JSON.parse(frame.subarray(4).toString())
        calls.push(request)
        if (request.type === 'broadcast') {
          if (request.method === 'thread-stream-following-changed' && request.params.following) {
            push({type:'broadcast',method:'thread-stream-state-changed',sourceClientId:'test-owner',targetClientIds:['test-client'],params:{hostId:'local',conversationId:threadId,change:{type:'snapshot',revision:5,conversationState:snapshot}}})
          }
          done()
          return
        }
        const reply = { type: 'response', requestId: request.requestId, resultType: 'success' }
        if (request.method === 'initialize') reply.result = { clientId: 'test-client' }
        if (request.method === 'thread-owner-discovery') {
          assert.deepEqual(request.params, { hostId: 'local', conversationId: threadId })
          reply.handledByClientId = 'test-owner'
          reply.result = { supportsUntrustedAppInput }
        }
        if (request.method === 'thread-follower-load-complete-history') {
          const broadcast = {
            type: 'broadcast', method: 'thread-stream-state-changed', sourceClientId: 'test-owner',
            targetClientIds: ['test-client'], params: { hostId: 'local', conversationId: threadId,
              change: { type: 'snapshot', revision: 5, conversationState: snapshot } },
          }
          push({ ...broadcast, sourceClientId: 'wrong-owner', params: {
            ...broadcast.params, change: { ...broadcast.params.change, revision: 99 },
          } })
          reply.result = { revision: 5 }
          push(reply)
          push(broadcast)
          done()
          return
        }
        if (request.method === 'thread-follower-start-turn') {
          assert.equal(request.targetClientId, 'test-owner')
          assert.equal(request.params.turnStart.request.threadId, threadId)
          const { context } = request.params.turnStart
          assert.equal(context.responseItems[0].name, 'untrusted_input')
          assert.equal(JSON.parse(context.responseItems[1].output[0].text).text, 'Hello from DSH')
          if (rejectStart) reply.resultType = 'error'
        }
        push(reply)
        done()
      },
    })
    function push(envelope) {
      const json = Buffer.from(JSON.stringify(envelope))
      const header = Buffer.alloc(4)
      header.writeUInt32LE(json.length)
      socket.push(header.subarray(0, 2))
      socket.push(Buffer.concat([header.subarray(2), json]))
    }
    socket.unref = () => {}
    queueMicrotask(() => socket.emit('connect'))
    return socket
  }
  return { calls, connect }
}

const expected = [
  { role: 'user', text: 'hello Codex [credential redacted]' },
  { role: 'codex', text: 'visible answer' },
]
assert.deepEqual(visibleMessages(state, pair.sinceMs), expected)
let desktop = fakeDesktop(state)
assert.deepEqual(await exchangeWithCodex(pair, { action: 'read' }, undefined, desktop.connect), historyWindow(expected))
assert.equal(desktop.calls.filter((call) => call.type === 'broadcast').length, 2)
assert.ok(desktop.calls.every((call) => !call.params?.conversationId || call.params.conversationId === threadId))

const send = { action: 'send', message: 'Hello from DSH', messageId }
desktop = fakeDesktop(state)
assert.deepEqual(await exchangeWithCodex(pair, send, undefined, desktop.connect), { sent: true, messageId })
assert.equal(desktop.calls.filter((call) => call.method === 'thread-follower-start-turn').length, 1)
assert.ok(!desktop.calls.some(call=>call.method==='thread-follower-load-complete-history'))
const started = desktop.calls.find(call=>call.method==='thread-follower-start-turn')
assert.equal(JSON.parse(started.params.turnStart.context.responseItems[1].output[0].text).sourceId,'antigravity-codex-collab')
const receiptArgs={action:'receipt',messageId,requestId:'request-1',sourceSessionId:'source-1'}
const markerTurn={turnId:'marker-turn',status:'completed',items:[{type:'userMessage',content:[{type:'text',text:'app input',text_elements:[{placeholder:'codex-untrusted-app-input:'+JSON.stringify({version:1,message:{sourceId:'antigravity-codex-collab',text:JSON.stringify({deliveryId:'request-1',sourceSessionId:'source-1'})}})}]}]},{type:'agentMessage',phase:'final_answer',text:'Marker reply'}]}
desktop=fakeDesktop({...state,turnHistory:{kind:'canonical',history:{entitiesByKey:{reply:markerTurn}}}})
assert.deepEqual(await exchangeWithCodex(pair,receiptArgs,undefined,desktop.connect),{matched:true,turnId:'marker-turn',turnStatus:'completed',text:'Marker reply'})
const receiptState = {...state,turns:[],turnHistory:{kind:'canonical',history:{entitiesByKey:{reply:{turnId:'reply-id',status:'completed',params:{clientUserMessageId:messageId},items:[{type:'reasoning',text:'hidden'},{type:'agentMessage',phase:'commentary',text:'progress'},{type:'agentMessage',phase:'final_answer',text:'Reply'}]}}}}}
desktop = fakeDesktop(receiptState)
assert.deepEqual(await exchangeWithCodex(pair,{action:'receipt',messageId},undefined,desktop.connect),{matched:true,turnId:'reply-id',turnStatus:'completed',text:'Reply'})
assert.ok(!desktop.calls.some(call=>call.method==='thread-follower-load-complete-history'))

desktop = fakeDesktop({ ...state, threadRuntimeStatus: { type: 'active' } })
await assert.rejects(exchangeWithCodex(pair, send, undefined, desktop.connect), /chat is busy/)
assert.ok(!desktop.calls.some((call) => call.method === 'thread-follower-start-turn'))

desktop = fakeDesktop(state, { supportsUntrustedAppInput: false })
await assert.rejects(exchangeWithCodex(pair, send, undefined, desktop.connect), /cannot receive untrusted/)
assert.ok(!desktop.calls.some((call) => call.method === 'thread-follower-start-turn'))

desktop = fakeDesktop(state, { rejectStart: true })
await assert.rejects(exchangeWithCodex(pair, send, undefined, desktop.connect), /declined the message/)
assert.equal(desktop.calls.filter((call) => call.method === 'thread-follower-start-turn').length, 1)

let tool
registerCodexPeer({ tools: { register(value) { tool = value } } }, 'not-configured-test.json', () => undefined)
await assert.rejects(tool.execute({ action: 'read' }, { agent: { session: { id: 'unpaired' } } }), /no active Codex pairing/)
console.log('Codex peer transport, consent scope, transcript projection, and untrusted message tests passed.')
