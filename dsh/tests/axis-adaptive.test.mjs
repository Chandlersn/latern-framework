import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { assessSupport } from '../studies/coverage.mjs'
import { followPlan, planReadings } from '../studies/adaptive.mjs'
import { scenarios, trials } from '../studies/coexistence.mjs'
import { reference, review, trials as releases } from '../studies/release.mjs'
import { deviceWorlds, sensors } from '../studies/devices.mjs'

const verified = value => ({ verified: true, value })
const inputs = Array.from({ length: 8 }, (_, i) => i)
const bits = [1, 2, 4]
const axes = keys => keys.map(key => ({ key }))

// Independent oracle. Allow an early stop at any mixed leaf. In a binary
// table its union is {0, 1}, so only singleton labels retain an extra value.
function trees(xs, labels, costs) {
  if (xs.every(x => labels[x] === labels[xs[0]])) return [[0, 0, 0]]
  const options = [[0, 0, xs.filter(x => labels[x] !== 3).length]]
  for (const bit of bits) {
    const left = xs.filter(x => !(x & bit))
    const right = xs.filter(x => x & bit)
    if (!left.length || !right.length) continue
    const a = trees(left, labels, costs)
    const b = trees(right, labels, costs)
    for (const [m, s, p] of a) for (const [n, t, q] of b) {
      options.push([costs[bit] + Math.max(m, n), costs[bit] * xs.length + s + t, p + q])
    }
  }
  return options
}

test('adaptive paths match full answers and exhaustive trees over 2,048 tables and scopes', () => {
  const counts = { settled: [0, 0, 0], indistinguishable: [0, 0, 0], separable: [0, 0, 0], partial: [0, 0, 0] }
  let shortPlans = 0
  let shortPaths = 0
  for (let table = 0; table < 256; table++) {
    const rows = inputs.map(x => ({
      outcome: { f: (table >> x) & 1 },
      readings: Object.fromEntries(bits.map(b => [b, x & b])),
    }))
    for (const scope of inputs) {
      const xs = inputs.filter(x => (x & scope) === x)
      const labels = xs.map(x => inputs.reduce((seen, i) =>
        (i & scope) === x ? seen | (1 << rows[i].outcome.f) : seen, 0))
      const full = Object.fromEntries(xs.map((x, i) => [x, labels[i]]))
      for (const costs of [{ 1: 1, 2: 1, 4: 1 }, { 1: 3, 2: 1, 4: 2 }]) {
        const candidates = bits.filter(b => scope & b).map(b => ({ key: String(b), cost: costs[b] }))
        const plan = planReadings(rows, { candidates })
        assert.equal(plan.groups, xs.length)
        assert.equal(plan.unresolved, labels.filter(n => n === 3).length)
        const options = trees(xs, full, costs)
        const best = options.filter(t => !t[2]).sort(([a, b], [c, d]) => a - c || b - d)[0]
        assert.deepEqual([plan.worstCost, plan.totalCost, plan.extra], best)
        for (let budget = 0; budget < plan.fullCost; budget++) {
          shortPlans++
          const partial = planReadings(rows, { candidates, budget, allowPartial: true })
          const [, cost, extra] = options.filter(t => t[0] <= budget)
            .sort((a, b) => a[2] - b[2] || a[1] - b[1])[0]
          assert.deepEqual([partial.totalCost, partial.extra], [cost, extra])
          let charged = 0
          let loss = 0
          let unresolved = 0
          for (const x of xs) {
            shortPaths++
            const run = followPlan(partial, key => verified(rows[x].readings[key]))
            assert.ok(run.spent <= budget)
            charged += run.spent
            const mask = run.trace.reduce((s, k) => s | Number(k), 0)
            const values = new Set(inputs.filter(i => (i & mask) === (x & mask)).map(i => rows[i].outcome.f))
            assert.deepEqual(new Set(run.outcomes.map(o => o.f)), values)
            if (values.size > 1) unresolved++
            loss += values.size - (full[x] === 3 ? 2 : 1)
            const incomplete = xs.some(i => (i & mask) === (x & mask) && full[i] !== full[x])
            assert.equal(run.status === 'budget', incomplete)
          }
          assert.deepEqual([charged, loss, partial.unresolved], [cost, extra, unresolved])
        }
        const runs = xs.map(x => {
          const run = followPlan(plan, k => verified(rows[x].readings[k]))
          assert.equal(run.outcomes.reduce((mask, { f }) => mask | (1 << f), 0), full[x])
          assert.equal(run.status, full[x] === 3 ? 'unresolved' : 'settled')
          assert.equal(new Set(run.trace).size, run.trace.length)
          assert.ok(run.trace.every(k => scope & Number(k)))
          assert.equal(run.spent, run.trace.reduce((sum, k) => sum + costs[k], 0))
          return run
        })
        assert.equal(plan.worstCost, Math.max(...runs.map(r => r.spent)))
        assert.equal(plan.totalCost, runs.reduce((s, r) => s + r.spent, 0))
        assert.equal(plan.worstReads, Math.max(...runs.map(r => r.trace.length)))
        assert.equal(plan.totalReads, runs.reduce((s, r) => s + r.trace.length, 0))
        if (costs[1] !== 1) continue
        const baseline = assessSupport(rows, { candidates })
        const fixed = baseline.minimumToPreserve.keys.length
        assert.ok(plan.worstReads <= fixed)
        counts[baseline.status][plan.worstReads < fixed ? 0 : plan.totalReads < fixed * xs.length ? 1 : 2]++
      }
    }
  }
  assert.deepEqual([shortPlans, shortPaths], [6586, 33716])
  assert.deepEqual(counts, {
    settled: [0, 0, 16], indistinguishable: [0, 0, 890],
    separable: [24, 240, 38], partial: [0, 432, 408],
  })
})

test('the deciding question can leave the possible answer set unchanged', () => {
  const rows = inputs.map(i => {
    const [x, y, z] = bits.map(b => !!(b & i))
    return { readings: { x, y, z }, outcome: { f: z ? x : y } }
  })
  const candidates = axes(['x', 'y', 'z'])
  const plan = planReadings(rows, { candidates })
  assert.equal(assessSupport(rows, { candidates }).minimumToPreserve.cost, 3)
  assert.equal(plan.worstReads, 2)
  for (const { readings, outcome } of rows) {
    const run = followPlan(plan, k => verified(readings[k]))
    assert.deepEqual(run.trace, ['z', readings.z ? 'x' : 'y'])
    assert.deepEqual(run.outcomes, [outcome])
  }
})

test('pruning to the unique static minimum can remove the best first question', () => {
  const candidates = axes([...sensors, 'checked'])
  const all = deviceWorlds(false)
  const rows = deviceWorlds()
  const fixed = assessSupport(rows, { candidates }).minimumToPreserve.keys
  assert.deepEqual(fixed, sensors)
  for (const k of sensors) {
    const other = candidates.filter(a => a.key !== k)
    assert.equal(assessSupport(rows, { candidates: other }).status, 'partial')
  }
  assert.equal(planReadings(rows, { candidates: axes(fixed) }).worstReads, 3)
  const plan = planReadings(rows, { candidates })
  assert.equal(plan.groups, 18)
  assert.equal(plan.worstReads, 2)
  for (const { readings, outcome } of rows) {
    const run = followPlan(plan, k => verified(readings[k]))
    assert.deepEqual(run.trace, ['checked', readings.checked])
    assert.deepEqual(run.outcomes, [outcome])
  }
  // Drop only the guarantee that the named sensor tells the truth.
  const untrusted = planReadings(all, { candidates })
  assert.equal(untrusted.worstReads, 3)
  for (const { readings, outcome } of all) {
    const run = followPlan(untrusted, k => verified(readings[k]))
    assert.ok(!run.trace.includes('checked'))
    assert.deepEqual(run.outcomes, [outcome])
  }
})

test('conditional scope, duplicate worlds and unavoidable joint uncertainty', () => {
  const rows = [false, 0, '0'].flatMap(k => [false, true].map(x => ({
    readings: { k, unused: x }, outcome: { x, y: k === 0 ? !x : x },
  })))
  const plan = planReadings([...rows, ...rows.slice(0, 2)], { candidates: axes(['k']) })
  assert.equal(plan.groups, 3)
  assert.equal(plan.totalCost, 3)
  for (const k of [false, 0, '0']) {
    const run = followPlan(plan, () => verified(k))
    assert.equal(run.status, 'unresolved')
    assert.deepEqual(run.outcomes, rows.filter(r => r.readings.k === k).map(r => r.outcome))
  }
})

test('spare budget in a short branch improves the global mean at equal worst cost', () => {
  const rows = []
  for (const [route, fast, values] of [
    [0, false, [1, 2, 3]], [0, true, [3, 4]], [1, false, [3, 4]], [1, true, [3, 4]],
  ]) {
    for (const exact of values) rows.push({
      readings: { route, fast, exact }, outcome: { ok: (exact === 4) !== (route === 1 && fast) },
    })
  }
  const candidates = [{ key: 'route', required: true }, { key: 'fast' }, { key: 'exact', cost: 3 }]
  const local = planReadings(rows, { observed: { route: 0 }, candidates: candidates.slice(1) })
  assert.equal(local.root.key, 'exact')
  assert.equal(local.worstCost, 3)
  assert.equal(local.totalCost, 15)
  const plan = planReadings(rows, { candidates })
  assert.equal(plan.worstCost, 5)
  assert.equal(plan.totalCost, 9 + 11 + 16)
  const run = followPlan(plan, key => verified(rows[0].readings[key]))
  assert.deepEqual(run.trace, ['route', 'fast'])
  assert.equal(run.spent, 2)
  assert.deepEqual(run.outcomes, [rows[0].outcome])
})

test('mandatory sources are still read, including constant values, without guessing on failure', () => {
  const rows = [0, 1].map(n => ({ readings: { n, s: false }, outcome: { decided: true } }))
  const candidates = [{ key: 's', required: true, cost: 3 }, { key: 'n', required: true }]
  const plan = planReadings(rows, { candidates })
  const done = followPlan(plan, k => verified(rows[0].readings[k]))
  assert.deepEqual(done.trace, ['s', 'n'])
  assert.equal(done.spent, 4)
  for (const response of [undefined, verified(null), { verified: false, value: false }, verified('')]) {
    assert.deepEqual(followPlan(plan, () => response), { status: 'unverified', trace: ['s'], spent: 3 })
  }
  assert.deepEqual(followPlan(plan, () => verified(true)), { status: 'incompatible', trace: ['s'], spent: 3 })
  for (const [options, status] of [
    [{ candidates, budget: 3 }, 'insufficient_budget'],
    [{ candidates, maxStates: 1 }, 'limit'],
    [{ candidates, maxStates: 4 }, 'limit'],
    [{ observed: { s: true } }, 'incompatible'],
  ]) {
    const failed = planReadings(rows, options)
    assert.equal(failed.status, status)
    assert.equal(failed.root, undefined)
    assert.deepEqual(followPlan(failed, () => assert.fail()), { status, spent: 0, trace: [] })
  }
  for (const options of [{ budget: -1 }, { candidates: [{ key: 's', required: 1 }] },
    { candidates: [{ key: 's', cost: 0 }] }, { maxStates: 0 },
    { candidates: [{ key: 's', required: true, cost: Number.MAX_SAFE_INTEGER }, { key: 'n' }] }]) {
    assert.throws(() => planReadings(rows, options))
  }
})

test('originals, independent checks and both preserve all available joint distinctions', () => {
  const rows = scenarios()
  const originals = ['original9', 'original11']
  const checks = ['resetLog', 'offset9']
  for (const [id, keys, expected] of [
    ['summary', originals, [2, 5, 2, 8, 4]],
    ['mismatch', checks, [2, 3, 2, 5, 0]],
    ['summary', [...originals, ...checks], [4, 12, 4, 29, 0]],
  ]) {
    const { observed } = trials[id]
    const candidates = axes(keys)
    const plan = planReadings(rows, { observed, candidates })
    const fixed = assessSupport(rows, { observed, candidates }).minimumToPreserve.cost
    assert.deepEqual([fixed, plan.groups, plan.worstReads, plan.totalReads, plan.unresolved], expected)
    const compatible = rows.filter(r => Object.entries(observed).every(([k, v]) => r.readings[k] === v))
    for (const { readings } of compatible) {
      const result = followPlan(plan, k => verified(readings[k]))
      const full = compatible.filter(r => keys.every(k => r.readings[k] === readings[k]))
      const labels = outcomes => new Set(outcomes.map(o => JSON.stringify(o)))
      assert.deepEqual(labels(result.outcomes), labels(full.map(r => r.outcome)))
    }
  }
})

test('review keeps simultaneous goals distinct from sequential calls and never credits missing evidence', () => {
  for (const [id, trace, publish] of [
    ['paused', ['edition'], false], ['paper', ['edition', 'paper'], true],
    ['digital', ['edition', 'digital'], false], ['missing', ['edition'], undefined],
    ['required', ['paper', 'edition'], false],
  ]) {
    const trial = releases[id]
    assert.doesNotMatch(trial.task.join(''), /lantern|edition|trace|publish|planReadings/i)
    const run = reference(trial)
    assert.deepEqual(run.trace, trace)
    assert.equal(run.status, publish === undefined ? 'unverified' : 'settled')
    assert.equal(run.outcomes?.[0].publish, publish)
  }
  const a = { key: 'a', status: 'known', origins: ['排期单'], quote: '本期安排为纸版。', value: '纸版' }
  const b = { key: 'b', status: 'known', origins: ['纸样单'], quote: '纸样复核为通过。', value: '通过' }
  const project = (...readings) => ({ goals: readings.map(r => r.key), readings, factKeys: [] })
  const audit = (...projects) => review({ status: 'review', id: 'paper', projects })
  assert.equal(audit().status, 'no_project')
  assert.equal(review({ status: 'incomplete' }).status, 'incomplete')
  assert.equal(audit(project(a, b)).calls.length, 1)
  assert.deepEqual(audit(project(a), project(b)).calls.map(c => c[0].observed), ['edition', 'paper'])
  assert.equal(audit({ ...project(a), factKeys: ['a'] }).calls[0][0].reason, 'prefilled')
  assert.equal(audit(project({ ...a, origins: ['纸样单'] })).calls[0][0].observed, undefined)
})
