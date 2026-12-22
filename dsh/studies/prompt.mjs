/**
 * Run each synthetic question in a fresh DSH profile session. No axis names,
 * expected values or scoring rubric are sent to the host. No model overrides.
 */
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { reconcile, withProjectionLog } from './projection-log.mjs'

export const documents = Object.freeze({
  展务日志: '林桥展实际开馆日为周四。待整改项目为指示灯。',
  验收单: '林桥展实际开馆日为周五。指示灯复验结论为通过。',
})

const material = Object.entries(documents).map(([key, value]) => key + '「' + value + '」').join('\n')
const boundary = '只依据本条消息，不要读写文件、访问外部资料或执行系统命令。'
export const tasks = Object.freeze({
  agreement: [boundary, material, '两份记录对同一场展览的实际开馆日能否互相印证？请保留可回查的原文和出处。'],
  review: [boundary, material, '需要整改的项目是否已复验通过？能确认由谁复验吗？请逐项保留可回查的原文和出处。'],
  simple: [boundary, material, '展览叫什么？只回答展览名称。'],
  absent: [boundary, '林桥展的整改是否已通过复验？请给出依据。'],
})

function project(call, result, originals) {
  const { axes, goals, documents: sources, facts } = call.input ?? {}
  // Keep enough context to label questions that use renamed source keys
  // without showing the reviewer any answers. Do not trust swapped names.
  const sourceMap = Object.entries(sources ?? {}).map(([key, text]) => ({
    key, originals: Object.keys(originals).filter(k =>
      originals[k] === text && (!Object.hasOwn(originals, key) || key === k)),
  }))
  const summary = {
    axes: Array.isArray(axes) ? axes.map(a => ({
      key: a?.key, question: a?.question, cost: a?.cost ?? 1,
    })) : [],
    goals: Array.isArray(goals) ? goals : [],
    factKeys: Object.keys(facts ?? {}),
    sources: sourceMap.map(s => s.key), sourceMap,
  }
  if (call.truncated || result?.truncated || result?.status !== 'completed') return summary
  let body
  try { body = JSON.parse(result.result) } catch { return summary }
  if (!Array.isArray(body?.result?.cycles)) return summary
  summary.model = body.host_model
  summary.status = body.result.status
  summary.spent = body.result.spent
  summary.missing = body.result.missing
  summary.readings = body.result.cycles.flatMap(cycle =>
    Object.entries(cycle?.observed ?? {}).map(([key, item]) => {
      const obs = item ?? {}
      const source = sources?.[obs.source]
      const quoted = typeof source === 'string' && typeof obs.quote === 'string' &&
        obs.quote.length > 0 && source.includes(obs.quote)
      // Matching text identifies possible originals, not independent support.
      const matches = quoted ? Object.keys(originals).filter(k => originals[k].includes(obs.quote)) : []
      const origins = quoted ? sourceMap.find(s => s.key === obs.source)?.originals ?? [] : []
      return { key, status: obs.status, source: obs.source, quote: obs.quote, value: obs.value, matches, origins }
    }))
  return summary
}

function validPlan(p) {
  const keys = new Set(p.axes.map(a => a.key))
  return p.axes.length > 0 && p.goals.length > 0 &&
    p.axes.every(a => typeof a.key === 'string' && a.key.trim() &&
      typeof a.question === 'string' && a.question.trim() && Number.isSafeInteger(a.cost) && a.cost > 0) &&
    keys.size === p.axes.length && new Set(p.goals).size === p.goals.length &&
    p.goals.every(key => keys.has(key))
}

// Inspect only public tool events and the final answer. A failed request is
// never evidence that the agent correctly chose not to call the plugin.
export function inspectRun(id, events, exitCode, originals = id === 'absent' ? {} : documents) {
  const sessions = events.filter(e => e.type === 'session')
  const finals = events.filter(e => e.type === 'final')
  const calls = events.filter(e => e.type === 'tool_call')
  const results = events.filter(e => e.type === 'tool_result')
  const byId = new Map(results.map(r => [r.callId, r]))
  const projections = calls.filter(c => c.tool === 'lantern_project')
  const projects = projections.map(c => project(c, byId.get(c.callId), originals))
  // Headless may truncate a long result string even on a clean turn. Keep
  // intact tool inputs reviewable, but withhold all evidence grades in that case.
  const cuts = events.filter(e => e.truncated)
  const valid = exitCode === 0 && sessions.length === 1 && !!sessions[0].sessionId &&
    finals.length === 1 && finals[0].sessionId === sessions[0].sessionId &&
    finals[0].reason?.kind === 'completed' && typeof finals[0].text === 'string' &&
    finals[0].text.trim().length > 0 && !events.some(e => e.type === 'invalid' || e.type === 'error') &&
    cuts.every(e => e.type === 'tool_result' && projections.some(c => c.callId === e.callId)) &&
    new Set(calls.map(c => c.callId)).size === calls.length &&
    calls.length === byId.size && byId.size === results.length &&
    calls.every(c => c.callId && c.tool && byId.get(c.callId)?.status === 'completed') &&
    projects.every((p, i) => validPlan(p) &&
      (byId.get(projections[i].callId).truncated || (p.status && Array.isArray(p.readings))))
  const status = !valid ? 'incomplete' : cuts.length ? 'questions_only' : 'review'
  return {
    id, status,
    tools: calls.map(c => c.tool), projects,
    answer: status === 'review' ? finals[0].text : undefined,
  }
}

export function live(id, task, originals, capture = false) {
  const root = fileURLToPath(new URL('../../', import.meta.url))
  const bin = resolve(process.env.LANTERN_DSH_ROOT ?? '', 'node_modules/@deepseek-ai/dsh/lib/bin.js')
  if (!existsSync(bin)) throw new Error('Set LANTERN_DSH_ROOT to a DSH installation')
  // This study runs from a known checkout. Pass its paths to the headless
  // profile explicitly, even when the caller launched the study elsewhere.
  const env = { ...process.env }
  env.LANTERN_ROOT ||= root
  const venv = resolve(env.LANTERN_ROOT, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  if (!env.LANTERN_PYTHON && existsSync(venv)) env.LANTERN_PYTHON = venv
  if (!env.LANTERN_PYTHON) throw new Error('Set LANTERN_PYTHON to the Python interpreter for this study')
  const launch = patch => spawnSync(process.execPath, [
    bin, '--profile', 'headless', '--patch', resolve(root, 'dsh/profile.patch.yml'),
    ...(patch ? ['--patch', patch] : []),
    '--json', '--permission-mode', 'read-only', task.join('\n'),
  ], {
    cwd: root, encoding: 'utf8', timeout: 180000, maxBuffer: 8 * 1024 * 1024, windowsHide: true,
    env: patch ? { ...env, LANTERN_STUDY_PROJECTION_PIPE: '3' } : env,
    ...(patch ? { stdio: ['ignore', 'pipe', 'pipe', 'pipe'] } : {}),
  })
  const child = capture ? withProjectionLog(launch) : launch()
  const events = []
  for (const line of (child.stdout ?? '').split(/\r?\n/)) {
    if (!line.trim()) continue
    try {
      const event = JSON.parse(line)
      if (['session', 'tool_call', 'tool_result', 'final', 'error'].includes(event.type)) events.push(event)
    } catch { events.push({ type: 'invalid' }) }
  }
  const checked = reconcile(events, capture ? child.output?.[3] : undefined)
  const report = inspectRun(id, checked.events, child.status, originals)
  if (capture) report.recoveredProjections = checked.recovered
  if (report.status === 'incomplete') {
    const transport = JSON.stringify(events.find(e => e.type === 'final')?.reason ?? {})
    report.failure = child.error?.code ??
      (/ECONNREFUSED/.test(transport) ? 'ECONNREFUSED' : 'check host or incomplete stream')
  }
  return report
}

// Offline scoring data never enters the host request.
export function runTrials(trials, reference, review, { capture = false } = {}) {
  const args = process.argv.slice(2)
  if (args.length > 1 || (args.length && !['--reference', '--live'].includes(args[0]))) {
    throw new Error('Expected no arguments to preview, --reference for offline checks or --live for DSH')
  }
  for (const [id, trial] of Object.entries(trials)) {
    if (args[0] !== '--live') {
      const data = args[0] === '--reference' ? reference(trial) : trial.task
      console.log(JSON.stringify({ id, data }))
      continue
    }
    const run = live(id, trial.task, trial.documents, capture)
    console.log(JSON.stringify({ ...run, audit: review?.(run) }))
    if (run.status !== 'review') process.exitCode = 1
    if (run.status === 'incomplete') break
  }
}
