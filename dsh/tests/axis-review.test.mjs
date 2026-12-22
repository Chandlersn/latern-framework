import { strict as assert } from 'node:assert'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { assessCoverage } from '../studies/coverage.mjs'
import { documents, inspectRun } from '../studies/prompt.mjs'
import { questionSheet, reviewFirst } from '../studies/review.mjs'

test('all three-bit functions and initial subsets agree with grouping by observed values', () => {
  const inputs = Array.from({ length: 8 }, (_, i) => i)
  const bits = [1, 2, 4]
  let sufficient = 0
  for (let table = 0; table < 256; table++) {
    const output = x => (table >> x) & 1
    const pairs = inputs.flatMap(x => inputs.filter(y => x < y && output(x) !== output(y))
      .map(y => ({ id: x + '/' + y, diff: x ^ y })))
    for (const selected of inputs) {
      const axes = bits.filter(b => selected & b).map(b => ({
        key: String(b), covers: pairs.filter(p => p.diff & b).map(p => p.id),
      }))
      const coverage = assessCoverage(pairs.map(p => p.id), axes)
      // Independent oracle: each group of indistinguishable inputs must
      // have a constant output. No counterexample list is needed here.
      const groups = new Map()
      for (const x of inputs) {
        const key = x & selected
        if (!groups.has(key)) groups.set(key, new Set())
        groups.get(key).add(output(x))
      }
      const enough = [...groups.values()].every(values => values.size === 1)
      assert.equal(coverage.missing.length === 0, enough)
      if (enough) sufficient++
      // Exhaust all subsets, including when the original plan is incomplete.
      const choices = inputs.filter(s => (s & selected) === s &&
        pairs.every(p => !(p.diff & selected) || (p.diff & s)))
      assert.ok(choices.includes(coverage.minimum.keys.reduce((s, b) => s | Number(b), 0)))
      assert.equal(coverage.minimum.keys.length,
        Math.min(...choices.map(s => bits.filter(b => b & s).length)))
    }
  }
  assert.equal(sufficient, 318)
})

test('all minimum subsets on the first 32 wine records lose distinctions in the full table', () => {
  const file = new URL('../../lantern/data/winequality-white.csv', import.meta.url)
  const [header, ...rows] = readFileSync(file, 'utf8').trim().replaceAll('"', '')
    .split(/\r?\n/).map(line => line.split(';'))
  const fields = header.slice(0, -1)
  const sample = rows.slice(0, 32)
  const pairs = sample.flatMap((x, i) => sample.flatMap((y, j) =>
    i < j && x.at(-1) !== y.at(-1) ? [{ id: i + '/' + j, x, y }] : []))
  const axes = fields.map((key, i) => ({
    key, covers: pairs.filter(p => p.x[i] !== p.y[i]).map(p => p.id),
  }))
  const result = assessCoverage(pairs.map(p => p.id), axes)
  assert.equal(rows.length, 4898)
  assert.equal(pairs.length, 301)
  assert.deepEqual(result.missing, [])
  assert.equal(result.minimum.keys.length, 2)

  function conflicts(records, columns) {
    const groups = new Map()
    for (const row of records) {
      const key = columns.map(i => row[i]).join(';')
      if (!groups.has(key)) groups.set(key, new Set())
      groups.get(key).add(row.at(-1))
    }
    return [...groups.values()].filter(values => values.size > 1).length
  }
  const columns = fields.map((_, i) => i)
  assert.ok(columns.every(i => conflicts(sample, [i]) > 0))
  const tied = columns.flatMap(i => columns.slice(i + 1).map(j => [i, j]))
    .filter(pair => conflicts(sample, pair) === 0)
  const failures = tied.map(pair => conflicts(rows, pair))
  assert.equal(tied.length, 48)
  assert.equal(Math.min(...failures), 138)
  assert.equal(Math.max(...failures), 785)
  assert.equal(conflicts(rows, columns), 0)
})

test('individual removals need not combine, and an unmeasured counterexample stays open', () => {
  const axes = [
    { key: 'a', covers: ['x'], cost: 4 },
    { key: 'b', covers: ['x'] },
    { key: 'c', covers: ['y'] },
  ]
  const required = ['x', 'y', 'z', 'other']
  const result = assessCoverage(required, axes, { counter: ['y', 'z'] })
  assert.deepEqual(result.removable, ['a', 'b'])
  assert.deepEqual(result.missingCounter, ['z'])
  assert.deepEqual(result.minimum, { keys: ['b', 'c'], cost: 2 })
  const together = [...axes, { key: 'both', covers: ['x', 'y'], cost: 7 }]
  assert.deepEqual(assessCoverage(required, together).minimum, { keys: ['both'], cost: 7 })
  const limited = assessCoverage(required, axes, { maxStates: 2 })
  assert.equal(limited.minimum, null)
  assert.deepEqual(limited.missing, ['z', 'other'])
  assert.throws(() => assessCoverage(required, [...axes, axes[0]]), /unique/)
  assert.throws(() => assessCoverage(['x'], axes), /Unknown distinction/)
  assert.throws(() => assessCoverage(['x'], [{ key: 'q', covers: ['x'], cost: 0 }]), /positive/)
})

const a = { key: 'a', question: '日志写的实际开馆日？' }
const b = { key: 'b', question: '验收单写的实际开馆日？' }
const diary = { status: 'known', source: '展务日志', quote: '林桥展实际开馆日为周四', value: '周四' }
const other = { status: 'known', source: '验收单', quote: '林桥展实际开馆日为周五', value: '周五' }

function replay(id, calls = [], exitCode = 0) {
  return inspectRun(id, [
    { type: 'session', sessionId: '1' },
    ...calls.flatMap(({ observed, ...input }, i) => [
      { type: 'tool_call', callId: String(i), tool: 'lantern_project',
        input: { axes: [a, b], goals: ['a', 'b'], documents, ...input } },
      { type: 'tool_result', callId: String(i), status: 'completed',
        result: JSON.stringify({ result: { status: 'resolved', cycles: [{ observed }] } }) },
    ]),
    { type: 'final', sessionId: '1', reason: { kind: 'completed' }, text: '测试答复' },
  ], exitCode)
}

test('label questions without seeing readings, ignore inactive axes and later repairs', () => {
  const run = replay('agreement', [
    { goals: ['a'], observed: { a: diary, b: other } },
    { observed: { a: diary, b: other } },
  ])
  const sheet = questionSheet(run)
  assert.deepEqual(sheet.questions, [{ ...a, covers: null }])
  assert.deepEqual(sheet.sources, Object.keys(documents).map(key => ({ key, originals: [key] })))
  assert.doesNotMatch(JSON.stringify(sheet), /周四|周五|答复|observed|readings/)
  assert.equal(reviewFirst(run).status, 'needs_labels')
  sheet.questions[0].covers = ['log', 'receipt']
  assert.throws(() => reviewFirst(run, sheet), /at most one/)
  sheet.questions[0].covers = ['log']
  const result = reviewFirst(run, sheet)
  assert.equal(result.laterProjects, 1)
  assert.deepEqual(result.inactive, ['b'])
  assert.deepEqual(result.asked.missingCounter, ['receipt'])
  assert.deepEqual(result.unconfirmed, ['receipt'])
  assert.throws(() => reviewFirst(run, { ...sheet, sources: [] }), /Stale/)
  sheet.questions[0].question = b.question
  assert.throws(() => reviewFirst(run, sheet), /Stale/)
})

test('two correct excerpts assigned to opposite questions do not verify either answer', () => {
  const run = replay('agreement', [{ observed: { a: other, b: diary } }])
  const sheet = questionSheet(run)
  sheet.questions[0].covers = ['log']
  sheet.questions[1].covers = ['receipt']
  const result = reviewFirst(run, sheet)
  assert.deepEqual(result.asked.missing, [])
  assert.deepEqual(result.unconfirmed, [])
  assert.deepEqual(result.misdirected, ['a', 'b'])
  assert.deepEqual(result.missingLinked, ['log', 'receipt'])
})

test('only scoped original excerpts and exact values can be confirmed automatically', () => {
  const run = (row, sources = documents) => reviewFirst(replay('agreement', [
    { documents: sources, observed: { a: row, b: other } },
  ]))
  assert.deepEqual(run({ ...diary, source: 'copy' }, { ...documents, copy: documents.展务日志 }).unconfirmed, [])
  assert.deepEqual(run({ ...diary, source: 'both' }, {
    ...documents, both: documents.展务日志 + documents.验收单,
  }).unconfirmed, ['log'])
  assert.deepEqual(run(diary, { 展务日志: documents.验收单, 验收单: documents.展务日志 }).unconfirmed,
    ['log', 'receipt'])
  for (const patch of [{ value: '周' }, { quote: '周四' }, { status: 'conflict' }, { status: 'unknown' }]) {
    assert.deepEqual(run({ ...diary, ...patch }).unconfirmed, ['log'])
  }
})

test('changing the judgment changes required distinctions and does not invent an inspector', () => {
  const run = replay('review', [{
    axes: [{ key: 'a', question: '待整改的项目？' }, { key: 'b', question: '指示灯复验结论？' }],
    observed: {
      a: { ...diary, quote: '待整改项目为指示灯', value: '指示灯' },
      b: { ...other, quote: '指示灯复验结论为通过', value: '通过' },
    },
  }])
  assert.deepEqual(reviewFirst(run).unconfirmed, [])
  const sheet = questionSheet(run)
  sheet.questions[0].covers = ['item']
  sheet.questions[1].covers = ['outcome']
  assert.deepEqual(reviewFirst(run, sheet).asked.covered, ['item', 'outcome'])
  assert.throws(() => reviewFirst({ ...run, id: 'agreement' }, sheet), /Stale/)
})

test('incomplete runs and malformed goals receive no credit for avoiding the tool', () => {
  for (const id of ['simple', 'absent']) {
    assert.equal(reviewFirst(replay(id)).status, 'no_project')
    assert.equal(reviewFirst(replay(id, [{}])).status, 'unexpected_project')
    assert.equal(reviewFirst(replay(id, [], 1)).status, 'incomplete')
  }
  for (const input of [{ goals: ['c'] }, { axes: [a, a] }, { goals: ['a', 'a'] }]) {
    assert.equal(reviewFirst(replay('agreement', [input])).status, 'incomplete')
  }
})

test('only a clean turn cut at the projection result may retain a question-only review', () => {
  const session = { type: 'session', sessionId: '1' }
  const call = { type: 'tool_call', callId: 'abc', tool: 'lantern_project',
    input: { documents, axes: [a, b], goals: ['a', 'b'] } }
  const cut = { type: 'tool_result', callId: 'abc', status: 'completed', truncated: true, result: '{"result":' }
  const done = { type: 'final', sessionId: '1', reason: { kind: 'completed' }, text: '测试答复' }
  const events = [session, call, cut, done]
  const run = inspectRun('agreement', events, 0)
  assert.equal(run.status, 'questions_only')
  assert.equal(run.answer, undefined)
  const sheet = questionSheet(run)
  sheet.questions[0].covers = ['log']
  sheet.questions[1].covers = ['receipt']
  const result = reviewFirst(run, sheet)
  assert.equal(result.status, 'questions_only')
  assert.deepEqual(result.asked.missingCounter, [])
  for (const key of ['unconfirmed', 'missingLinked', 'misdirected', 'readings']) {
    assert.ok(!Object.hasOwn(result, key))
  }
  for (const failed of [
    [session, { ...call, truncated: true }, cut, done],
    [session, call, { ...cut, status: 'error' }, done],
    [session, call, { ...cut, truncated: false }, done],
    [session, call, cut, { type: 'error' }, done],
    [session, call, cut],
  ]) {
    assert.equal(inspectRun('agreement', failed, 0).status, 'incomplete')
  }
  assert.equal(inspectRun('agreement', events, 1).status, 'incomplete')
})
