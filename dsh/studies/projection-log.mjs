import { mkdtempSync, rmdirSync, unlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { isDeepStrictEqual } from 'node:util'

// Scope the additional plugin to this invocation. Only its path goes to disk.
export function withProjectionLog(run) {
  const dir = mkdtempSync(join(tmpdir(), 'lantern-study-'))
  const path = join(dir, 'capture.patch.json')
  try {
    const name = fileURLToPath(new URL('./capture.mjs', import.meta.url))
    writeFileSync(path, JSON.stringify([{ insert: [{ id: 'lantern-study-capture', name }] }]))
    return run(path)
  } finally {
    try { unlinkSync(path) } finally { rmdirSync(dir) }
  }
}

// Match the actual bounded text, not just the call id. Never patch a truncated
// input, a failed call, or a result without exactly one complete counterpart.
export function reconcile(events, pipe) {
  const unchanged = { events, recovered: [] }
  if (!pipe?.trim()) return unchanged
  const sessions = events.filter(e => e.type === 'session')
  if (sessions.length !== 1 || !sessions[0].sessionId) return unchanged
  try {
    const captures = pipe.trim().split(/\r?\n/).map(line => JSON.parse(line))
    const recovered = []
    const restored = events.map(e => {
      if (e.type !== 'tool_result' || !e.truncated || e.status !== 'completed' ||
          e.error || typeof e.result !== 'string' || !e.result) return e
      const calls = events.filter(c => c.type === 'tool_call' && c.callId === e.callId)
      const matches = captures.filter(c => c.sessionId === sessions[0].sessionId && c.callId === e.callId)
      if (calls.length !== 1 || calls[0].tool !== 'lantern_project' || calls[0].truncated ||
          matches.length !== 1) return e
      const { input, result } = matches[0]
      if (!isDeepStrictEqual(calls[0].input, JSON.parse(input)) ||
          typeof result !== 'string' || Buffer.byteLength(result) <= 8192) return e
      const prefix = Buffer.from(result).subarray(0, 8192).toString().replace(/\uFFFD$/, '')
      if (prefix !== e.result) return e
      const body = JSON.parse(result)
      if (body?.manifest?.plugin_id !== 'lantern.projection' || !Array.isArray(body.result?.cycles)) return e
      recovered.push(e.callId)
      return { ...e, truncated: false, result }
    })
    return { events: restored, recovered }
  } catch {
    return unchanged
  }
}
