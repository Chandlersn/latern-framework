// Offline only. Distinctions and their interpretation come from the reviewer.
// A question can separate many pairs, even if it cannot decide the task alone.
function unique(labels) {
  if (!Array.isArray(labels) || labels.some(key => typeof key !== 'string' || !key.trim()) ||
      new Set(labels).size !== labels.length) throw new Error('Expected unique, nonempty labels')
}

function minimumCover(axes, masks, target, limit) {
  let best = new Map([[0n, { keys: [], cost: 0 }]])
  for (const [i, { key, cost = 1 }] of axes.entries()) {
    const next = new Map(best)
    for (const [seen, prior] of best) {
      const mask = seen | masks[i]
      if (mask === seen) continue
      const old = next.get(mask)
      const total = prior.cost + cost
      if (!Number.isSafeInteger(total)) throw new Error('Cost exceeds safe integer range')
      if (old && (old.keys.length < prior.keys.length + 1 ||
          (old.keys.length === prior.keys.length + 1 && old.cost <= total))) continue
      next.set(mask, { keys: [...prior.keys, key], cost: total })
      if (next.size > limit) return null
    }
    best = next
  }
  return best.get(target)
}

export function assessCoverage(required, axes, { counter = [], maxStates = 4096 } = {}) {
  unique(required)
  unique(counter)
  unique(axes.map(a => a.key))
  if (!Number.isSafeInteger(maxStates) || maxStates < 1) throw new Error('Invalid state limit')
  const bits = new Map(required.map((id, i) => [id, 1n << BigInt(i)]))
  const counts = new Map(required.map(id => [id, 0]))
  if (counter.some(id => !bits.has(id))) throw new Error('Unknown counterexample')
  const masks = axes.map(({ covers, cost = 1 }) => {
    unique(covers)
    if (!Number.isSafeInteger(cost) || cost < 1) throw new Error('Expected a positive cost')
    let mask = 0n
    for (const id of covers) {
      if (!bits.has(id)) throw new Error('Unknown distinction: ' + id)
      counts.set(id, counts.get(id) + 1)
      mask |= bits.get(id)
    }
    return mask
  })
  const target = masks.reduce((a, b) => a | b, 0n)
  const missing = required.filter(id => !counts.get(id))
  return {
    covered: required.filter(id => counts.get(id)),
    missing,
    missingCounter: counter.filter(id => !counts.get(id)),
    // These are single deletions. Only minimum.keys is a jointly sufficient
    // subset for what was actually covered, which may be less than required.
    removable: axes.filter(a => a.covers.every(id => counts.get(id) > 1)).map(a => a.key),
    minimum: minimumCover(axes, masks, target, maxStates),
  }
}

export function scalar(value) {
  return typeof value === 'boolean' || Number.isFinite(value) ||
    (typeof value === 'string' && !!value.trim())
}

// Each row is one possible joint state, including shared sources of error.
// Only explicitly available measurements enter the search. Keep the target
// separate from the readings and never count an absent value as a distinction.
function matchingIndices(worlds, observed, candidates) {
  if (!Array.isArray(worlds) || !worlds.length) throw new Error('Expected possible states')
  const evidence = Object.entries(observed)
  const keys = [...Object.keys(observed), ...candidates.map(c => c.key)]
  unique(keys)
  if (!evidence.every(([, value]) => scalar(value))) throw new Error('Invalid observation')
  const remaining = []
  for (const [index, state] of worlds.entries()) {
    const { outcome, readings } = state
    if (!scalar(outcome) || !readings ||
        keys.some(k => !Object.hasOwn(readings, k) || !scalar(readings[k]))) {
      throw new Error('Incomplete joint state')
    }
    if (evidence.every(([k, value]) => readings[k] === value)) remaining.push(index)
  }
  return remaining
}

export function assessExtension(worlds, { observed = {}, candidates = [], maxStates } = {}) {
  const remaining = matchingIndices(worlds, observed, candidates)
  const outcomes = [...new Set(remaining.map(i => worlds[i].outcome))]
  const summary = { compatible: remaining.length, outcomes }
  if (!remaining.length) return { ...summary, status: 'incompatible' }
  if (outcomes.length === 1) return { ...summary, status: 'settled' }

  const pairs = []
  for (const [pos, i] of remaining.entries()) {
    for (let p = pos + 1; p < remaining.length; p++) {
      const j = remaining[p]
      if (worlds[i].outcome === worlds[j].outcome) continue
      if (pairs.length >= 4096) throw new Error('Too many pairs for this small offline comparison')
      pairs.push({ id: i + '/' + j, i, j })
    }
  }
  const axes = candidates.map(({ key, cost }) => ({
    key, cost, covers: pairs.filter(({ i, j }) =>
      worlds[i].readings[key] !== worlds[j].readings[key]).map(p => p.id),
  }))
  const { missing, minimum } = assessCoverage(pairs.map(p => p.id), axes, { maxStates })
  const witness = pairs.find(p => p.id === missing[0])
  return {
    ...summary, status: witness ? 'ambiguous' : 'separable',
    pairs: pairs.length, unresolved: missing.length,
    separated: Object.fromEntries(axes.map(a => [a.key, a.covers.length])),
    // A cover of what is attainable cannot certify complete separation.
    minimum: witness ? null : minimum,
    witness: witness ? [witness.i, witness.j] : null,
  }
}

// Two pairs separated by precisely the same axes impose the same constraint
// on every proposed subset. Keep one clause per distinct set of indices.
function preservePlan(groups, candidates, maxStates) {
  const clauses = new Set()
  const axes = candidates.map(({ key, cost }) => ({ key, cost, covers: [] }))
  if (groups.length * (groups.length - 1) / 2 > 65536) return null
  for (const [i, a] of groups.entries()) {
    for (let j = i + 1; j < groups.length; j++) {
      const b = groups[j]
      if (a.label === b.label) continue
      const changed = []
      for (let k = 0; k < axes.length; k++) {
        const key = axes[k].key
        if (a.readings[key] !== b.readings[key]) changed.push(k)
      }
      const id = changed.join(',')
      if (clauses.has(id)) continue
      if (clauses.size >= 4096) return null
      clauses.add(id)
      for (const k of changed) axes[k].covers.push(id)
    }
  }
  return assessCoverage([...clauses], axes, { maxStates }).minimum
}

// An outcome is a record of named scalar facts. Project a joint answer onto
// all available readings, then preserve the SET of answers in each group.
// The model predicts these groups. Only "observed" has actually been read.
export function supportGroups(worlds, { observed = {}, candidates = [], maxStates = 4096 } = {}) {
  if (!Array.isArray(worlds) || !worlds.length) throw new Error('Expected possible states')
  if (!Number.isSafeInteger(maxStates) || maxStates < 1) throw new Error('Invalid state limit')
  if (candidates.some(({ cost = 1 }) => !Number.isSafeInteger(cost) || cost < 1)) {
    throw new Error('Expected a positive cost')
  }
  const fields = Object.keys(worlds[0].outcome ?? {}).sort()
  unique(fields)
  const rows = worlds.map(({ readings, outcome }) => {
    if (!fields.length || !outcome || typeof outcome !== 'object' || Array.isArray(outcome) ||
        Object.keys(outcome).length !== fields.length ||
        fields.some(k => !Object.hasOwn(outcome, k) || !scalar(outcome[k]))) {
      throw new Error('Expected the same named facts in each outcome')
    }
    return { readings, outcome: JSON.stringify(fields.map(k => outcome[k])) }
  })
  const indices = matchingIndices(rows, observed, candidates)
  const groups = new Map()
  const answers = new Map()
  for (const i of indices) {
    const { outcome, readings } = rows[i]
    const values = candidates.map(c => readings[c.key])
    const key = JSON.stringify(values)
    if (!groups.has(key)) groups.set(key, {
      readings: Object.fromEntries(candidates.map((c, j) => [c.key, values[j]])),
      answers: new Set(),
    })
    groups.get(key).answers.add(outcome)
    answers.set(outcome, worlds[i].outcome)
  }
  const branches = [...groups.values()].map(g => ({
    readings: g.readings, outcomes: [...g.answers].map(id => answers.get(id)),
    label: JSON.stringify([...g.answers].sort()),
  }))
  return { compatible: indices.length, fields, branches, outcomes: [...answers.values()] }
}

export function assessSupport(worlds, { observed = {}, candidates = [], maxStates = 4096 } = {}) {
  const { compatible, fields, branches, outcomes } = supportGroups(worlds, { observed, candidates, maxStates })
  if (!compatible) return { status: 'incompatible', compatible, outcomes }
  const constant = (values, k) => values.every(v => v[k] === values[0][k])
  const fixed = Object.fromEntries(fields.filter(k => constant(outcomes, k)).map(k => [k, outcomes[0][k]]))
  const guaranteed = fields.filter(k => branches.every(b => constant(b.outcomes, k)))
  const same = branches.every(b => b.label === branches[0].label)
  const witness = branches.find(b => b.outcomes.length > 1)
  let status = 'separable'
  if (outcomes.length === 1) status = 'settled'
  else if (witness) status = same ? 'indistinguishable' : 'partial'
  return {
    status, compatible, outcomes, fixed, guaranteed,
    minimumToPreserve: same ? { keys: [], cost: 0 } : preservePlan(branches, candidates, maxStates),
    // A witness is a hypothetical indistinguishable pair, not an observation.
    witness: witness ? { readings: witness.readings, outcomes: witness.outcomes.slice(0, 2) } : null,
  }
}
