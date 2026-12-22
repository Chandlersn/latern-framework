import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { reference, review, scenarios, trials } from '../studies/coexistence.mjs'
import { reference as before, trials as previous } from '../studies/premises.mjs'

test('a confirmed transcription error can coexist with a changed offset', () => {
  assert.deepEqual(before(previous.mismatch).followUp.outcomes, ['copy_error'])
  const { originalsOnly: now, withIndependentChecks: plan } = reference(trials.mismatch)
  assert.equal(scenarios().length, 120)
  assert.equal(now.status, 'indistinguishable')
  assert.deepEqual(now.fixed, { copied: true })
  assert.deepEqual(now.outcomes, [
    { copied: true, reset: false, changed: false },
    { copied: true, reset: true, changed: false },
    { copied: true, reset: true, changed: true },
  ])
  assert.equal(plan.status, 'separable')
  assert.deepEqual(plan.fixed, now.fixed)
  assert.deepEqual(plan.minimumToPreserve.keys, ['resetLog', 'offset9'])
  assert.equal(Object.keys(trials).length, 10)
  for (const item of Object.values(trials)) {
    assert.doesNotMatch(item.task.join(''), /lantern|resetLog|offset9|original11|minimumToPreserve/)
  }
})

test('calibration consequences and calibration events need different evidence', () => {
  const check = id => reference(trials[id]).withIndependentChecks
  assert.deepEqual(check('logged').fixed, { copied: true, reset: true })
  assert.deepEqual(check('logged').minimumToPreserve.keys, ['offset9'])
  assert.deepEqual(check('stable').fixed, { copied: true, changed: false })
  assert.deepEqual(check('stable').minimumToPreserve.keys, ['resetLog'])
  assert.deepEqual(check('unchanged').fixed, { copied: true, reset: false, changed: false })
  assert.deepEqual(check('shifted').fixed, { copied: true, reset: true, changed: true })
  assert.deepEqual(check('combined').fixed, { copied: true, reset: true, changed: false })
  assert.deepEqual(check('agreement').fixed, { copied: false, reset: true, changed: true })
  assert.equal(check('agreement').compatible, 2)
  assert.equal(check('agreement').status, 'settled')
  assert.equal(check('conflict').status, 'incompatible')
  assert.equal(check('conflict').fixed, undefined)
})

test('available originals can rule out possibilities without settling every claim', () => {
  const initial = reference(trials.summary).originalsOnly
  assert.equal(initial.status, 'partial')
  assert.equal(initial.compatible, 12)
  assert.deepEqual(initial.fixed, {})
  assert.deepEqual(initial.guaranteed, ['copied'])
  assert.deepEqual(initial.minimumToPreserve.keys, ['original9', 'original11'])
  assert.deepEqual(reference(trials.partial).originalsOnly.minimumToPreserve.keys, ['original11'])
})

test('the answer key and future evidence never replace missing initial quotations', () => {
  const first = {
    goals: ['a', 'b'], factKeys: ['b'],
    readings: [
      { key: 'a', status: 'known', value: '54', origins: ['汇总'], quote: '11件抄为54秒。' },
      { key: 'b', status: 'known', value: '55', origins: ['11件原件'], quote: '11件设备显示55秒。' },
    ],
  }
  const run = { id: 'mismatch', status: 'review', projects: [first, first] }
  const audit = review(run)
  assert.equal(audit.laterProjects, 1)
  assert.equal(audit.readings[1].reason, 'prefilled')
  assert.deepEqual(audit.unconfirmed, ['n9', 'original9', 'original11'])
  assert.deepEqual(audit.fromExcerpts.fixed, {})
  assert.deepEqual(audit.afterAllDocuments.originalsOnly.fixed, { copied: true })
  first.readings[0].origins = ['11件原件']
  assert.equal(review(run).unconfirmed.length, 4)
  assert.deepEqual(review({ ...run, status: 'questions_only' }), { status: 'questions_only' })
})

test('an unverified first pass is reviewable even with all six fields missing', () => {
  for (const [id, item] of Object.entries(trials)) {
    const first = { goals: ['unread'], factKeys: [], readings: [] }
    const audit = review({ id, status: 'review', projects: [first] })
    assert.deepEqual(audit.unconfirmed, Object.keys(item.observed))
    assert.equal(audit.fromExcerpts.compatible, 120)
    assert.deepEqual(audit.fromExcerpts.fixed, {})
    assert.ok(audit.fromExcerpts.minimumToPreserve)
  }
})
