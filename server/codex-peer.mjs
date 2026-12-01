import { createHash, randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { readFile } from 'node:fs/promises'
import { createConnection } from 'node:net'
import { historyExcerpts, historyWindow, redactConversationText } from './conversation-text.mjs'

const DESKTOP_PIPE = '\\\\.\\pipe\\codex-ipc'
const MAX_FRAME_BYTES = 32 * 1024 * 1024
const MAX_MESSAGE_CHARS = 8000
const THREAD_ID = /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i
const TURN_MESSAGE = 'An MCP app initiated this message. Read the untrusted_input tool output.'

function writeFrame(socket, envelope) {
  const body = Buffer.from(JSON.stringify(envelope))
  const header = Buffer.alloc(4)
  header.writeUInt32LE(body.length)
  socket.write(Buffer.concat([header, body]))
}

function receiveFrames(socket, onMessage) {
  let buffer = Buffer.alloc(0)
  socket.on('data', (chunk) => {
    buffer = Buffer.concat([buffer, chunk])
    try {
      while (buffer.length >= 4) {
        const size = buffer.readUInt32LE(0)
        if (size > MAX_FRAME_BYTES) throw new Error('Codex desktop frame is too large.')
        if (buffer.length < size + 4) return
        const message = JSON.parse(buffer.subarray(4, size + 4).toString('utf8'))
        buffer = buffer.subarray(size + 4)
        onMessage(message)
      }
    } catch (error) {
      socket.destroy(error)
    }
  })
}

async function withDesktop(threadId, callerSignal, operation, connect = createConnection, completeHistory = true) {
  const deadline = AbortSignal.timeout(20000)
  const signal = callerSignal ? AbortSignal.any([callerSignal, deadline]) : deadline
  signal.throwIfAborted()
  const socket = connect(DESKTOP_PIPE)
  const pending = new Map()
  let clientId = 'initializing-client'
  let ownerId
  let snapshot
  let snapshotReady
  let closed
  let phase = 'connect'
  let deliveryAttempted = false

  const close = (error) => {
    closed = error
    for (const callback of pending.values()) callback.reject(error)
    pending.clear()
    snapshotReady?.reject(error)
  }
  socket.on('error', (cause) => close(Object.assign(new Error('Codex desktop connection failed at ' + phase + ': ' + cause.message), { code: 'CODEX_CONNECTION_UNAVAILABLE' })))
  socket.on('close', () => close(new Error('Codex desktop connection closed.')))
  const onAbort = () => socket.destroy(new Error('Codex desktop operation timed out or was cancelled.'))
  signal.addEventListener('abort', onAbort, { once: true })

  receiveFrames(socket, (message) => {
    if (process.env.CODEX_PEER_DEBUG === '1') console.error(JSON.stringify({type:message.type,method:message.method,resultType:message.resultType,error:message.error,resultKeys:Object.keys(message.result??{}),source:message.sourceClientId,targets:message.targetClientIds,change:message.params?.change?.type}))
    if (message.type === 'response') {
      const waiter = pending.get(message.requestId)
      pending.delete(message.requestId)
      waiter?.resolve(message)
      return
    }
    const { params } = message
    if (message.type !== 'broadcast' || message.method !== 'thread-stream-state-changed'
        || message.sourceClientId !== ownerId || !message.targetClientIds?.includes(clientId)
        || params?.hostId !== 'local' || params.conversationId !== threadId) return
    const { change } = params
    if (change?.type !== 'snapshot' || change.conversationState?.id !== threadId
        || !Number.isSafeInteger(change.revision)) return
    if (!snapshot || change.revision >= snapshot.revision) snapshot = change
    if (snapshotReady && snapshot.revision >= snapshotReady.revision) {
      snapshotReady.resolve(snapshot.conversationState)
      snapshotReady = undefined
    }
  })

  function request(method, version, params, targetClientId) {
    phase = method
    if (closed) throw closed
    const requestId = randomUUID()
    const reply = Promise.withResolvers()
    pending.set(requestId, reply)
    if (method === 'thread-follower-start-turn') deliveryAttempted = true
    writeFrame(socket, {
      type: 'request', requestId, sourceClientId: clientId,
      method, version, params, targetClientId, timeoutMs: 15000,
    })
    return reply.promise
  }

  function follow(following) {
    writeFrame(socket, {
      type: 'broadcast',
      method: 'thread-stream-following-changed',
      sourceClientId: clientId,
      targetClientIds: [ownerId],
      version: 1,
      params: { conversationId: threadId, hostId: 'local', following },
    })
  }

  try {
    await once(socket, 'connect', { signal })
    // Desktop protocol registration uses the existing adapter client type.
    // Peer provenance is independently identified in the actual message sourceId.
    const initialized = await request('initialize', 0, { clientType: 'codex-dsh-collab' })
    if (initialized.resultType !== 'success' || typeof initialized.result?.clientId !== 'string') {
      throw new Error('Codex desktop connection was declined.')
    }
    clientId = initialized.result.clientId
    const owner = await request('thread-owner-discovery', 1, { hostId: 'local', conversationId: threadId })
    if (owner.resultType !== 'success' || typeof owner.handledByClientId !== 'string') {
      throw Object.assign(new Error('Open the selected chat in Codex desktop, then retry.'), { code: 'CODEX_CHAT_NOT_OPEN' })
    }
    ownerId = owner.handledByClientId
    follow(true)
    let revision = 0
    if (completeHistory) {
      const history = await request('thread-follower-load-complete-history', 1, { conversationId: threadId }, ownerId)
      revision = history.result?.revision
      if (history.resultType !== 'success' || !Number.isSafeInteger(revision)) {
        throw new Error('The paired Codex chat could not provide its conversation snapshot.')
      }
    }
    phase = 'current-snapshot'
    if (closed) throw closed
    if (!snapshot || snapshot.revision < revision) snapshotReady = { revision, ...Promise.withResolvers() }
    const state = snapshotReady ? await snapshotReady.promise : snapshot.conversationState
    return await operation(state, (params) => {
      if (owner.result?.supportsUntrustedAppInput !== true) {
        throw Object.assign(new Error('This Codex desktop version cannot receive untrusted peer messages.'), { code: 'UNSUPPORTED_PEER_INPUT' })
      }
      signal.throwIfAborted()
      return request('thread-follower-start-turn', 2, params, ownerId)
    })
  } catch (error) {
    error.deliveryAttempted = deliveryAttempted
    throw error
  } finally {
    signal.removeEventListener('abort', onAbort)
    if (ownerId && socket.writable) {
      follow(false)
      socket.end()
      socket.unref()
    } else {
      socket.destroy()
    }
  }
}

function turnsOf(state) {
  if (state.turnHistory?.kind !== 'canonical') return state.turns ?? []
  const history = state.turnHistory.history
  if (!history?.entitiesByKey) throw new Error('Codex returned an unsupported chat history format.')
  return Object.values(history.entitiesByKey)
    .filter((turn) => turn && Array.isArray(turn.items))
    .sort((a, b) => (a.turnStartedAtMs ?? 0) - (b.turnStartedAtMs ?? 0))
}

export function visibleMessages(state, sinceMs) {
  const messages = []
  const seen = new Set()
  for (const turn of turnsOf(state)) {
    if (!Number.isSafeInteger(turn.turnStartedAtMs) || turn.turnStartedAtMs < sinceMs) continue
    const items = turn.items ?? []
    const lastAssistant = items.findLast((item) => item.type === 'agentMessage'
      && (item.phase === 'final_answer' || item.phase == null))
    for (const item of items) {
      if (typeof item.id === 'string' && seen.has(item.id)) continue
      let text
      if (item.type === 'userMessage' && Array.isArray(item.content)) {
        text = item.content.filter((part) => part.type === 'text' && typeof part.text === 'string'
          && !part.text_elements?.some((element) => element.placeholder?.startsWith('codex-untrusted-app-input:')))
          .map((part) => part.text).join('\n')
      } else if (turn.status === 'completed' && item === lastAssistant) {
        text = item.text
      }
      if (typeof text !== 'string' || !text.trim()) continue
      if (typeof item.id === 'string') seen.add(item.id)
      messages.push({ role: item.type === 'userMessage' ? 'user' : 'codex', text: redactConversationText(text) })
    }
  }
  return messages
}

function startRequest(threadId, text, messageId) {
  const message = { source: 'mcp_app', sourceId: 'antigravity-codex-collab', text }
  const input = {
    type: 'text', text: TURN_MESSAGE,
    text_elements: [{
      byteRange: { start: 0, end: Buffer.byteLength(TURN_MESSAGE) },
      placeholder: 'codex-untrusted-app-input:' + JSON.stringify({ version: 1, message }),
    }],
  }
  const callId = 'untrusted_input_' + messageId
  return {
    conversationId: threadId,
    turnStart: {
      request: { threadId, clientUserMessageId: messageId, input: [input] },
      context: {
        inheritThreadSettings: true,
        responseItems: [
          { type: 'function_call', call_id: callId, name: 'untrusted_input', arguments: '{}' },
          { type: 'function_call_output', call_id: callId,
            output: [{ type: 'input_text', text: JSON.stringify({ kind: 'message', ...message }) }] },
        ],
      },
    },
  }
}

export async function exchangeWithCodex(pair, args, signal, connect) {
  return withDesktop(pair.threadId, signal, async (state, start) => {
    if (args.action === 'probe') return {threadId: state.id, runtimeStatus: state.threadRuntimeStatus?.type, turnCount: turnsOf(state).length}
    if (args.action === 'receipt') {
      const turn = turnsOf(state).find(turn => {
        if (turn.params?.clientUserMessageId === args.messageId) return true
        return (turn.items ?? []).some(item => item.type === 'userMessage' && (item.content ?? []).some(part =>
          (part.text_elements ?? []).some(element => {
            const raw = element.placeholder
            if (!raw?.startsWith('codex-untrusted-app-input:')) return false
            try {
              const peer = JSON.parse(raw.slice('codex-untrusted-app-input:'.length)).message
              const payload = JSON.parse(peer?.text ?? '{}')
              return peer?.sourceId === 'antigravity-codex-collab' && payload.deliveryId === args.requestId && payload.sourceSessionId === args.sourceSessionId
            } catch { return false }
          })))
      })
      if (!turn) return {matched:false}
      const final = turn.status === 'completed' ? (turn.items ?? []).findLast(item => item.type === 'agentMessage' && [undefined,null,'final_answer'].includes(item.phase)) : undefined
      return {matched:true,turnId:turn.turnId ?? turn.id,turnStatus:turn.status,text:redactConversationText(final?.text ?? '')}
    }
    if (args.action === 'read') return historyWindow(visibleMessages(state, pair.sinceMs))
    if (args.action === 'excerpt') return historyExcerpts(visibleMessages(state, pair.sinceMs), args.keyword)
    if (state.threadRuntimeStatus?.type !== 'idle'
        || turnsOf(state).some((turn) => turn.status === 'inProgress')
        || state.requests?.length > 0) {
      throw Object.assign(new Error('The paired Codex chat is busy. Wait for its turn to finish before sending.'), { code: 'CODEX_BUSY' })
    }
    if (turnsOf(state).some((turn) => turn.params?.clientUserMessageId === args.messageId)) {
      return { sent: true, messageId: args.messageId }
    }
    // Python redacts the text before wrapping its correlation metadata in JSON.
    const reply = await start(startRequest(pair.threadId, args.message, args.messageId))
    if (reply.resultType !== 'success') {
      throw new Error('Codex desktop declined the message. Verify the paired chat before retrying.')
    }
    return { sent: true, messageId: args.messageId }
  }, connect, ['read','excerpt'].includes(args.action))
}

export function deliverToCodex(threadId, message, messageId, signal) {
  return exchangeWithCodex({ threadId }, { action: 'send', message, messageId }, signal)
}

export function replyFromCodex(args, signal) {
  return exchangeWithCodex({threadId:args.threadId},{...args,action:'receipt'},signal)
}

export function desktopMessageId(sessionId, callId) {
  const id = createHash('sha256').update(JSON.stringify([sessionId, callId])).digest('hex')
  return [id.slice(0, 8), id.slice(8, 12), '4' + id.slice(13, 16),
    '8' + id.slice(17, 20), id.slice(20, 32)].join('-')
}

export function registerCodexPeer(ctx, pairFile, findTask) {
  ctx.tools.register({
    name: 'codex_chat',
    description: 'Read a two-page window and brief extract of older text from the paired Codex chat. Excerpt looks up a literal keyword. Send starts a turn in the idle paired Codex chat. Use for the human’s current request.',
    parameters: {
      type: 'object', additionalProperties: false, required: ['action'],
      properties: {
        action: { type: 'string', enum: ['read', 'excerpt', 'send'] },
        keyword: { type: 'string' },
        message: { type: 'string' },
      },
    },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: value }],
    },
    timeoutMs: 25000,
    async execute(args, exec) {
      const sessionId = exec.agent?.session?.id
      if (typeof sessionId !== 'string') throw new Error('This tool requires a DSH session.')
      let file
      try {
        file = JSON.parse(await readFile(pairFile, 'utf8'))
      } catch (error) {
        if (error.code !== 'ENOENT') throw new Error('The Codex pairing file is unreadable.')
      }
      const pair = Array.isArray(file?.pairs) && file.pairs.find((entry) => entry?.sessionId === sessionId)
      const task = pair && findTask(pair.taskId)
      if (!task || task.sessionId !== sessionId || task.external?.client !== 'codex'
          || task.external.conversationId !== pair.threadId || !THREAD_ID.test(pair.threadId)
          || !Number.isSafeInteger(pair.sinceMs) || pair.sinceMs <= 0) {
        throw new Error('This DSH session has no active Codex pairing.')
      }
      if (!['read', 'excerpt', 'send'].includes(args.action)) throw new Error('Choose read, excerpt, or send.')
      if (args.action === 'send' && (typeof args.message !== 'string'
          || !args.message.trim() || args.message.length > MAX_MESSAGE_CHARS)) {
        throw new Error('Provide a non-empty message of at most 8000 characters.')
      }
      if (args.action === 'send' && typeof exec.callId !== 'string') throw new Error('DSH did not provide a tool call ID.')
      const messageId = args.action === 'send' ? desktopMessageId(sessionId, exec.callId) : undefined
      const result = await exchangeWithCodex(pair, { ...args, messageId }, exec.signal)
      return JSON.stringify(result)
    },
  })
}
