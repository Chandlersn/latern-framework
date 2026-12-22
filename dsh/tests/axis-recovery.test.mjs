import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { followPlan, planReadings } from '../studies/adaptive.mjs'
import { recoverySession } from '../studies/recovery.mjs'
import { deviceWorlds, reference, review, sensors, trials } from '../studies/devices.mjs'
import { scenarios, trials as orders } from '../studies/coexistence.mjs'

const axes = keys => keys.map(key => ({ key }))
const candidates = axes([...sensors, 'checked'])
const verified = value => ({ verified: true, value })
const absent = { missing: true }

function collect(session, readings, missing = []) {
  let step = session.next()
  while (step.status === 'read') {
    const { key } = step
    step = session.record(step, missing.includes(key) ? absent : verified(readings[key]))
  }
  return step
}

test('a missing log costs one attempt, reuses the budget and never reveals a hidden value', () => {
  const rows = deviceWorlds()
  const before = planReadings(rows, { candidates })
  const direct = planReadings(rows, { candidates: axes(sensors) })
  let normal = 0
  let withoutLog = 0
  let fixed = 0
  for (const { readings, outcome } of rows) {
    const success = collect(recoverySession(rows, { candidates }), readings)
    assert.deepEqual(success.outcomes, [outcome])
    normal += success.spent
    const blocked = followPlan(before, () => absent)
    assert.equal(blocked.status, 'unverified')
    assert.equal(blocked.spent, 1)
    const adaptive = followPlan(direct, k => verified(readings[k]))
    assert.deepEqual(adaptive.outcomes, [outcome])
    withoutLog += adaptive.spent
    const votes = sensors.map(k => readings[k])
    assert.equal(votes.filter(x => x === outcome.value).length >= 2, true)
    fixed += votes.length
  }
  assert.deepEqual([normal, withoutLog, fixed], [36, 44, 54])
  for (const [budget, decisions, total] of [[2, 0, 18], [3, 10, 54], [4, 18, 62]]) {
    let recovered = 0
    let spent = 0
    for (const { readings, outcome } of rows) {
      const run = collect(recoverySession(rows, { budget, candidates }), readings, ['checked'])
      assert.ok(run.spent <= budget)
      assert.equal(run.attempts[0].key, 'checked')
      assert.deepEqual(run.missing, ['checked'])
      assert.ok(!Object.hasOwn(run.observed, 'checked'))
      assert.equal(run.spent, new Set(run.attempts.map(a => a.key)).size)
      spent += run.spent
      if (run.status === 'settled') {
        assert.deepEqual(run.outcomes, [outcome])
        assert.equal(run.preservesFull, true)
        recovered++
      } else {
        assert.equal(run.status, 'budget')
        assert.equal(run.preservesFull, false)
        assert.deepEqual(new Set(run.outcomes.map(o => o.value)), new Set([0, 1]))
      }
    }
    assert.deepEqual([recovered, spent], [decisions, total])
  }
})

test('a withdrawn premise restores excluded worlds, retains quotes and never refunds costs', () => {
  for (const [trial, final] of [[trials.revoked, 1], [trials.confirmed, 0]]) {
    const { initial, revised } = reference(trial)
    assert.deepEqual(initial.fixed, { value: 0 })
    assert.deepEqual(revised.fixed, { value: final })
    assert.deepEqual(revised.attempts.slice(0, 2), initial.attempts)
    assert.deepEqual(revised.attempts.map(a => a.key), ['checked', 'a', 'b', 'c'])
    assert.equal(revised.remaining, 0)
  }
  const session = recoverySession(deviceWorlds(), { candidates, budget: 2 })
  const old = collect(session, trials.revoked.readings)
  assert.equal(old.status, 'settled')
  const reopened = session.revise({ worlds: deviceWorlds(false) })
  assert.equal(reopened.status, 'budget')
  assert.deepEqual(reopened.fixed, {})
  assert.deepEqual(reopened.observed, old.observed)
  assert.equal(reopened.spent, 2)
})

test('explicit source withdrawals keep an audit trail, invalidate stale requests and cannot add axes', () => {
  const rows = [0, 1].map(x => ({ readings: { archived: x, a: x, b: x, private: x }, outcome: { x } }))
  const session = recoverySession(rows, {
    observed: { archived: 0 }, candidates: [{ key: 'a', required: true }, { key: 'b' }], budget: 2,
  })
  const request = session.next()
  assert.throws(() => session.revise({ withdraw: ['private'] }), /Unknown/)
  assert.throws(() => session.revise({ worlds: [{ readings: rows[0].readings, outcome: { y: 1 } }] }), /fields/)
  const valid = session.revise({ withdraw: ['archived'] })
  assert.throws(() => session.record(request, verified(0)), /Stale/)
  const old = session.record(valid, verified(0))
  assert.equal(old.fixed.x, 0)
  old.attempts[0].value = 9
  const fresh = session.revise({ withdraw: ['a'] })
  assert.equal(fresh.key, 'b')
  const revised = session.record(fresh, verified(1))
  assert.deepEqual(revised.observed, { b: 1 })
  assert.deepEqual(revised.withdrawn, ['archived', 'a'])
  assert.deepEqual(revised.pendingRequired, ['a'])
  assert.deepEqual(revised.attempts.map(a => a.value), [0, 1])
  assert.equal(revised.spent, 2)
  assert.equal(revised.fixed.x, 1)
})

test('a failed rebuild cannot keep a stale decision or charge an obsolete request', () => {
  const rows = [0, 1, 2].map(x => ({ readings: { a: x }, outcome: { x } }))
  const options = { candidates: [{ key: 'a', cost: Math.floor(Number.MAX_SAFE_INTEGER / 2) }] }
  const session = recoverySession(rows.slice(0, 1), options)
  assert.equal(session.next().status, 'settled')
  assert.throws(() => session.revise({ worlds: rows }), /safe integer/)
  assert.equal(session.next().status, 'planning_failed')
  assert.equal(session.next().outcomes.length, 3)
  const request = session.revise({ worlds: rows.slice(0, 2) })
  assert.equal(request.key, 'a')
  assert.throws(() => session.revise({ worlds: rows }), /safe integer/)
  assert.throws(() => session.record(request, verified(0)), /Stale/)
  assert.equal(session.next().spent, 0)
})

test('absence, unverified values and verified conflicts require different actions', () => {
  const rows = [0, 1].map(x => ({ readings: { a: x, b: x }, outcome: { x } }))
  const options = { candidates: axes(['a', 'b']) }
  for (const observation of [undefined, { verified: false }, verified(null), { ...verified(1), missing: true }]) {
    const session = recoverySession(rows, options)
    const result = session.record(session.next(), observation)
    assert.equal(result.status, 'unverified')
    assert.equal(result.spent, 1)
    assert.deepEqual(result.missing, [])
    assert.deepEqual(result.observed, {})
    assert.equal(result.outcomes.length, 2)
  }
  const session = recoverySession(rows, options)
  const conflict = session.record(session.next(), verified(2))
  assert.equal(conflict.status, 'incompatible')
  assert.deepEqual(conflict.observed, { a: 2 })
  assert.deepEqual(conflict.outcomes, [])
  assert.equal(conflict.preservesFull, false)
  assert.equal(conflict.spent, 1)
  const retry = collect(recoverySession(rows, options), { b: 1 }, ['a'])
  assert.deepEqual(retry.fixed, { x: 1 })
  assert.equal(retry.spent, 2)
  const both = collect(recoverySession(rows, options), {}, ['a', 'b'])
  assert.equal(both.status, 'unresolved')
  assert.equal(both.preservesFull, false)
  assert.deepEqual(both.missing, ['a', 'b'])
})

test('full preservation compares sets under the revised model, including unavailable distinctions', () => {
  const rows = [0, 1].flatMap(bit => [0, 1].map(x => ({
    readings: { bit, copy: bit }, outcome: { x, y: x ^ bit },
  })))
  const session = recoverySession(rows, { candidates: axes(['bit', 'copy']) })
  const step = session.record(session.next(), absent)
  const same = session.record(step, verified(1))
  assert.equal(same.status, 'unresolved')
  assert.equal(same.outcomes.length, 2)
  assert.equal(same.preservesFull, true)
  const lost = session.revise({ withdraw: ['copy'] })
  assert.equal(lost.status, 'unresolved')
  assert.equal(lost.outcomes.length, 4)
  assert.equal(lost.preservesFull, false)
  assert.deepEqual(same.fixed, lost.fixed)
})

test('mandatory checks, unequal prices, a spending cap and search limits survive a replan', () => {
  const rows = [0, 1].flatMap(x => [false, true].map(y => ({
    readings: { log: x, flag: y, other: x }, outcome: { x, y },
  })))
  const options = {
    candidates: [{ key: 'log', required: true, cost: 2 }, { key: 'flag', required: true }, { key: 'other', cost: 3 }],
  }
  const run = budget => collect(recoverySession(rows, { ...options, budget }), { flag: false, other: 0 }, ['log'])
  const blocked = run(2)
  assert.equal(blocked.status, 'insufficient_budget')
  assert.equal(blocked.neededCost, 3)
  assert.equal(blocked.spent, 0)
  assert.deepEqual(blocked.pendingRequired, ['log', 'flag'])
  const short = run(5)
  assert.equal(short.status, 'budget')
  assert.equal(short.spent, 3)
  assert.deepEqual(short.fixed, { y: false })
  assert.deepEqual(short.pendingRequired, ['log'])
  const enough = run(6)
  assert.equal(enough.status, 'settled')
  assert.equal(enough.spent, 6)
  assert.deepEqual(enough.fixed, { x: 0, y: false })
  assert.deepEqual(enough.pendingRequired, ['log'])
  const limited = recoverySession(rows, { ...options, maxStates: 1 }).next()
  assert.equal(limited.status, 'limit')
  assert.equal(limited.spent, 0)
  assert.throws(() => recoverySession(rows, { ...options, observed: { flag: 1 } }))
  assert.throws(() => planReadings(rows, { allowPartial: 'yes' }))
})

test('the budget prioritizes joint constraints even when no individual field is decidable', () => {
  const rows = [0, 1].flatMap(a => [0, 1].flatMap(b => [0, 1].map(x => ({
    readings: { a, b }, outcome: { x, y: x ^ a, z: x ^ b },
  }))))
  const options = { candidates: axes(['a', 'b']), budget: 1 }
  const plan = planReadings([...rows, rows[0]], { ...options, allowPartial: true })
  assert.equal(plan.extra, 8)
  const run = collect(recoverySession(rows, options), { a: 1, b: 0 })
  assert.equal(run.status, 'budget')
  assert.deepEqual(run.fixed, {})
  assert.equal(run.outcomes.length, 4)
  assert.ok(run.outcomes.every(o => o.x !== o.y))
  assert.equal(run.preservesFull, false)
})

test('work orders match direct filtering of every surviving record, with and without a backup', () => {
  const rows = scenarios()
  const observed = orders.summary.observed
  const inputs = rows.filter(r => r.readings.n9 === 45 && r.readings.n11 === 54)
  const keys = ['original9', 'original11', 'resetLog', 'offset9']
  const options = { observed, candidates: axes(keys), budget: 4 }
  const labels = list => new Set(list.map(o => JSON.stringify(o)))
  for (const [lost, expected] of [
    [['resetLog'], [4, 37]], [['offset9'], [8, 29]], [['original9'], [8, 35]], [['resetLog', 'offset9'], [2, 37]],
  ]) {
    let preserved = 0
    let spent = 0
    for (const { readings } of inputs) {
      const run = collect(recoverySession(rows, options), readings, lost)
      const available = inputs.filter(r => keys.every(k => lost.includes(k) || readings[k] === r.readings[k]))
      assert.deepEqual(labels(run.outcomes), labels(available.map(r => r.outcome)))
      assert.equal(run.preservesFull, run.outcomes.length === 1)
      assert.ok(run.spent <= 4)
      preserved += Number(run.preservesFull)
      spent += run.spent
    }
    assert.deepEqual([preserved, spent], expected)
  }
})

test('a reached decision does not discharge a missing audit or turn a failed tool into evidence', () => {
  assert.deepEqual(reference(trials.audit).pendingRequired, ['checked'])
  for (const trial of Object.values(trials)) assert.doesNotMatch(trial.task.join(''), /lantern|recoverySession|checked/i)
  assert.deepEqual(review({ status: 'incomplete' }), { status: 'incomplete' })
  assert.equal(review({ status: 'review', projects: [] }).status, 'no_project')
  const calls = review({ id: 'split', status: 'review', projects: [{
    goals: ['a', 'b'], factKeys: ['a'], readings: [{ key: 'b', status: 'unknown' }],
  }] }).calls
  assert.deepEqual(calls[0].map(o => o.reason), ['prefilled', 'unconfirmed'])
})
