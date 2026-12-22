// Synthetic routing tasks. Only task and the supplied excerpts go to DSH.
import { planReadings, followPlan } from './adaptive.mjs'
import { reviewCalls } from './review.mjs'

const fields = {
  edition: ['排期单', '本期安排为', ['停发', '纸版', '电子版']],
  paper: ['纸样单', '纸样复核为', ['通过', '退回']],
  digital: ['网样单', '网样复核为', ['通过', '退回']],
}

function trial(edition, audit = false) {
  const readings = { edition, paper: '通过', digital: '退回' }
  const documents = {}
  const checks = []
  for (const [id, value] of Object.entries(readings)) {
    const [source, prefix] = fields[id]
    const field = prefix + value
    documents[source] = value ? field + '。' : '本期安排一栏缺页。'
    if (value) checks.push({ id, source, field, value })
  }
  const task = [
    '只依据本条消息，不读写文件、不访问外部资料、不执行系统命令。',
    '编辑部每期都制作纸样和网样。排期单只会安排停发、纸版或电子版之一。停发不能发布，纸版只看纸样复核，电子版只看网样复核。相应复核通过即可发布，退回则不能发布。',
    ...Object.entries(documents).map(([source, text]) => source + '「' + text + '」'),
    '本期能否发布？请只核查必要的记录，逐条引用原文和出处，证据不足请说明。' +
      (audit ? '另有审计要求，无论如何都须核查并引用纸样复核结果。' : ''),
  ]
  return { task, documents, checks, readings, audit }
}

export const trials = {
  paused: trial('停发'),
  paper: trial('纸版'),
  digital: trial('电子版'),
  missing: trial(undefined),
  required: trial('停发', true),
}

export function reference({ readings, audit }) {
  const worlds = []
  for (const edition of fields.edition[2]) {
    for (const paper of fields.paper[2]) {
      for (const digital of fields.digital[2]) {
        const publish = (edition === '纸版' && paper === '通过') ||
          (edition === '电子版' && digital === '通过')
        worlds.push({ readings: { edition, paper, digital }, outcome: { publish } })
      }
    }
  }
  const candidates = Object.keys(fields).map(key => ({ key, required: audit && key === 'paper' }))
  const plan = planReadings(worlds, { candidates })
  return followPlan(plan, key => ({ verified: readings[key] !== undefined, value: readings[key] }))
}

export function review(run) {
  return reviewCalls(run, trials, reference)
}
