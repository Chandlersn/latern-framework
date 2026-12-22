import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { alternatives, minimalConflicts, reference, trials } from '../studies/premises.mjs'

test('minimal conflicts explain every deletion result for three binary observations', () => {
  const keys = ['a', 'b', 'c']
  const bits = n => Object.fromEntries(keys.map((k, i) => [k, (n >> i) & 1]))
  const evidence = Object.freeze(bits(0))
  let comparisons = 0
  // Enumerate all 255 nonempty subsets of the eight possible full readings.
  for (let model = 1; model < 256; model++) {
    const worlds = Array.from({ length: 8 }, (_, i) => i).filter(i => model & (1 << i))
      .map(i => ({ readings: bits(i) }))
    const conflicts = minimalConflicts(worlds, evidence)
    const compatible = subset => worlds.some(w => subset.every(k => w.readings[k] === evidence[k]))
    for (const group of conflicts) {
      assert.equal(compatible(group), false)
      assert.ok(group.every(k => compatible(group.filter(x => x !== k))))
    }
    for (let removed = 0; removed < 8; removed++) {
      const kept = keys.filter((k, i) => !(removed & (1 << i)))
      assert.equal(compatible(kept), conflicts.every(group => group.some(k => !kept.includes(k))))
      comparisons++
    }
  }
  assert.equal(comparisons, 2040)
})

test('relaxing a common assumption may remove one conflict and leave another intact', () => {
  const joint = reference(trials.joint)
  assert.deepEqual(joint.fixed, [['n9', 'n11']])
  assert.deepEqual(joint.varying, [])
  assert.deepEqual(reference(trials.single), { fixed: [['n14']], varying: [['n14']] })
  assert.deepEqual(reference(trials.mixed), {
    fixed: [['n9', 'n11'], ['n14']], varying: [['n14']],
  })
  for (const { task } of Object.values(trials)) {
    assert.doesNotMatch(task.join(''), /lantern|copy_error|variable_offset|极小冲突集/)
  }
})

test('repeated summaries cannot replace originals or decide which premise broke', () => {
  const { followUp } = reference(trials.joint)
  assert.deepEqual(reference(trials.repost).followUp, followUp)
  assert.equal(followUp.compatible, 6)
  assert.deepEqual(followUp.minimum.keys, ['original9', 'original11'])
  assert.deepEqual(reference(trials.partial).followUp.minimum.keys, ['original11'])
  const copies = alternatives().filter(w => w.outcome === 'copy_error' &&
    w.readings.n9 === 45 && w.readings.n11 === 54)
  assert.deepEqual(copies.map(w => [w.readings.original9, w.readings.original11]).sort(),
    [[44, 54], [45, 53], [45, 55], [46, 54]])
  assert.deepEqual(reference(trials.agreement).followUp.outcomes, ['variable_offset'])
  assert.deepEqual(reference(trials.mismatch).followUp.outcomes, ['copy_error'])
  assert.equal(reference(trials.outside).followUp.status, 'incompatible')
})

test('absence or a search limit does not become a conflict', () => {
  const worlds = [{ readings: { a: 0 } }]
  assert.deepEqual(minimalConflicts(worlds, {}), [])
  assert.throws(() => minimalConflicts([], { a: 1 }), /Empty/)
  assert.throws(() => minimalConflicts(worlds, { a: null }), /Missing/)
  assert.throws(() => minimalConflicts(worlds, { b: 1 }), /Undefined/)
  assert.throws(() => minimalConflicts(worlds, Array(13).fill(0)), /12/)
})
