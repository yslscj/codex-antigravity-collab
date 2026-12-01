// One attempt only. A lost acknowledgment is uncertain, never retried here.
import { deliverToCodex, replyFromCodex } from './codex-peer.mjs'
let body = ''
for await (const chunk of process.stdin) body += chunk
try {
  const a = JSON.parse(body)
  const result = a.action === 'receipt' ? await replyFromCodex(a) : await deliverToCodex(a.threadId, a.message, a.messageId)
  console.log(JSON.stringify({ status: 'sent', ...result }))
} catch (error) {
  const code = error.code
  const confirmedUnsent = error.deliveryAttempted === false
  const status = confirmedUnsent && ['CODEX_BUSY', 'CODEX_CHAT_NOT_OPEN', 'CODEX_CONNECTION_UNAVAILABLE'].includes(code) ? 'queued'
    : confirmedUnsent || code === 'UNSUPPORTED_PEER_INPUT' ? 'error' : 'uncertain'
  console.log(JSON.stringify({ status, code: code ?? 'DELIVERY_UNCERTAIN', confirmedUnsent, error: error.message }))
}
