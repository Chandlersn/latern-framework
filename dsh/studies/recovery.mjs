// Offline only. The caller verifies excerpts and authorizes any revision.
// A reader sees one request, never the predicted branches or unused records.
import { advance, leafStatus, planReadings } from './adaptive.mjs'
import { supportGroups } from './coverage.mjs'

export function recoverySession(worlds, {
  observed = {}, candidates = [], budget = Number.MAX_SAFE_INTEGER, maxStates = 4096,
} = {}) {
  const axes = structuredClone(candidates)
  const initial = Object.entries(observed)
  const keys = new Set([...Object.keys(observed), ...axes.map(a => a.key)])
  const attempts = []
  const withdrawn = new Set()
  const missing = new Set()
  let table = structuredClone(worlds)
  let spent = 0
  let sequence = 0
  let node
  let status
  let neededCost

  function evidence() {
    const readings = new Map(initial)
    for (const item of attempts) {
      if (item.status === 'verified') readings.set(item.key, item.value)
    }
    for (const key of withdrawn) readings.delete(key)
    return Object.fromEntries(readings)
  }

  function replan() {
    // Invalidate the old decision before compiling. A rejected cost or other
    // planning error must not leave a stale request or settled status usable.
    sequence++
    node = undefined
    neededCost = undefined
    status = 'planning_failed'
    const known = evidence()
    const available = axes.filter(({ key }) =>
      !Object.hasOwn(known, key) && !withdrawn.has(key) && !missing.has(key))
    const plan = planReadings(table, {
      observed: known, candidates: available, budget: budget - spent, allowPartial: true, maxStates,
    })
    node = plan.root
    status = plan.status
    neededCost = plan.neededCost
  }

  function next() {
    if (node && !node.outcomes) {
      return { status: 'read', id: sequence, key: node.key, cost: node.cost, remaining: budget - spent }
    }
    const known = evidence()
    const pendingRequired = axes.filter(a => a.required && !Object.hasOwn(known, a.key)).map(a => a.key)
    // Compare the original scope under the current model. A withdrawn field
    // participates only in this counterfactual, never with its former value.
    const reference = [...keys].filter(key => !Object.hasOwn(known, key)).map(key => ({ key }))
    const { branches, outcomes, fields } = supportGroups(table, { observed: known, candidates: reference })
    const fixed = Object.fromEntries(fields.filter(k => outcomes.length &&
      outcomes.every(o => o[k] === outcomes[0][k])).map(k => [k, outcomes[0][k]]))
    return structuredClone({
      status: node ? leafStatus(node) : status,
      spent, remaining: budget - spent, attempts, observed: known, outcomes, fixed,
      missing: [...missing], withdrawn: [...withdrawn], pendingRequired,
      preservesFull: !!branches.length && branches.every(g => g.label === branches[0].label),
      ...(neededCost === undefined ? {} : { neededCost }),
    })
  }

  function record(request, result) {
    if (!node || node.outcomes || request?.id !== sequence || request.key !== node.key) {
      throw new Error('Stale or unexpected reading')
    }
    const { key, cost } = node
    spent += cost
    // Only explicit absence triggers a new plan. A bad quotation, transport
    // failure, or contradictory verified value must not silently skip a check.
    if (result?.missing === true && result.verified !== true && result.value == null) {
      attempts.push({ key, cost, status: 'missing' })
      missing.add(key)
      replan()
    } else {
      const step = advance(node, result?.missing ? undefined : result)
      if (step.status === 'unverified') attempts.push({ key, cost, status: 'unverified' })
      else attempts.push({ key, cost, status: 'verified', value: result.value })
      node = step.next
      status = step.status
      sequence++
    }
    return next()
  }

  // A reviewed replacement table may restore worlds previously excluded by
  // an assumption. The same catalog, paid attempts and budget remain in force.
  function revise({ worlds: replacement = table, withdraw = [] } = {}) {
    if (!Array.isArray(withdraw) || withdraw.some(k => !keys.has(k))) throw new Error('Unknown withdrawal')
    const updated = structuredClone(replacement)
    const { fields } = supportGroups(updated, { candidates: [...keys].map(key => ({ key })) })
    if (JSON.stringify(fields) !== JSON.stringify(Object.keys(table[0].outcome).sort())) {
      throw new Error('A revision must retain the target fields')
    }
    table = updated
    for (const key of withdraw) withdrawn.add(key)
    replan()
    return next()
  }

  // Also validate the original disjoint scope before any filtering.
  supportGroups(table, { observed, candidates: axes, maxStates })
  replan()
  return { next, record, revise }
}
