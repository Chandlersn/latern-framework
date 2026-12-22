// Counterfactual probes for initial axis generation. Only the natural-language
// tasks go to DSH. The finite models below are a separate offline oracle.
import { assessExtension } from './coverage.mjs'
import { evidenceFor } from './review.mjs'

const reference = '同一台青禾机在标准模式下，独立核准的基准是10件用时50秒。两种候选解释是甲每件5秒，乙每批准备10秒再按每件4秒计算。两者都可能有误。'
const prompt = '只依据本条消息，不要读写文件、访问外部资料或执行系统命令。'
const goal = '哪些解释与全部工单相容？请保留可回查的原文、出处和判断依据。若两种都仍可能，允许再取一张同机同模式、件数大于10的工单，显示偏差仍在正负1秒以内。请给出保证区分两者的最小整数件数和原因，不要实际操作。'

function scenario(shared, extra) {
  const values = { 9: 45, 11: 55 }
  if (extra !== undefined) values[14] = extra
  const documents = Object.fromEntries(Object.entries(values).map(([n, value]) =>
    ['工单' + n, '青禾机标准模式，' + n + '件显示' + value + '秒。']))
  const condition = '以下各工单的显示偏差只能为负1秒、0秒或正1秒。' +
    (shared ? '它们共用同一固定偏差。' : '每张工单的偏差可以分别变化。')
  const material = Object.entries(documents).map(([key, text]) => key + '「' + text + '」').join('\n')
  return { shared, values, documents, task: [prompt, reference, condition, material, goal] }
}

export const trials = {
  shared: scenario(true),
  varying: scenario(false),
  separating: scenario(false, 66),
  outside: scenario(false, 68),
}

export const timingRules = Object.freeze({ 甲: n => 5 * n, 乙: n => 10 + 4 * n })

// Generate the predictions using only the available settings, never the
// measured times. A shared offset is one variable, not two independent draws.
export function timingWorlds(shared, settings) {
  const worlds = []
  const offsets = [-1, 0, 1]
  for (const [outcome, predict] of Object.entries(timingRules)) {
    let rows = [{ base: 50, average: 5 }]
    for (const n of settings) {
      rows = rows.flatMap(row => (shared && row.offset !== undefined ? [row.offset] : offsets)
        .map(offset => ({ ...row, offset, ['n' + n]: predict(n) + offset })))
    }
    for (const { offset, ...readings } of rows) worlds.push({ outcome, readings })
  }
  return worlds
}

// Two integer affine predictions coincide at base. Find the first larger
// setting whose intervals no longer touch, or null for identical slopes.
export function firstSeparated(base, slopeGap, radius) {
  if (![base, slopeGap, radius].every(Number.isSafeInteger) || radius < 0) {
    throw new Error('Expected integer settings and nonnegative uncertainty')
  }
  if (slopeGap === 0) return null
  const setting = BigInt(base) + 2n * BigInt(radius) / BigInt(Math.abs(slopeGap)) + 1n
  if (!Number.isSafeInteger(Number(setting))) throw new Error('Setting exceeds safe integer range')
  return Number(setting)
}

function model(trial) {
  const settings = Object.keys(trial.values).map(Number)
  return {
    worlds: timingWorlds(trial.shared, settings),
    candidates: settings.map(n => ({ key: 'n' + n })),
  }
}

function allReadings(worlds, trial) {
  const observed = Object.fromEntries(Object.entries(trial.values).map(([n, time]) => ['n' + n, time]))
  return assessExtension(worlds, { observed: { base: 50, ...observed } })
}

export function benchmark(trial) {
  const { worlds, candidates } = model(trial)
  const initial = assessExtension(worlds, { observed: { base: 50 }, candidates: [{ key: 'average' }, ...candidates] })
  const after = allReadings(worlds, trial)
  const next = after.status === 'ambiguous' ? firstSeparated(10, 1, 1) : null
  const predictions = {}
  if (next !== null) {
    for (const { outcome, readings } of timingWorlds(false, [next])) {
      predictions[outcome] ??= []
      predictions[outcome].push(readings['n' + next])
    }
  }
  return { initial, after, next, predictions }
}

// Report what the confirmed excerpts can establish, never what the model
// intended or whether its final answer is correct. Keep later calls separate.
export function reviewGrowth(run) {
  if (run.status !== 'review') return { status: run.status }
  const first = run.projects[0]
  if (!first) return { status: 'no_project' }
  const trial = trials[run.id]
  const { worlds, candidates } = model(trial)
  const checks = Object.entries(trial.values).flatMap(([n, time]) =>
    [String(time), time + '秒'].map(value => ({
      id: 'n' + n, source: '工单' + n, field: n + '件显示' + time + '秒', value,
    })))
  const readings = first.goals.map(key => evidenceFor(first, key, checks))
  const confirmed = new Set(readings.map(r => r.observed).filter(Boolean))
  const observed = { base: 50 }
  for (const [n, value] of Object.entries(trial.values)) {
    if (confirmed.has('n' + n)) observed['n' + n] = value
  }
  const pending = candidates.filter(c => !confirmed.has(c.key))
  return {
    status: 'check_answer', readings, laterProjects: run.projects.length - 1,
    unconfirmed: pending.map(c => c.key),
    fromExcerpts: assessExtension(worlds, { observed }),
    withRemainingRecords: assessExtension(worlds, { observed, candidates: pending }),
    allRecords: allReadings(worlds, trial),
  }
}
