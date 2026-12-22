import { strict as assert } from 'node:assert'
import { existsSync, readFileSync } from 'node:fs'
import { test } from 'node:test'
import { observeProjections } from '../studies/capture.mjs'
import { inspectRun } from '../studies/prompt.mjs'
import { reconcile, withProjectionLog } from '../studies/projection-log.mjs'

const session = { header: { id: 'one' } }
const input = { axes: [{ key: 'v', question: '原件上写了什么？' }], goals: ['v'], documents: { doc: '甲' } }
const call = { type: 'tool_call', callId: 'read', tool: 'lantern_project', input }
const result = JSON.stringify({
  manifest: { plugin_id: 'lantern.projection' },
  result: { status: 'resolved', cycles: [{ observed: {
    v: { status: 'known', quote: '甲', source: 'doc', value: '甲' },
  } }] },
  bundle: { text: '测试'.repeat(2200) },
})
const clipped = Buffer.from(result).subarray(0, 8192).toString().replace(/\uFFFD$/, '')
const events = [
  { type: 'session', sessionId: 'one' },
  call,
  { type: 'tool_result', callId: 'read', status: 'completed', truncated: true, result: clipped },
  { type: 'final', sessionId: 'one', reason: { kind: 'completed' }, text: '甲' },
]
const receipt = { sessionId: 'one', callId: 'read', input: JSON.stringify(input), result }

test('only a complete append from the same session and projection can recover a clipped result', () => {
  const records = []
  const observe = observeProjections(entry => records.push(entry))
  const start = { type: 'tool/call', data: { name: call.tool, callId: call.callId, arguments: receipt.input } }
  const end = { type: 'tool/result', surfaceOp: 'append', data: {
    message: { toolCallId: call.callId, content: [{ type: 'text', text: result }] },
  } }
  observe(session, { ...start, data: { ...start.data, name: 'other' } })
  observe(session, end)
  observe(session, start)
  observe({ header: { id: 'other' } }, end)
  observe(session, { ...end, surfaceOp: 'replace' })
  observe(session, { type: 'assistant/message' })
  assert.deepEqual(records, [])
  observe(session, end)
  observe(session, end)
  assert.deepEqual(records, [receipt])
  const full = reconcile(events, JSON.stringify(records[0]))
  assert.deepEqual(full.recovered, ['read'])
  assert.equal(events[2].truncated, true)
  assert.equal(inspectRun('one', events, 0).status, 'questions_only')
  const run = inspectRun('one', full.events, 0, input.documents)
  assert.equal(run.status, 'review')
  assert.deepEqual(run.projects[0].readings[0].origins, ['doc'])
  assert.equal(inspectRun('one', full.events, 1).status, 'incomplete')
})

test('mismatched, duplicate, broken and incomplete records cannot upgrade an assessment', () => {
  const wire = JSON.stringify(receipt)
  for (const bad of ['', wire + '\n' + wire, wire.slice(0, -2), ...[
    { sessionId: 'two' }, { callId: 'other' }, { input: '{}' },
    { result: result.replace('甲', '乙') }, { result: result.slice(0, -1) },
  ].map(change => JSON.stringify({ ...receipt, ...change }))]) {
    assert.deepEqual(reconcile(events, bad), { events, recovered: [] })
  }
  for (const [index, change] of [[1, { truncated: true }], [1, { tool: 'other' }],
    [2, { status: 'error' }], [2, { result: clipped.slice(0, 3) }]]) {
    const modified = events.map((event, i) => i === index ? { ...event, ...change } : event)
    assert.deepEqual(reconcile(modified, wire), { events: modified, recovered: [] })
  }
})

test('the study overlay is removed even if the headless launch fails', () => {
  let path
  assert.throws(() => withProjectionLog(file => {
    path = file
    const [{ insert }] = JSON.parse(readFileSync(file, 'utf8'))
    assert.equal(insert.length, 1)
    assert.ok(existsSync(insert[0].name))
    throw new Error('failed launch')
  }), /failed launch/)
  assert.equal(existsSync(path), false)
})
