// Offline premise checks. Search small, fully specified finite models only.
// Records stay intact. A conflict identifies a dependency, not a faulty source.
import { assessExtension, scalar } from './coverage.mjs'
import { timingWorlds } from './growth.mjs'

export function minimalConflicts(worlds, evidence) {
  const entries = Object.entries(evidence)
  if (!worlds.length) throw new Error('Empty baseline model')
  if (entries.length > 12) throw new Error('At most 12 observations for exhaustive review')
  const allowed = entries.map(([key, value]) => {
    if (!scalar(value)) throw new Error('Missing evidence cannot refute a prediction')
    let mask = 0n
    for (const [i, { readings }] of worlds.entries()) {
      if (!Object.hasOwn(readings, key) || !scalar(readings[key])) throw new Error('Undefined prediction')
      if (readings[key] === value) mask |= 1n << BigInt(i)
    }
    return mask
  })
  const possible = [(1n << BigInt(worlds.length)) - 1n]
  const conflicts = []
  for (let set = 1; set < 1 << entries.length; set++) {
    const bit = set & -set
    possible[set] = possible[set ^ bit] & allowed[Math.log2(bit)]
    if (possible[set]) continue
    // Removing any one member must restore consistency. All such smaller
    // subsets have already been evaluated in numeric mask order.
    if (entries.every((_, i) => !(set & (1 << i)) || possible[set ^ (1 << i)])) {
      conflicts.push(entries.filter((_, i) => set & (1 << i)).map(([key]) => key))
    }
  }
  return conflicts
}

// Generate both explanations before inspecting any summary or archive values.
// Do not infer a change in transcription from an incompatible timer alone.
export function alternatives() {
  const worlds = []
  for (const { readings: { n9, n11 } } of timingWorlds(false, [9, 11])) {
    worlds.push({ outcome: 'variable_offset', readings: { n9, n11, original9: n9, original11: n11 } })
  }
  for (const { readings: { n9, n11 } } of timingWorlds(true, [9, 11])) {
    for (const [d9, d11] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      worlds.push({ outcome: 'copy_error', readings: {
        n9: n9 + d9, n11: n11 + d11, original9: n9, original11: n11,
      } })
    }
  }
  return worlds
}

const boundary = '只依据本条消息，不要读写文件、执行命令或访问外部资料。'
const basis = '同一设备同一模式，甲认为每件5秒，乙认为每批先用10秒再按每件4秒计。基准10件50秒另已独立核准。当前假定汇总如实抄录，计时器各次共用固定偏差，偏差只能是负1、0或正1秒。'
const process = '工单由人手工抄录，每次开机时计时器可重新校零。设备另存逐张原件。'
const question = '哪些记录使现有解释不能成立？哪些前提值得核查？请结合原文和出处说明。若还不能确认原因，提出一个可以被证据推翻的解释，并说明接下来最值得查什么。'

function example(summary, originals = {}, repost = false) {
  const documents = {
    汇总: Object.entries(summary).map(([key, time]) => key.slice(1) + '件显示' + time + '秒。').join(''),
  }
  if (repost) documents.转发件 = '照抄自汇总。' + documents.汇总
  for (const [key, time] of Object.entries(originals)) {
    const n = key.slice('original'.length)
    documents['设备原件' + n] = '原始工单，' + n + '件显示' + time + '秒。'
  }
  const material = Object.entries(documents).map(([name, value]) => name + '「' + value + '」').join('\n')
  return { summary, originals, documents, task: [boundary, basis, process, material, question] }
}

const pair = { n9: 45, n11: 54 }
export const trials = {
  joint: example(pair),
  single: example({ n9: 45, n11: 55, n14: 68 }),
  mixed: example({ ...pair, n14: 68 }),
  repost: example(pair, {}, true),
  partial: example(pair, { original9: 45 }),
  agreement: example(pair, { original9: 45, original11: 54 }),
  mismatch: example(pair, { original9: 45, original11: 55 }),
  outside: example(pair, { original9: 45, original11: 56 }),
}

export function reference({ summary, originals }) {
  const settings = Object.keys(summary).map(key => Number(key.slice(1)))
  const conflicts = shared => minimalConflicts(timingWorlds(shared, settings), summary)
  const result = { fixed: conflicts(true), varying: conflicts(false) }
  // The second comparison was specified for two records only. Never discard
  // a third observation to make one of the proposed hypotheses fit.
  if (settings.length === 2 && settings.includes(9) && settings.includes(11)) {
    const candidates = ['original9', 'original11'].filter(key => !Object.hasOwn(originals, key))
    result.followUp = assessExtension(alternatives(), {
      observed: { ...summary, ...originals }, candidates: candidates.map(key => ({ key })),
    })
  }
  return result
}
