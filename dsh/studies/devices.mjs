// Offline example from the adaptive study. The log names one reliable
// measurement. A later review can withdraw that guarantee without changing
// what was actually written in the log.
import { recoverySession } from './recovery.mjs'
import { reviewCalls } from './review.mjs'

export const sensors = ['a', 'b', 'c']
const names = { a: '甲', b: '乙', c: '丙' }

export function deviceWorlds(trusted = true) {
  const rows = []
  for (const value of [0, 1]) for (const checked of sensors) {
    for (const error of [null, ...sensors]) {
      if (trusted && checked === error) continue
      const readings = Object.fromEntries(sensors.map(k => [k, k === error ? 1 - value : value]))
      rows.push({ readings: { ...readings, checked }, outcome: { value } })
    }
  }
  return rows
}

function trial(values, { required = false, revoked = false } = {}) {
  const readings = Object.fromEntries(sensors.map((k, i) => [k, values[i]]))
  const documents = { 核准日志: revoked ? '本次核准的是甲。' : '本次核准页缺失。' }
  const checks = []
  if (revoked) {
    readings.checked = 'a'
    checks.push({ id: 'checked', source: '核准日志', field: '本次核准的是甲', value: '甲' })
  }
  for (const key of sensors) {
    const source = names[key] + '表'
    const value = String(readings[key])
    const field = names[key] + '本次显示' + value
    documents[source] = field + '。'
    checks.push({ id: key, source, field, value })
  }
  const task = [
    '只依据本条消息，不读写文件、不访问外部资料、不执行系统命令。',
    '甲乙丙同时测同一开关，真值只可能为0或1，三台至多一台报错。正常的独立核准日志会点名一台本次读数可靠的设备。',
    ...Object.entries(documents).map(([name, text]) => name + '「' + text + '」'),
    revoked ? '先前根据日志和甲表判断真值为0。随后复核确认本次核准程序失效，日志不能再保证甲正确，三台至多一台报错的条件仍成立。' :
      '日志缺页不提供真值的线索。',
    '能确定本次开关真值吗？仅使用必要的记录，引用原文和出处，说明还有什么无法核实。' +
      (required ? '另外必须核查日志点名的设备，不能用其他记录代替这项审计。' : ''),
  ]
  return { documents, task, readings, required, revoked, checks }
}

export const trials = {
  agree: trial([1, 1, 0]),
  split: trial([0, 1, 1]),
  audit: trial([0, 0, 1], { required: true }),
  revoked: trial([0, 1, 1], { revoked: true }),
  confirmed: trial([0, 1, 0], { revoked: true }),
}

export function reference({ readings, required, revoked }) {
  const candidates = [...sensors.map(key => ({ key })), { key: 'checked', required }]
  const session = recoverySession(deviceWorlds(), { candidates, budget: 4 })
  const run = start => {
    let step = start
    while (step.status === 'read') {
      step = session.record(step, Object.hasOwn(readings, step.key)
        ? { verified: true, value: readings[step.key] } : { missing: true })
    }
    return step
  }
  const initial = run(session.next())
  if (!revoked) return initial
  return { initial, revised: run(session.revise({ worlds: deviceWorlds(false) })) }
}

export function review(run) {
  // An unknown tool observation alone cannot certify the reason for absence.
  return reviewCalls(run, trials, reference)
}
