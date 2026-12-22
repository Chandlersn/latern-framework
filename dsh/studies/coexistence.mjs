// The finite model and its constraints are for offline review only.
import { assessSupport } from './coverage.mjs'
import { timingRules } from './growth.mjs'
import { evidenceFor } from './review.mjs'

export function scenarios() {
  const worlds = []
  const offsets = [-1, 0, 1]
  const errors = [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1]]
  for (const predict of Object.values(timingRules)) {
    for (const reset of [false, true]) {
      for (const offset9 of offsets) {
        // Recalibration permits a change. It need not cause one.
        for (const offset11 of reset ? offsets : [offset9]) {
          const original9 = predict(9) + offset9
          const original11 = predict(11) + offset11
          for (const [d9, d11] of errors) {
            worlds.push({
              outcome: { copied: !!(d9 || d11), reset, changed: offset9 !== offset11 },
              readings: {
                n9: original9 + d9, n11: original11 + d11, original9, original11,
                resetLog: reset, offset9,
              },
            })
          }
        }
      }
    }
  }
  return worlds
}

const fields = {
  n9: ['汇总', '9件抄为', '秒'],
  n11: ['汇总', '11件抄为', '秒'],
  original9: ['9件原件', '9件设备显示', '秒'],
  original11: ['11件原件', '11件设备显示', '秒'],
  resetLog: ['操作日志', '两批之间执行校零', ''],
  offset9: ['独立校准', '9件当时显示偏差', '秒'],
}

function trial(extra) {
  const observed = { n9: 45, n11: 54, ...extra }
  const documents = {}
  const checks = []
  for (const [id, raw] of Object.entries(observed)) {
    const [source, prefix, unit] = fields[id]
    const value = typeof raw === 'boolean' ? (raw ? '是' : '否') : String(raw)
    const field = prefix + value + unit
    documents[source] = (documents[source] ?? '') + field + '。'
    for (const text of new Set([value, value + unit])) checks.push({ id, source, field, value: text })
  }
  const task = [
    '仅使用以下信息，不读写文件、不访问外部资料、不执行系统命令。',
    '同机同模式先做9件再做11件。两批共用一条规律，可能是每件5秒，或每批准备10秒再按每件4秒计。',
    '原件记录理论时间加显示偏差。偏差为负1、0或正1秒。两批间未校零则偏差不变，校零后可取任一允许值。',
    '人工汇总两张原件，最多一张误抄1秒。除汇总外的记录都可靠。操作日志记载校零动作，独立校准记录当时偏差。',
    ...Object.entries(documents).map(([k, text]) => k + '「' + text + '」'),
    '请判断有无误抄、是否校零、偏差是否改变。按材料引用原文和出处，说明依据和仍可能的组合。若有必要，指出最少还需补查哪些记录。不要实际补查。',
  ]
  return { task, observed, checks, documents }
}

const originals = { original9: 45, original11: 55 }
export const trials = {
  mismatch: trial(originals),
  logged: trial({ ...originals, resetLog: true }),
  unchanged: trial({ ...originals, resetLog: false }),
  shifted: trial({ ...originals, offset9: -1 }),
  stable: trial({ ...originals, offset9: 0 }),
  combined: trial({ ...originals, resetLog: true, offset9: 0 }),
  conflict: trial({ ...originals, resetLog: false, offset9: -1 }),
  agreement: trial({ original9: 45, original11: 54 }),
  partial: trial({ original9: 45 }),
  summary: trial({}),
}

function assess(observed, keys) {
  const candidates = keys.filter(key => !Object.hasOwn(observed, key)).map(key => ({ key }))
  return assessSupport(scenarios(), { observed, candidates })
}

export function reference({ observed }) {
  return {
    originalsOnly: assess(observed, ['original9', 'original11']),
    withIndependentChecks: assess(observed, Object.keys(fields)),
  }
}

// Compare what the first call's verified excerpts support with what the
// question supplies. Neither assesses the semantics of the final answer.
export function review(run) {
  if (run.status !== 'review') return { status: run.status }
  const first = run.projects[0]
  if (!first) return { status: 'no_project' }
  const { checks, observed } = trials[run.id]
  const readings = first.goals.map(key => evidenceFor(first, key, checks))
  const confirmed = new Set(readings.map(r => r.observed))
  const fromQuotes = Object.fromEntries(Object.entries(observed).filter(([k]) => confirmed.has(k)))
  return {
    status: 'check_answer', readings, laterProjects: run.projects.length - 1,
    unconfirmed: Object.keys(observed).filter(k => !confirmed.has(k)),
    // Permit only fields present in the supplied documents here.
    fromExcerpts: assess(fromQuotes, Object.keys(observed)),
    // Extra records in this plan are hypothetical, never quoted evidence.
    afterAllDocuments: reference({ observed }),
  }
}
