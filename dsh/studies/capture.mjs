// Research-only DSH overlay for a fresh headless child. Its bounded JSON
// log is unchanged. A private pipe carries only completed Lantern projections
// from the current turn, never assistant messages or other tool results.
import { writeSync } from 'node:fs'

export const name = 'lantern-study-capture'

export function observeProjections(emit) {
  const pending = new WeakMap()
  return (session, event) => {
    if (!session?.header?.id) return
    if (event.type === 'tool/call' && event.data.name === 'lantern_project') {
      if (!pending.has(session)) pending.set(session, new Map())
      pending.get(session).set(event.data.callId, event.data.arguments)
      return
    }
    if (event.type !== 'tool/result' || event.surfaceOp !== 'append') return
    const message = event.data.message
    const callId = message.toolCallId
    const input = pending.get(session)?.get(callId)
    if (!input) return
    pending.get(session).delete(callId)
    if (message.isError || event.data.error) return
    const result = message.content.filter(b => b.type === 'text').map(b => b.text).join('')
    if (Buffer.byteLength(result) <= 8192) return
    emit({ sessionId: session.header.id, callId, input, result })
  }
}

export function apply(ctx) {
  if (process.env.LANTERN_STUDY_PROJECTION_PIPE !== '3') return
  ctx.on('session/event', observeProjections(record => {
    const line = Buffer.from(JSON.stringify(record) + '\n')
    if (line.length > 2 * 1024 * 1024) return
    // Any unavailable or incomplete capture leaves the normal no-credit
    // truncation policy in force. Never interfere with tool execution.
    try { writeSync(3, line) } catch {}
  }))
}
