import { strict as assert } from 'node:assert'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { assessExtension } from '../studies/coverage.mjs'
import { benchmark, firstSeparated, reviewGrowth, timingWorlds, trials } from '../studies/growth.mjs'
import { inspectRun } from '../studies/prompt.mjs'

test('same readings, different joint constraints, different minimum questions', () => {
  const shared = benchmark(trials.shared)
  const varying = benchmark(trials.varying)
  assert.deepEqual(trials.shared.documents, trials.varying.documents)
  assert.deepEqual(shared.initial.minimum, { keys: ['n9', 'n11'], cost: 2 })
  assert.deepEqual(shared.initial.separated, { average: 0, n9: 7, n11: 7 })
  assert.deepEqual(shared.after, { status: 'settled', compatible: 1, outcomes: ['甲'] })
  assert.equal(varying.initial.status, 'ambiguous')
  assert.equal(varying.initial.unresolved, 4)
  assert.equal(varying.initial.minimum, null)
  assert.deepEqual(varying.after.outcomes, ['甲', '乙'])
  assert.equal(varying.next, 13)
  assert.deepEqual(varying.predictions, { 甲: [64, 65, 66], 乙: [61, 62, 63] })
  const states = timingWorlds(false, [9, 11])
  const [a, b] = varying.after.witness.map(i => states[i])
  assert.notEqual(a.outcome, b.outcome)
  assert.deepEqual(a.readings, b.readings)
})

test('a distinguishing probe can still refute every explanation', () => {
  const yes = benchmark(trials.separating)
  const neither = benchmark(trials.outside)
  assert.deepEqual(yes.initial, neither.initial)
  assert.deepEqual(yes.initial.minimum, { keys: ['n14'], cost: 1 })
  assert.deepEqual(yes.after.outcomes, ['乙'])
  assert.equal(neither.after.status, 'incompatible')
  assert.deepEqual(neither.after.outcomes, [])
  assert.equal(neither.next, null)
  for (const { task } of Object.values(trials)) {
    assert.doesNotMatch(task.join('\n'), /13|lantern|axes|n14|separable|minimum/i)
  }
})

test('ungrouped and shared offsets agree with grouping by all available joint readings', () => {
  let comparisons = 0
  for (const shared of [true, false]) {
    const worlds = timingWorlds(shared, [9, 11, 14])
    const keys = ['average', 'n9', 'n11', 'n14']
    const subsets = Array.from({ length: 16 }, (_, mask) => keys.filter((_, i) => mask & (1 << i)))
    for (const selected of subsets) {
      const report = assessExtension(worlds, { candidates: selected.map(key => ({ key })) })
      const sufficient = subsets.filter(row => row.every(k => selected.includes(k))).filter(row => {
        const groups = new Map()
        for (const world of worlds) {
          const key = JSON.stringify(row.map(k => world.readings[k]))
          if (groups.has(key) && groups.get(key) !== world.outcome) return false
          groups.set(key, world.outcome)
        }
        return true
      })
      assert.equal(report.status, sufficient.length ? 'separable' : 'ambiguous')
      if (sufficient.length) {
        assert.equal(report.minimum.keys.length, Math.min(...sufficient.map(row => row.length)))
        assert.ok(sufficient.some(row => row.join() === report.minimum.keys.join()))
      } else {
        const [x, y] = report.witness.map(i => worlds[i])
        assert.notEqual(x.outcome, y.outcome)
        assert.ok(selected.every(k => x.readings[k] === y.readings[k]))
      }
      comparisons++
    }
  }
  assert.equal(comparisons, 32)
})

test('the proposed next setting is the first with disjoint possible reading sets', () => {
  let comparisons = 0
  for (let radius = 0; radius <= 6; radius++) {
    const offsets = Array.from({ length: 2 * radius + 1 }, (_, i) => i - radius)
    for (let slope = -5; slope <= 5; slope++) {
      for (const base of [0, 2, 10, 31]) {
        const guess = firstSeparated(base, slope, radius)
        let first = null
        for (let n = base + 1; n <= base + 2 * radius + 2; n++) {
          const a = new Set(offsets.map(e => 8 * n + e))
          const b = offsets.map(e => (8 + slope) * n - slope * base + e)
          if (b.every(value => !a.has(value))) {
            first = n
            break
          }
        }
        assert.equal(guess, first)
        comparisons++
      }
    }
  }
  assert.equal(comparisons, 308)
  assert.throws(() => firstSeparated(10, 1, -1), /nonnegative/)
  assert.throws(() => firstSeparated(Number.MAX_SAFE_INTEGER, 1, 0), /safe integer range/)
})

test('a probe with overlapping predictions may help, but cannot guarantee separation', () => {
  const worlds = timingWorlds(false, [11, 13])
  const near = assessExtension(worlds, { candidates: [{ key: 'n11' }] })
  assert.equal(near.status, 'ambiguous')
  assert.ok(near.separated.n11 > 0)
  assert.deepEqual(assessExtension(worlds, { observed: { n11: 56 } }).outcomes, ['甲'])
  const after = assessExtension(worlds, { observed: { n11: 55 }, candidates: [{ key: 'n13' }] })
  assert.deepEqual(after.minimum.keys, ['n13'])
  assert.equal(assessExtension(worlds, { observed: { n11: 56, n13: 62 } }).status, 'incompatible')
  assert.equal(assessExtension(worlds, { candidates: [{ key: 'n13' }], maxStates: 1 }).minimum, null)
  assert.throws(() => assessExtension(worlds, { observed: { n11: null } }), /Invalid observation/)
  assert.throws(() => assessExtension(worlds, { candidates: [{ key: 'outcome' }] }), /Incomplete/)
  assert.throws(() => assessExtension(worlds, {
    observed: { base: 50 }, candidates: [{ key: 'base' }],
  }), /unique/)
  assert.throws(() => assessExtension([{ outcome: 1, readings: { x: null } }],
    { candidates: [{ key: 'x' }] }), /Incomplete/)
})

test('choose the lighter arm setting before looking up any balance table outcomes', () => {
  const settings = [1, 2, 3, 4, 5]
  const plans = []
  for (const left of settings) {
    for (const right of settings) {
      if (left === right) continue
      const light = Math.min(left, right)
      const heavy = Math.max(left, right)
      const direction = (l, r) => l > r ? 'L' : l < r ? 'R' : 'B'
      const inputs = arm => [left, left === light ? arm : 1, right, right === light ? arm : 1]
      const prediction = arm => {
        const [a, b, c, d] = inputs(arm)
        return direction(a * b, c * d)
      }
      const load = direction(left, right)
      const worlds = [() => load, prediction].map((fn, outcome) => ({
        outcome, readings: Object.fromEntries(settings.map(k => [k, fn(k)])),
      }))
      const candidates = settings.slice(1).map(k => ({ key: String(k), cost: k }))
      const result = assessExtension(worlds, { observed: { 1: load }, candidates })
      const k = Number(result.minimum.keys[0])
      assert.equal(k, Math.ceil(heavy / light))
      const opposite = settings.find(n => prediction(n) !== 'B' && prediction(n) !== load)
      assert.equal(opposite ?? null, heavy < 5 * light ? Math.floor(heavy / light) + 1 : null)
      plans.push({ inputs, prediction, load, k, opposite })
    }
  }
  const rows = readFileSync(new URL('../../lantern/data/balance-scale.data', import.meta.url), 'utf8')
    .trim().split(/\r?\n/).map(line => [line.slice(2), line[0]])
  const table = new Map(rows)
  assert.equal(table.size, 625)
  assert.equal(plans.length, 20)
  assert.equal(plans.filter(plan => !plan.opposite).length, 2)
  for (const { inputs, prediction, load, k, opposite } of plans) {
    const observed = n => table.get(inputs(n).join(','))
    assert.equal(observed(1), load)
    assert.equal(observed(k), prediction(k))
    assert.notEqual(observed(k), load)
    if (opposite) assert.equal(observed(opposite), load === 'L' ? 'R' : 'L')
  }
})

test('only exact, quoted, active first-round readings narrow the candidate set', () => {
  const { documents } = trials.shared
  const axes = [{ key: 'left', question: '工单9显示多少秒？' }, { key: 'right', question: '工单11显示多少秒？' }]
  const observed = {
    left: { source: '工单9', status: 'known', quote: documents.工单9, value: '45' },
    right: { source: '工单11', status: 'known', quote: documents.工单11, value: '55秒' },
  }
  function audit(id, patch = {}, result = {}) {
    const input = { documents, axes, goals: ['left', 'right'], ...patch }
    return reviewGrowth(inspectRun(id, [
      { type: 'session', sessionId: 't' },
      { type: 'tool_call', tool: 'lantern_project', callId: 'one', input },
      { type: 'tool_result', callId: 'one', status: 'completed', ...result,
        result: JSON.stringify({ result: { status: 'resolved', cycles: [{ observed }] } }) },
      { type: 'final', sessionId: 't', reason: { kind: 'completed' }, text: '待复核' },
    ], 0, trials[id].documents))
  }
  assert.equal(audit('shared').fromExcerpts.status, 'settled')
  assert.equal(audit('varying').fromExcerpts.status, 'ambiguous')
  const omitted = audit('outside')
  assert.deepEqual(omitted.unconfirmed, ['n14'])
  assert.equal(omitted.fromExcerpts.status, 'ambiguous')
  assert.equal(omitted.withRemainingRecords.status, 'separable')
  assert.equal(omitted.allRecords.status, 'incompatible')
  for (const input of [{ goals: ['left'] }, { facts: { right: '55秒' } },
    { documents: { ...documents, 工单11: '替换后的文字' } }]) {
    const report = audit('shared', input)
    assert.equal(report.fromExcerpts.status, 'ambiguous')
    assert.deepEqual(report.withRemainingRecords.minimum.keys, ['n11'])
  }
  assert.deepEqual(audit('shared', {}, { truncated: true }), { status: 'questions_only' })
  assert.deepEqual(audit('shared', {}, { status: 'error' }), { status: 'incomplete' })
})
