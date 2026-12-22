import { strict as assert } from 'node:assert'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { assessSupport } from '../studies/coverage.mjs'
import { followPlan, planReadings } from '../studies/adaptive.mjs'
import { recoverySession } from '../studies/recovery.mjs'

test('the smallest subset preserves every full possible answer set, even if not unique', () => {
  const inputs = Array.from({ length: 8 }, (_, x) => x)
  const axes = [1, 2, 4].map(cost => ({ key: String(cost), cost }))
  const counts = {}
  let shorterPartialPlans = 0
  for (let table = 0; table < 256; table++) {
    const rows = inputs.map(x => ({
      outcome: { value: (table >> x) & 1 },
      readings: Object.fromEntries(axes.map(a => [a.key, x & a.cost])),
    }))
    // Independent oracle. For each possible actual input, use a bit for
    // each answer appearing on a compatible row, without labeling groups.
    const sets = inputs.map(mask => inputs.map(x =>
      inputs.reduce((seen, y) => (x & mask) === (y & mask)
        ? seen | (1 << ((table >> y) & 1)) : seen, 0)))
    for (const available of inputs) {
      const candidates = axes.filter(a => a.cost & available)
      const report = assessSupport(rows, { candidates })
      const full = sets[available]
      let expected = 'partial'
      if (sets[0][0] !== 3) expected = 'settled'
      else if (full.every(s => s !== 3)) expected = 'separable'
      else if (full.every(s => s === 3)) expected = 'indistinguishable'
      assert.equal(report.status, expected)
      assert.equal(!!report.witness, full.includes(3))
      assert.equal(report.guaranteed.includes('value'), !full.includes(3))
      counts[expected] = (counts[expected] ?? 0) + 1
      const choices = inputs.filter(mask => (mask & available) === mask &&
        full.every((s, x) => s === sets[mask][x]))
      const size = mask => axes.filter(a => a.cost & mask).length
      choices.sort((a, b) => size(a) - size(b) || a - b)
      const best = choices[0]
      if (report.status === 'partial' && size(best) < size(available)) shorterPartialPlans++
      assert.deepEqual(report.minimumToPreserve, {
        keys: candidates.filter(c => c.cost & best).map(c => c.key), cost: best,
      })
    }
  }
  assert.deepEqual(counts, { settled: 16, separable: 302, partial: 840, indistinguishable: 890 })
  assert.equal(shorterPartialPlans, 96)
})

test('two axes can differ only in the correlation between unresolved facts', () => {
  const rows = [0, 1].flatMap(a => [false, true].map(x => ({
    outcome: { x, y: a ? !x : x }, readings: { a, duplicate: a },
  })))
  const candidates = [{ key: 'duplicate', cost: 5 }, { key: 'a' }]
  const result = assessSupport(rows, { candidates })
  assert.equal(result.status, 'partial')
  assert.deepEqual(result.fixed, {})
  assert.deepEqual(result.guaranteed, [])
  assert.deepEqual(result.minimumToPreserve, { keys: ['a'], cost: 1 })
  const after = assessSupport(rows, { observed: { a: 0 }, candidates: candidates.slice(0, 1) })
  assert.equal(after.status, 'indistinguishable')
  assert.deepEqual(after.outcomes, [{ x: false, y: false }, { x: true, y: true }])
  assert.deepEqual(after.minimumToPreserve.keys, [])
})

test('equal supports ignore row order, record key order and multiplicity', () => {
  const row = (a, outcome) => ({ readings: { a }, outcome })
  const rows = [row(0, { x: 1, y: 'p' }), row(0, { y: 'q', x: 1 }),
    row(1, { y: 'q', x: 1 }), row(1, { y: 'p', x: 1 }), row(1, { y: 'q', x: 1 })]
  const report = assessSupport(rows, { candidates: [{ key: 'a' }] })
  assert.equal(report.status, 'indistinguishable')
  assert.equal(report.compatible, 5)
  assert.equal(report.outcomes.length, 2)
  assert.deepEqual(report.fixed, { x: 1 })
  assert.deepEqual(report.guaranteed, ['x'])
  assert.deepEqual(report.minimumToPreserve.keys, [])
})

test('search limits, missing fields and empty intersections never invent a decision', () => {
  const rows = [0, 1].map(a => ({ outcome: { a }, readings: { a } }))
  const candidates = [{ key: 'a' }]
  const limited = assessSupport(rows, { candidates, maxStates: 1 })
  assert.equal(limited.status, 'separable')
  assert.equal(limited.minimumToPreserve, null)
  const large = Array.from({ length: 400 }, (_, a) => ({ readings: { a }, outcome: { odd: a % 2 } }))
  const bounded = assessSupport(large, { candidates })
  assert.equal(bounded.status, 'separable')
  assert.equal(bounded.minimumToPreserve, null)
  assert.deepEqual(assessSupport(rows, { observed: { a: 9 } }),
    { status: 'incompatible', compatible: 0, outcomes: [] })
  assert.throws(() => assessSupport([], {}))
  assert.throws(() => assessSupport(rows, { candidates, observed: { a: 0 } }))
  assert.throws(() => assessSupport(rows, { candidates: [{ key: 'a', cost: -1 }] }))
  assert.throws(() => assessSupport(rows, { observed: { a: null } }))
  assert.throws(() => assessSupport(rows, { candidates: [{ key: 'b' }] }))
  for (const outcome of [{}, { b: 0 }, { a: null }, { a: [] }]) {
    assert.throws(() => assessSupport([...rows, { readings: { a: 1 }, outcome }]))
  }
})

test('Palmer records retain all observed species sets with one of three fields', () => {
  const file = new URL('../../lantern/data/penguins.csv', import.meta.url)
  const [header, ...lines] = readFileSync(file, 'utf8').trim().split(/\r?\n/)
  assert.equal(header, 'species,island,bill_length_mm,bill_depth_mm,flipper_length_mm,body_mass_g,sex,year')
  const rows = lines.map(line => line.split(','))
    .filter(r => [0, 1, 6, 7].every(i => r[i] && r[i] !== 'NA'))
    .map(([species, island, , , , , sex, year]) => ({ readings: { island, sex, year }, outcome: { species } }))
  const candidates = ['island', 'sex', 'year'].map(key => ({ key }))
  const report = assessSupport(rows, { candidates })
  assert.equal(lines.length, 344)
  assert.equal(report.compatible, 333)
  assert.equal(report.status, 'partial')
  assert.deepEqual(report.minimumToPreserve.keys, ['island'])
  const plan = planReadings(rows, { candidates })
  assert.equal(plan.worstReads, 1)
  assert.equal(plan.groups, 18)
  assert.equal(plan.unresolved, 12)
  const session = recoverySession(rows, { candidates })
  const first = session.next()
  assert.equal(first.key, 'island')
  const lost = session.record(first, { missing: true })
  assert.equal(lost.status, 'unresolved')
  assert.equal(lost.spent, 1)
  assert.equal(lost.preservesFull, false)
  // Verify against the raw records, independently of the planner.
  const species = group => new Set(group.map(row => row.outcome.species))
  for (const { readings } of rows) {
    const sameIsland = rows.filter(row => row.readings.island === readings.island)
    const all = sameIsland.filter(row => row.readings.sex === readings.sex && row.readings.year === readings.year)
    assert.deepEqual(species(sameIsland), species(all))
    const noIsland = rows.filter(row => row.readings.sex === readings.sex && row.readings.year === readings.year)
    assert.deepEqual(new Set(lost.outcomes.map(o => o.species)), species(noIsland))
    const run = followPlan(plan, k => ({ verified: true, value: readings[k] }))
    assert.deepEqual(run.trace, ['island'])
    assert.deepEqual(new Set(run.outcomes.map(o => o.species)), species(all))
  }
})
