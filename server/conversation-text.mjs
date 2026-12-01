const SECRET = '[credential redacted]'
export const HISTORY_PAGE_CHARS = 1500

export function redactConversationText(text) {
  return String(text ?? '')
    .replace(/-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----[\s\S]*?-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----/g, SECRET)
    .replace(/\b(?:sk-|dshb_|gh[pousr]_|github_pat_|xox[baprs]-|AIza|hf_|gsk_|rk_live_)[\w-]{12,}/gi, SECRET)
    .replace(/\b(?:AKIA|ASIA)[A-Z0-9]{16}\b/g, SECRET)
    .replace(/\beyJ[\w-]+\.[\w-]+\.[\w-]{8,}\b/g, SECRET)
    .replace(/\bBearer\s+[\w.~+/-]{8,}={0,2}/gi, 'Bearer ' + SECRET)
    .replace(/((?:["']?\b(?:[\w-]*(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret[_-]?access[_-]?key)|authorization|password|passwd|token|secret)\b["']?)\s*[:=]\s*)(?:"[^"\r\n]+"|'[^'\r\n]+'|[\w.~+/%-]{8,})/gi,
      (match, label) => match.slice(label.length).includes(SECRET) ? match : label + SECRET)
}

export function publicText(parts) {
  if (!Array.isArray(parts)) return ''
  return parts.filter((part) => part?.type === 'text' && typeof part.text === 'string'
      && !part.text_elements?.some((element) => element.placeholder?.startsWith('codex-untrusted-app-input:')))
    .map((part) => part.text).join('\n')
}

export function readOffset(raw) {
  if (raw === undefined || raw === null || raw === '') return 0
  if (typeof raw !== 'string' || !/^\d{1,10}$/.test(raw)) throw new Error('Invalid conversation cursor.')
  return Number(raw)
}

function textParts(items, partChars) {
  const parts = []
  for (const item of items) {
    const text = redactConversationText(item.text)
    let index = 0
    let part = 0
    while (index < text.length) {
      let end = Math.min(index + partChars, text.length)
      if (end < text.length && /[\uD800-\uDBFF]/.test(text[end - 1])) end--
      parts.push({ ...item, part: ++part, text: text.slice(index, end) })
      index = end
    }
  }
  return parts
}

export function textPage(items, offset = 0, maxChars = 16000) {
  const parts = textParts(items, 8000)
  const messages = []
  let position = offset
  let size = 0
  while (position < parts.length && messages.length < 40) {
    const next = parts[position]
    if (size + next.text.length > maxChars && messages.length > 0) break
    messages.push(next)
    size += next.text.length
    position++
  }
  return { messages, nextOffset: position < parts.length ? position : null }
}

export function shortHistorySummary(items) {
  const visible = items.filter(item => typeof item.text === 'string' && item.text.trim())
  const count = Math.min(visible.length, 6)
  return Array.from({ length: count }, (_, index) => {
    const item = visible[Math.floor(index * (visible.length - 1) / Math.max(count - 1, 1))]
    const line = redactConversationText(item.text).replace(/\s+/gu, ' ').trim()
    return { role: item.role, text: Array.from(line).slice(0, 110).join('') }
  })
}

export function historyWindow(items) {
  const parts = textParts(items, HISTORY_PAGE_CHARS)
  const pages = []
  let end = parts.length
  while (end > 0 && pages.length < 2) {
    let begin = end
    let chars = 0
    while (begin > 0 && end - begin < 12 && chars + parts[begin - 1].text.length <= HISTORY_PAGE_CHARS) {
      chars += parts[--begin].text.length
    }
    pages.unshift(parts.slice(begin, end))
    end = begin
  }
  return {
    kind: 'bridge.history.window',
    pages,
    olderParts: end,
    summary: shortHistorySummary(parts.slice(0, end)),
  }
}

export function historyExcerpts(items, keyword) {
  const term = typeof keyword === 'string' ? keyword.trim() : ''
  if (term.length < 2 || term.length > 120) throw new Error('Enter a keyword of 2 to 120 characters.')
  const quoted = term.replace(/[.*+?^\${}()|[\]\\]/g, '\\$&')
  const expression = new RegExp(quoted, 'iu')
  const matches = []
  for (let index = items.length - 1; index >= 0 && matches.length < 5; index--) {
    const item = items[index]
    const text = redactConversationText(item.text)
    const match = expression.exec(text)
    if (!match) continue
    const start = Math.max(match.index - 85, 0)
    const end = Math.min(match.index + match[0].length + 85, text.length)
    matches.push({ ...item, text: text.slice(start, end), start, end })
  }
  return { kind: 'bridge.history.excerpts', matches }
}
