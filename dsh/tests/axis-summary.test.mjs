import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { assessExtension } from '../studies/coverage.mjs'

// All maps from four states into a small alphabet, including constants.
function tables(size) {
  return Array.from({ length: size ** 4 }, (_, n) =>
    Array.from({ length: 4 }, (_, i) => Math.floor(n / size ** i) % size))
}

test('the largest split of an old summary is the exact extra alphabet size', () => {
  const alphabets = [1, 2, 3].map(tables)
  const counts = [0, 0, 0]
  for (const summary of alphabets[2]) {
    for (const answer of alphabets[2]) {
      // Construct the within-group code from the proof.
      const groups = new Map()
      const code = summary.map((value, i) => {
        if (!groups.has(value)) groups.set(value, new Map())
        const group = groups.get(value)
        if (!group.has(answer[i])) group.set(answer[i], group.size)
        return group.get(answer[i])
      })
      const bound = Math.max(...[...groups.values()].map(g => g.size))
      // Independently try every smaller alphabet and all possible encodings.
      const sufficient = extra => answer.every((a, i) => answer.every((b, j) =>
        a === b || summary[i] !== summary[j] || extra[i] !== extra[j]))
      const smallest = alphabets.findIndex(options => options.some(sufficient)) + 1
      assert.equal(smallest, bound)
      assert.ok(sufficient(code))
      assert.equal(Math.max(...code) + 1, bound)
      counts[bound - 1]++
    }
  }
  assert.deepEqual(counts, [1359, 4662, 540])
})

test('one bit of missing information can require two readings or an unavailable source', () => {
  const records = [0, 1].flatMap(log => [0, 1].map(receipt => ({
    outcome: log === receipt, readings: { log, receipt, agree: log === receipt },
  })))
  const original = [{ key: 'log' }, { key: 'receipt' }]
  const initial = assessExtension(records, { candidates: original })
  assert.deepEqual(initial.minimum.keys, ['log', 'receipt'])
  const dates = records.map(({ readings }) => ({
    outcome: String(readings.log) + '/' + readings.receipt, readings,
  }))
  const restricted = { observed: { agree: false }, candidates: [{ key: 'log' }] }
  assert.deepEqual(assessExtension(dates, restricted).minimum.keys, ['log'])
  const wider = dates.concat({ outcome: '0/2', readings: { log: 0, receipt: 2, agree: false } })
  const open = assessExtension(wider, restricted)
  assert.equal(open.status, 'ambiguous')
  assert.deepEqual(open.witness, [1, 4])
  assert.deepEqual(assessExtension(wider, {
    ...restricted, candidates: original,
  }).minimum.keys, ['receipt'])
})
