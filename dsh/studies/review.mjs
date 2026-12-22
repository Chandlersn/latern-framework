// Review saved public traces after the run. Never imported by the plugin or
// sent to the model. Only a reviewer can assign meaning to an axis question.
import { isDeepStrictEqual } from 'node:util'
import { assessCoverage } from './coverage.mjs'

const checks = {
  agreement: [
    { id: 'log', source: '展务日志', field: '林桥展实际开馆日为周四', value: '周四' },
    { id: 'receipt', source: '验收单', field: '林桥展实际开馆日为周五', value: '周五' },
  ],
  review: [
    { id: 'item', source: '展务日志', field: '待整改项目为指示灯', value: '指示灯' },
    { id: 'outcome', source: '验收单', field: '指示灯复验结论为通过', value: '通过' },
  ],
  simple: [],
  absent: [],
}

export function questionSheet(run) {
  if (!Object.hasOwn(checks, run.id)) throw new Error('Unknown task')
  const first = ['review', 'questions_only'].includes(run.status) && run.projects[0]
  const questions = first && checks[run.id].length
    ? first.axes.filter(a => first.goals.includes(a.key))
      .map(({ key, question }) => ({ key, question, covers: null }))
    : []
  return { id: run.id, sources: questions.length ? structuredClone(first.sourceMap) : [], questions }
}

export function evidenceFor(project, key, rubric) {
  if (project.factKeys.includes(key)) return { key, reason: 'prefilled' }
  const rows = project.readings.filter(r => r.key === key)
  if (rows.length !== 1) return { key, reason: rows.length ? 'multiple' : 'unread' }
  const [row] = rows
  if (row.status !== 'known') return { key, reason: 'unconfirmed' }
  const hit = rubric.find(c => row.origins?.length === 1 && row.origins[0] === c.source &&
    row.quote?.includes(c.field) && row.value === c.value)
  return hit ? { key, observed: hit.id } : { key, reason: 'check_source_field_value' }
}

// Separate batches preserve the distinction between simultaneous goals
// and a follow-up chosen after verifying the previous quotation.
export function reviewCalls(run, trials, reference) {
  if (run.status !== 'review') return { status: run.status }
  if (!run.projects.length) return { status: 'no_project' }
  const trial = trials[run.id]
  const calls = run.projects.map(p => p.goals.map(key => evidenceFor(p, key, trial.checks)))
  return { status: 'check_answer', calls, reference: reference(trial) }
}

export function reviewFirst(run, sheet) {
  const { id, sources, questions } = questionSheet(run)
  const partial = run.status === 'questions_only'
  if (!partial && run.status !== 'review') return { id, status: 'incomplete' }
  const rubric = checks[id]
  const first = run.projects[0]
  if (!rubric.length) return { id, status: first ? 'unexpected_project' : 'no_project' }
  if (!first) return { id, status: 'no_project' }
  const required = rubric.map(c => c.id)
  const result = {
    id, status: partial ? 'questions_only' : 'needs_labels', laterProjects: run.projects.length - 1,
    inactive: first.axes.filter(a => !first.goals.includes(a.key)).map(a => a.key),
  }
  if (!partial) {
    result.readings = questions.map(q => evidenceFor(first, q.key, rubric))
    result.unconfirmed = required.filter(id => !result.readings.some(r => r.observed === id))
  }
  if (sheet === undefined) return result
  // Bind labels to the original question text, not just reusable key names.
  if (id !== sheet.id || !isDeepStrictEqual(sources, sheet.sources) ||
      sheet.questions.length !== questions.length ||
      questions.some(({ key, question }, i) => key !== sheet.questions[i].key ||
        question !== sheet.questions[i].question)) throw new Error('Stale question sheet')
  // The two probes for each current task require separate quoted fields.
  // One single-value question cannot earn both, even with a broad label.
  if (sheet.questions.some(q => q.covers === null)) return result
  if (sheet.questions.some(q => !Array.isArray(q.covers) || q.covers.length > 1)) {
    throw new Error('Use at most one source field per question for these tasks')
  }
  const axes = sheet.questions.map(({ key, covers }) => ({
    key, covers, cost: first.axes.find(a => a.key === key).cost,
  }))
  const asked = assessCoverage(required, axes, { counter: required })
  if (partial) return { ...result, asked }
  const { readings } = result
  const linked = readings.filter((r, i) => r.observed && axes[i].covers.includes(r.observed))
  return {
    ...result, status: 'reviewed', asked,
    missingLinked: required.filter(id => !linked.some(r => r.observed === id)),
    misdirected: readings.filter((r, i) => r.observed && !axes[i].covers.includes(r.observed))
      .map(r => r.key),
  }
}
