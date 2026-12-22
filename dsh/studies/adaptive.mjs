// Offline decision trees for finite, possibly correlated readings. An axis
// that does not split the remaining groups cannot split any later subset.
import { scalar, supportGroups } from './coverage.mjs'

function checked(value) {
  if (!Number.isSafeInteger(value)) throw new Error('Cost exceeds safe integer range')
  return value
}

export function planReadings(worlds, {
  observed = {}, candidates = [], maxStates = 4096, budget = Number.MAX_SAFE_INTEGER,
  allowPartial = false,
} = {}) {
  if (!Number.isSafeInteger(budget) || budget < 0) throw new Error('Invalid budget')
  if (typeof allowPartial !== 'boolean') throw new Error('Expected boolean allowPartial flag')
  if (candidates.some(({ required = false }) => typeof required !== 'boolean')) {
    throw new Error('Expected boolean required flag')
  }
  const { branches } = supportGroups(worlds, { observed, candidates, maxStates })
  if (!branches.length) return { status: 'incompatible' }
  const required = candidates.filter(a => a.required)
  const optional = candidates.filter(a => !a.required)
  const cache = new Map()
  const limit = Symbol('search limit')
  let states = 0
  function reserve() {
    if (++states > maxStates) throw limit
  }

  // First pass: minimize worst path cost. Every required source is read
  // even when its value is constant or the answer is already unique.
  function solve(ids, nextRequired) {
    const id = nextRequired + ':' + ids.join(',')
    if (cache.has(id)) return cache.get(id)
    reserve()
    const first = branches[ids[0]]
    const must = required[nextRequired]
    if (!must && ids.every(i => branches[i].label === first.label)) {
      const leaf = { worst: 0, size: ids.length, outcomes: first.outcomes }
      cache.set(id, leaf)
      return leaf
    }
    const choices = []
    let worst = Infinity
    for (const { key, cost = 1 } of must ? [must] : optional) {
      const split = new Map()
      for (const i of ids) {
        const v = branches[i].readings[key]
        if (!split.has(v)) split.set(v, [])
        split.get(v).push(i)
      }
      if (!must && split.size === 1) continue
      const children = []
      let bound = 0
      for (const [value, subset] of split) {
        const child = solve(subset, must ? nextRequired + 1 : nextRequired)
        children.push({ value, child })
        bound = Math.max(bound, checked(cost + child.worst))
      }
      choices.push({ key, cost, children, bound })
      worst = Math.min(worst, bound)
    }
    const state = { worst, ids, mandatory: !!must, choices, plans: new Map() }
    cache.set(id, state)
    return state
  }

  // supportGroups interns equal joint outcomes, including reordered fields.
  // A short-budget leaf must retain their union, never a guessed single value.
  function stopEarly(ids) {
    const sets = ids.map(i => branches[i].outcomes)
    const outcomes = [...new Set(sets.flat())]
    const extra = sets.reduce((n, group) => checked(n + outcomes.length - group.length), 0)
    return {
      root: { outcomes, partial: true }, extra, unresolved: ids.length,
      totalCost: 0, worstCost: 0, totalReads: 0, worstReads: 0,
    }
  }

  // Second pass: minimize total cost over distinct full reading tuples.
  // Keep the parent's slack. A locally minimax subtree may waste it.
  function select(state, remaining) {
    if (state.outcomes) return {
      root: { outcomes: state.outcomes }, extra: 0, unresolved: state.outcomes.length > 1 ? state.size : 0,
      totalCost: 0, worstCost: 0, totalReads: 0, worstReads: 0,
    }
    if (state.plans.has(remaining)) return state.plans.get(remaining)
    reserve()
    const partial = state.worst > remaining
    let best = partial && !state.mandatory ? stopEarly(state.ids) : null
    for (const { key, cost, children, bound } of state.choices) {
      if (cost > remaining || (!partial && bound > remaining)) continue
      const cases = []
      let extra = 0
      let unresolved = 0
      let worstCost = 0
      let totalCost = checked(cost * state.ids.length)
      let totalReads = state.ids.length
      let worstReads = 1
      for (const { value, child } of children) {
        const plan = select(child, remaining - cost)
        cases.push({ value, next: plan.root })
        extra = checked(extra + plan.extra)
        unresolved += plan.unresolved
        worstCost = Math.max(worstCost, cost + plan.worstCost)
        totalCost = checked(totalCost + plan.totalCost)
        totalReads += plan.totalReads
        worstReads = Math.max(worstReads, 1 + plan.worstReads)
      }
      if (!best || extra < best.extra || (extra === best.extra && totalCost < best.totalCost)) {
        best = { root: { key, cost, cases }, extra, unresolved, totalCost, worstCost, totalReads, worstReads }
      }
    }
    state.plans.set(remaining, best)
    return best
  }

  try {
    const initial = solve(branches.map((_, i) => i), 0)
    const requiredCost = required.reduce((n, { cost = 1 }) => checked(n + cost), 0)
    if (budget < (allowPartial ? requiredCost : initial.worst)) {
      return { status: 'insufficient_budget', neededCost: allowPartial ? requiredCost : initial.worst }
    }
    return {
      status: 'ready', groups: branches.length,
      fullCost: initial.worst, ...select(initial, Math.min(initial.worst, budget)),
    }
  } catch (error) {
    if (error !== limit) throw error
    return { status: 'limit' }
  }
}

export function advance(node, result) {
  if (result?.verified !== true || !scalar(result.value)) return { status: 'unverified' }
  const branch = node.cases.find(c => c.value === result.value)
  return branch ? { next: branch.next } : { status: 'incompatible' }
}

export function leafStatus(node) {
  if (node.partial) return 'budget'
  return node.outcomes.length === 1 ? 'settled' : 'unresolved'
}

// The reader receives one key at a time. Count attempts, including failed
// checks. Only the caller can confirm a source, field and quotation.
export function followPlan(plan, read) {
  if (plan.status !== 'ready') return { status: plan.status, spent: 0, trace: [] }
  const trace = []
  let spent = 0
  let node = plan.root
  while (!node.outcomes) {
    const { key, cost } = node
    spent += cost
    const step = advance(node, read(key))
    trace.push(key)
    if (step.status) return { status: step.status, spent, trace }
    node = step.next
  }
  return { status: leafStatus(node), spent, trace, outcomes: node.outcomes }
}
