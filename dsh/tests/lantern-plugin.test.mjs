import { strict as assert } from 'node:assert'
import { spawn } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join, resolve } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { name, inject, apply } from '../lantern-plugin.mjs'
import { resolveInterpreter, requirePythonConfig } from '../lib/bridge.mjs'
import { documents as studySources, inspectRun, tasks } from '../studies/prompt.mjs'
import { questionSheet, reviewFirst } from '../studies/review.mjs'

const root = fileURLToPath(new URL('../../', import.meta.url))
const venv = join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')

function subprocessRuntime(spawned = []) {
  return {
    async resolveExecutable(command) {
      assert.equal(command, 'python')
      return process.env.LANTERN_TEST_PYTHON || process.env.LANTERN_PYTHON ||
        (existsSync(venv) ? venv : command)
    },
    spawn(spec) {
      spawned.push(spec)
      const child = spawn(spec.argv[0], spec.argv.slice(1), {
        cwd: spec.cwd,
        stdio: ['pipe', 'pipe', 'pipe'],
      })
      const done = new Promise((resolve, reject) => {
        child.once('error', reject)
        child.once('close', (exitCode, signal) => resolve({ exitCode, signal }))
      })
      return {
        stdin: child.stdin,
        stdout: child.stdout,
        stderr: child.stderr,
        collected: {},
        done,
        terminate() { child.kill() },
        async waitForExit() { await done; return true },
      }
    },
  }
}

function systemPromptRuntime(sections = []) {
  return {
    getSectionOrder() { return 3050 },
    section(definition) {
      sections.push(definition)
      return () => {}
    },
  }
}

test('system instructions put drafting before catalog lookup and only name admitted tools', () => {
  const sections = []
  const scope = {}
  const tools = {
    definitions: new Map(),
    register(tool) { this.definitions.set(tool.name, tool) },
    get(name, agent, toolSet) {
      assert.equal(agent, scope)
      return toolSet.has(name) && this.definitions.get(name)
    },
  }
  apply({ tools, systemPrompt: systemPromptRuntime(sections) })
  assert.equal(sections.length, 1)
  const [section] = sections
  assert.equal(section.name, 'tool:lantern')
  const prompt = (...keys) => section.text({ scope, toolSet: new Set(keys) })
  assert.equal(prompt('lantern_evidence'), '')
  const guidance = prompt('lantern_project')
  assert.doesNotMatch(guidance, /lantern_evidence|lantern_architecture|lantern_distill/)
  assert.match(prompt('lantern_project', 'lantern_evidence'), /lantern_evidence/)
  assert.match(guidance, /user.s question[\s\S]*Brainstorm[\s\S]*before consulting any axis catalog[\s\S]*explicit axes/)
  assert.match(guidance, /domain principles/)
  assert.match(guidance, /no fixed checklist or quota/)
  assert.match(guidance, /same set of readings still fit opposite conclusions/)
  assert.match(guidance, /Keep questions that only work together/)
  assert.match(guidance, /grounded rule[\s\S]*predict different readings/)
  assert.match(guidance, /uncertainty or shared assumptions/)
  assert.match(guidance, /what to measure[\s\S]*Never invent the reading/)
  assert.doesNotMatch(guidance, /13 件|工单|5n|10\s*\+\s*4n/)
  assert.match(guidance, /one redundant question at a time[\s\S]*Recheck/)
  assert.doesNotMatch(guidance, /林桥展|展务日志|验收单|指示灯/)
  assert.match(guidance, /one directly quotable value/)
  assert.match(guidance, /independently verified inputs belong in facts/)
  assert.match(guidance, /Ask separately[\s\S]*naming its source/)
  assert.match(guidance, /requested record and field/)
  assert.match(guidance, /"resolved"[\s\S]*may still disagree/)
  assert.match(guidance, /no evidence[\s\S]*skip the call/)
  assert.match(guidance, /missing evidence from conflicting evidence/)
  assert.match(guidance, /minimal conflicting set[\s\S]*one shared premise at a time/)
  assert.match(guidance, /independent check[\s\S]*Preserve all original evidence/)
  assert.match(guidance, /causes can coexist[\s\S]*across all remaining explanations[\s\S]*unresolved dependencies/)
  assert.match(guidance, /Before pruning[\s\S]*change which others are needed/)
  assert.match(guidance, /Reassess after each verified reading[\s\S]*missing, conflicting or unverified[\s\S]*all required sources/)
  assert.match(guidance, /confirmed unavailable[\s\S]*remaining permissions and budget/)
  assert.match(guidance, /premise is withdrawn[\s\S]*reconsider excluded possibilities[\s\S]*unmet required checks/)
  assert.match(guidance, /For CLIS[\s\S]*drafts until human confirmation[\s\S]*at most twice[\s\S]*action or conclusion/)
  assert.match(guidance, /Before stopping early[\s\S]*intermediate conflict[\s\S]*hypothetical readings as evidence/)
  assert.match(guidance, /differ in one reading[\s\S]*cost of completing the evidence path/)
  assert.match(guidance, /before the first reading[\s\S]*observation, relation, principle or original[\s\S]*newly shared dependencies/)
  assert.match(guidance, /change of origin[\s\S]*prior costs once[\s\S]*dependencies on earlier readings/)
  assert.match(guidance, /推演、对立、回环、包含、映射、转化、协同[\s\S]*Never force a pair/)
  assert.doesNotMatch(guidance, /核准日志|甲表|deviceWorlds|recoverySession/)
  assert.doesNotMatch(guidance, /original9|resetLog|offset9|校零|误抄|45、55/)
})

test('an incomplete turn cannot be counted as a direct answer or successful projection', () => {
  const session = { type: 'session', sessionId: 'one' }
  const final = { type: 'final', sessionId: 'one', reason: { kind: 'completed' }, text: '林桥展' }
  const ok = [session, final]
  const call = { type: 'tool_call', callId: 'a', tool: 'lantern_project', input: {} }
  const result = { type: 'tool_result', callId: 'a', status: 'completed', result: '{}' }
  assert.equal(inspectRun('simple', ok, 0).status, 'review')
  assert.equal(inspectRun('simple', ok, 1).status, 'incomplete')
  for (const events of [[session], [session, { ...final, reason: null }],
    [session, { ...final, sessionId: 'two' }], [session, call, final],
    [session, call, { ...result, status: 'error' }, final],
    [session, call, { ...result, truncated: true }, final], [session, call, result, final]]) {
    assert.equal(inspectRun('agreement', events, 0).status, 'incomplete')
  }
  assert.equal(tasks.agreement[1], tasks.review[1])
  assert.equal(tasks.simple[1], tasks.review[1])
  assert.doesNotMatch(JSON.stringify(tasks), /lantern|axis|axes|goals/i)
})

test('one disputed reading, separate source readings and supplied facts preserve different evidence', async () => {
  const tools = []
  let requests = 0
  const ctx = {
    tools: { register(tool) { tools.push(tool) } },
    systemPrompt: systemPromptRuntime(),
    subprocess: subprocessRuntime(),
    llm: {
      async *stream(options) {
        const text = options.messages[0].content[0].text
        const { operation, axis, documents } = JSON.parse(text.slice(text.lastIndexOf('\n\n') + 2))
        assert.equal(operation, 'observe')
        requests += 1
        const source = axis === 'receipt' ? '验收单' : '展务日志'
        const quote = documents[source].split('。')[0]
        const status = axis === 'date' ? 'conflict' : 'known'
        const value = status === 'known' ? quote.slice(-2) : null
        yield { type: 'text-delta', text: JSON.stringify({ axis, status, source, quote, value }) }
        yield { type: 'finish', reason: { kind: 'stop' } }
      },
    },
  }
  apply(ctx, { root, python: 'python' })
  const tool = tools.find(t => t.name === 'lantern_project')
  async function trial(questions, facts = {}) {
    const input = {
      subject: '林桥展', documents: studySources, facts, goals: Object.keys(questions),
      axes: Object.entries(questions).map(([key, question]) => ({ key, question })),
    }
    const exec = { agent: { model: { current: () => ({ provider: 'mock', model: 'fixture' }) } } }
    const output = await tool.execute(input, exec)
    const report = inspectRun('agreement', [
      { type: 'session', sessionId: 'one' },
      { type: 'tool_call', callId: 'a', tool: tool.name, input },
      { type: 'tool_result', callId: 'a', status: 'completed', result: tool.output.render(input, output)[0].text },
      { type: 'final', sessionId: 'one', reason: { kind: 'completed' }, text: '对照' },
    ], 0)
    assert.equal(report.status, 'review')
    return report
  }

  function review(report, labels) {
    const sheet = questionSheet(report)
    for (const q of sheet.questions) q.covers = labels[q.key]
    return reviewFirst(report, sheet)
  }
  const singleRun = await trial({ date: '实际开馆日是哪天？' })
  const [single] = singleRun.projects
  assert.equal(single.status, 'conflict')
  assert.deepEqual(single.readings.flatMap(r => r.matches), ['展务日志'])
  assert.deepEqual(review(singleRun, { date: [] }).asked.missingCounter, ['log', 'receipt'])
  const separate = { diary: '展务日志记载的实际开馆日是哪天？', receipt: '验收单记载的实际开馆日是哪天？' }
  const labels = { diary: ['log'], receipt: ['receipt'] }
  const pairRun = await trial(separate)
  const [pair] = pairRun.projects
  assert.equal(pair.status, 'resolved')
  assert.deepEqual(pair.readings.map(r => [r.matches, r.value]), [[['展务日志'], '周四'], [['验收单'], '周五']])
  assert.deepEqual(review(pairRun, labels).missingLinked, [])
  assert.equal(requests, 3)
  const factsRun = await trial(separate, { diary: '周四', receipt: '周五' })
  const [supplied] = factsRun.projects
  assert.equal(supplied.status, 'resolved')
  assert.deepEqual(supplied.readings.flatMap(r => r.matches), [])
  assert.deepEqual(review(factsRun, labels).unconfirmed, ['log', 'receipt'])
  assert.equal(requests, 3)

  // Two runs with the same values and resolved status. In one the prompt
  // repeats a question. In the other, the reader answers the wrong one.
  const duplicateRun = await trial({ diary: separate.diary, second: '展务日志原文写的是哪天开馆？' })
  const duplicate = review(duplicateRun, { diary: ['log'], second: ['log'] })
  assert.deepEqual(duplicate.asked.missingCounter, ['receipt'])
  assert.equal(duplicate.asked.minimum.keys.length, 1)
  const wrongRun = await trial({ diary: separate.diary, second: separate.receipt })
  const wrong = review(wrongRun, { diary: ['log'], second: ['receipt'] })
  assert.equal(wrongRun.projects[0].status, 'resolved')
  assert.equal(duplicateRun.projects[0].status, 'resolved')
  assert.deepEqual(wrongRun.projects[0].readings, duplicateRun.projects[0].readings)
  assert.deepEqual(wrong.asked.missingCounter, [])
  assert.deepEqual(wrong.misdirected, ['second'])
  assert.deepEqual(wrong.missingLinked, ['receipt'])
  assert.equal(requests, 7)
})

test('a real table distinguishes a missing measurement from text in another record', async () => {
  const lines = readFileSync(join(root, 'lantern/data/penguins.csv'), 'utf8').split(/\r?\n/).slice(0, 5)
  const source = 'penguins.csv'
  const column = lines[0].split(',').indexOf('body_mass_g')
  const mass = i => lines[i].split(',')[column]
  assert.equal(mass(4), 'NA')
  const tools = []
  const ctx = {
    tools: { register(tool) { tools.push(tool) } },
    systemPrompt: systemPromptRuntime(),
    subprocess: subprocessRuntime(),
    llm: {
      async *stream(options) {
        const text = options.messages[0].content[0].text
        assert.match(text, /Match the named source, record and field/)
        assert.match(text, /marked missing, return unknown/)
        const { axis } = JSON.parse(text.slice(text.lastIndexOf('\n\n') + 2))
        const answer = axis === 'first'
          ? { axis, status: 'known', source, quote: lines[1], value: mass(1) }
          : { axis, status: 'unknown', source: null, quote: null, value: null }
        yield { type: 'text-delta', text: JSON.stringify(answer) }
        yield { type: 'finish', reason: { kind: 'stop' } }
      },
    },
  }
  apply(ctx, { root, python: 'python' })
  const tool = tools.find(t => t.name === 'lantern_project')
  const { result } = await tool.execute({
    subject: 'penguins', documents: { [source]: lines.join('\n') }, goals: ['first', 'fourth'],
    axes: [
      { key: 'first', question: 'Record 1 after the header: quote body_mass_g if measured.' },
      { key: 'fourth', question: 'Record 4 after the header: quote body_mass_g if measured.' },
    ],
  }, { agent: { model: { current: () => ({ provider: 'mock', model: 'fixture' }) } } })
  assert.equal(result.status, 'needs_evidence')
  assert.deepEqual(result.answers, { first: '3750' })
  assert.deepEqual(result.missing, ['fourth'])
})

test('installed DSH loads the portable profile patch and scopes Lantern guidance', {
  skip: !process.env.LANTERN_DSH_ROOT && 'set LANTERN_DSH_ROOT to a DSH installation to check assembly',
}, async () => {
  const host = createRequire(resolve(process.env.LANTERN_DSH_ROOT, 'package.json'))
  const load = key => import(pathToFileURL(host.resolve(`@deepseek-ai/${key}`)))
  const { Context } = await load('cordis')
  const { loadOverlayPatches } = await load('dsh-app-boot')
  const { interpolate } = await load('cordis-plugin-loader')
  const { default: SystemPrompt, renderPrompt } = await load('dsh-system-prompt')
  const readPatch = file => loadOverlayPatches('dsh', join(root, 'dsh', file))[0].insert[0]
  const overlay = readPatch('profile.patch.yml')
  assert.equal(overlay.name, new URL('../lantern-plugin.mjs', import.meta.url).href)
  assert.deepEqual(overlay.config, readPatch('cordis.patch.yml').config)
  const configFor = env => interpolate({ process: { env } }, overlay.config)
  assert.equal(configFor({}).root, null)
  assert.equal(configFor({}).python, null)
  const python = process.env.LANTERN_TEST_PYTHON || process.env.LANTERN_PYTHON ||
    (existsSync(venv) ? venv : 'python')
  const config = configFor({ LANTERN_ROOT: root, LANTERN_PYTHON: python })
  assert.equal(config.root, root)
  assert.equal(config.python, python)
  const ctx = new Context()
  try {
    await ctx.plugin(SystemPrompt)
    await ctx.plugin((await load('dsh-tools')).default)
    await ctx.plugin(await load('dsh-tool-executor-native'))
    await ctx.plugin((await load('dsh-llm')).default)
    await ctx.plugin((await load('dsh-subprocess-local')).default)
    await ctx.plugin(await import(overlay.name), config)
    // The abstract subprocess service suffices for assembly but cannot
    // launch the Python reader. Check the installed provider as well.
    const manifest = await ctx.tools.get('lantern_architecture').execute({ layers: ['foundation'] }, {})
    assert.equal(manifest.manifest.layers[0].key, 'foundation')
    const assembled = await ctx.systemPrompt.assemble()
    assert.equal(assembled.sections.filter(s => s.name === 'tool:lantern').length, 1)
    assert.match(renderPrompt(assembled), /Brainstorm distinct/)
    assert.match(renderPrompt(assembled), /same set of readings still fit opposite conclusions/)
    assert.match(renderPrompt(assembled), /predict different readings/)
    assert.match(renderPrompt(assembled), /causes can coexist/)
    assert.match(renderPrompt(assembled), /Reassess after each verified reading/)
    assert.match(renderPrompt(assembled), /reconsider excluded possibilities/)
    assert.match(renderPrompt(assembled), /drafts until human confirmation/)
    assert.match(renderPrompt(assembled), /A possible route can still fail its conditions/)
    assert.match(renderPrompt(assembled), /Keep conflicts visible/)
    assert.match(renderPrompt(assembled), /A required observation must be checked directly/)
    const project = ctx.tools.get('lantern_project')
    assert.ok(project)
    const only = await ctx.systemPrompt.assemble({
      toolSet: { view: () => new Map([['lantern_project', project]]) },
    })
    assert.match(renderPrompt(only), /Brainstorm distinct/)
    assert.match(renderPrompt(only), /causes can coexist/)
    assert.match(renderPrompt(only), /Reassess after each verified reading/)
    assert.match(renderPrompt(only), /reconsider excluded possibilities/)
    assert.match(renderPrompt(only), /For CLIS/)
    assert.doesNotMatch(renderPrompt(only), /lantern_evidence/)
    const hidden = await ctx.systemPrompt.assemble({ toolSet: { view: () => new Map() } })
    assert.doesNotMatch(renderPrompt(hidden), /For CLIS/)
    assert.doesNotMatch(renderPrompt(hidden), /Brainstorm distinct|lantern_project|causes can coexist|Reassess after each verified reading|reconsider excluded possibilities/)
  } finally {
    await ctx.fiber.dispose()
  }
})

test('replay two host-drafted axis sets over one source without leaking or inventing answers', async () => {
  // Fixtures start at the tool call. This verifies extraction and isolation,
  // not whether a live model would have chosen these questions.
  const registered = []
  const requests = []
  const documents = { log: '批次甲原定周二交付。实际周四交付。退回原因是尺寸偏差。' }
  const excerpts = {
    planned: ['原定周二交付。', '周二'],
    actual: ['实际周四交付。', '周四'],
    reason: ['退回原因是尺寸偏差。', '尺寸偏差'],
  }
  const ctx = {
    tools: { register(tool) { registered.push(tool) } },
    systemPrompt: systemPromptRuntime(),
    subprocess: subprocessRuntime(),
    llm: {
      async *stream(options) {
        const text = options.messages[0].content[0].text
        const req = JSON.parse(text.slice(text.lastIndexOf('\n\n') + 2))
        assert.equal(req.operation, 'observe')
        assert.deepEqual(req.documents, documents)
        assert.doesNotMatch(text, /Brainstorm distinct/)
        requests.push([req.axis, req.question])
        const hit = excerpts[req.axis]
        const answer = hit
          ? { axis: req.axis, status: 'known', source: 'log', quote: hit[0], value: hit[1] }
          : { axis: req.axis, status: 'unknown', source: null, quote: null, value: null }
        yield { type: 'text-delta', text: JSON.stringify(answer) }
        yield { type: 'finish', reason: { kind: 'stop' } }
      },
    },
  }
  apply(ctx, { root, python: 'python' })
  const tool = registered.find(t => t.name === 'lantern_project')
  const exec = { agent: { model: { current: () => ({ provider: 'mock', model: 'current' }) } } }
  async function replay(questions) {
    const axes = Object.entries(questions).map(([key, question]) => ({ key, question }))
    requests.length = 0
    const response = await tool.execute({
      subject: '批次甲', documents, axes, goals: Object.keys(questions),
    }, exec)
    assert.deepEqual(requests.slice().sort(), Object.entries(questions).sort())
    return response.result
  }
  const delivery = await replay({ planned: '原定哪天交付？', actual: '实际哪天交付？' })
  assert.deepEqual(delivery.answers, { planned: '周二', actual: '周四' })
  const quality = await replay({ reason: '记录的退回原因是什么？', reviewed: '复检结论原文是什么？' })
  assert.deepEqual(quality.answers, { reason: '尺寸偏差' })
  assert.deepEqual(quality.missing, ['reviewed'])
})

function hangingSubprocessRuntime(calls) {
  return {
    async resolveExecutable(command) {
      assert.equal(command, 'python')
      return 'python'
    },
    spawn(spec) {
      let release
      const aborted = new Promise((resolve) => { release = resolve })
      spec.signal.addEventListener('abort', release, { once: true })
      return {
        stdin: { write() {}, end() {} },
        stdout: {
          [Symbol.asyncIterator]() {
            return {
              async next() {
                await aborted
                return { done: true, value: undefined }
              },
            }
          },
        },
        done: Promise.resolve({ exitCode: null, signal: 'SIGTERM' }),
        terminate() { calls.push('terminate') },
      }
    },
  }
}

test('registers a DSH tool and routes Lantern observations through the current model', async () => {
  const registered = []
  const promptSections = []
  let modelSelections = 0
  const ctx = {
    tools: { register(definition) { registered.push(definition); return () => {} } },
    systemPrompt: systemPromptRuntime(promptSections),
    subprocess: subprocessRuntime(),
    llm: {
      async *stream(options) {
        const prompt = options.messages[0].content[0].text
        const request = JSON.parse(prompt.slice(prompt.lastIndexOf('\n\n') + 2))
        assert.equal(request.operation, 'observe')
        yield { type: 'text-delta', text: JSON.stringify({
          axis: 'amount', status: 'known', source: 'note',
          quote: 'The amount is 7.', value: '7',
        }) }
        yield { type: 'finish', reason: { kind: 'stop' } }
      },
    },
  }
  apply(ctx, { root, python: 'python' })
  assert.equal(name, 'lantern-projection')
  assert.deepEqual(inject, ['llm', 'tools', 'subprocess', 'systemPrompt'])
  assert.equal(promptSections.length, 1)
  const guidance = promptSections[0].text()
  assert.match(guidance, /lantern_project/)
  // Intervention boundary is measured, not generic: invoke when the next read
  // depends on the previous answer, low-order views tie, or agreement may hide
  // a shared premise; skip single-step well-determined questions.
  assert.match(guidance, /next observation depends on the previous answer/)
  assert.match(guidance, /low-order views all look the same/)
  assert.match(guidance, /Do not invoke Lantern for a single-step/)
  // Cost and non-generalization are stated, not hidden behind "uncertain".
  assert.match(guidance, /false alarm/)
  assert.match(guidance, /never generalize a constructed result/)
  assert.equal(registered.length, 9)
  assert.deepEqual(
    registered.map((definition) => definition.name),
    [
      'lantern_project', 'lantern_architecture', 'lantern_evidence', 'lantern_distill',
      'lantern_axis_quality', 'lantern_relations', 'lantern_conditions',
      'lantern_research', 'lantern_review_operation',
    ],
  )
  // Standard JSON Schema: object root with a top-level required array.
  for (const definition of registered) {
    assert.equal(definition.parameters.type, 'object')
    assert.ok(Array.isArray(definition.parameters.required))
  }
  // AxisSpec.from_dict requires an exact six-key payload. The tool schema must
  // demand all six keys, otherwise an agent following the schema always fails.
  const specSchema = registered
    .find((definition) => definition.name === 'lantern_axis_quality')
    .parameters.properties.specs.items
  assert.deepEqual(specSchema.required, [
    'axis', 'version', 'domains', 'angles', 'applicability', 'evidence_policy',
  ])
  assert.equal(specSchema.additionalProperties, false)
  assert.deepEqual(specSchema.properties.evidence_policy.enum,
    ['source_required', 'source_optional', 'derived_only'])
  const result = await registered[0].execute({
    subject: 'dsh-test',
    goals: ['amount'],
    axes: [{ key: 'amount', question: 'what is the amount' }],
    documents: { note: 'The amount is 7.' },
  }, {
    signal: new AbortController().signal,
    agent: { model: { current: () => {
      modelSelections += 1
      return { provider: 'mock', model: 'mock' }
    } } },
  })
  assert.equal(result.result.status, 'resolved')
  assert.deepEqual(result.result.answers, { amount: '7' })
  assert.deepEqual(result.host_model, { provider: 'mock', model: 'mock' })
  assert.equal(modelSelections, 1)
  const evidenceTool = registered.find(d => d.name === 'lantern_evidence')
  const exec = { signal: new AbortController().signal }
  const indexed = await evidenceTool.execute({ bundles: [result.bundle, result.bundle] }, exec)
  assert.equal(indexed.index.source_count, 1)
  assert.equal(indexed.claims.length, 1)
  assert.equal(indexed.claims[0].status, 'candidate')
  assert.equal(indexed.claims[0].reason, 'source_reported_verified')
  const altered = structuredClone(result.bundle)
  altered.agent.claims[0].value = '42'
  await assert.rejects(() => evidenceTool.execute({ bundles: [altered] }, exec))
  assert.equal(modelSelections, 1)
})

test('local tools list architecture and distill a fact-only session without a model', async () => {
  const registered = []
  const spawned = []
  const ctx = {
    tools: { register(definition) { registered.push(definition); return () => {} } },
    systemPrompt: systemPromptRuntime(),
    subprocess: subprocessRuntime(spawned),
    llm: { async *stream() { throw new Error('local tools must not call the model') } },
  }
  apply(ctx, { root, python: 'python' })
  const exec = { signal: new AbortController().signal }
  const byName = Object.fromEntries(registered.map((definition) => [definition.name, definition]))

  const architecture = await byName.lantern_architecture.execute({ layers: ['kernel'] }, exec)
  assert.equal(architecture.manifest.layers.length, 1)
  assert.equal(architecture.manifest.layers[0].key, 'kernel')
  const architectureAgain = await byName.lantern_architecture.execute({ layers: ['kernel'] }, exec)
  assert.deepEqual(architectureAgain, architecture)
  assert.equal(spawned.length, 1)

  const distilled = await byName.lantern_distill.execute({
    subject: 'release',
    goals: ['status'],
    axes: [{ key: 'status', question: 'what is the status' }],
    facts: { status: 'ready' },
    withhold: ['status'],
  }, exec)
  assert.equal(distilled.status, 'ready')
  assert.deepEqual(distilled.axes, ['status'])
  assert.deepEqual(distilled.replay.answers, { status: 'ready' })
  assert.deepEqual(distilled.without.status.lost, ['status'])

  const evidence = await byName.lantern_evidence.execute({ bundles: [] }, exec)
  assert.equal(evidence.index.evidence_count, 0)
  assert.equal(evidence.index.claim_count, 0)
  await assert.rejects(
    () => byName.lantern_architecture.execute({ layers: 'kernel' }, exec),
    /layers must be a list of layer keys/,
  )
  assert.equal(spawned.length, 4)
})

test('local operations forward the configured distill state directory', async () => {
  const registered = []
  const spawned = []
  const ctx = {
    tools: { register(definition) { registered.push(definition); return () => {} } },
    systemPrompt: systemPromptRuntime(),
    subprocess: subprocessRuntime(spawned),
    llm: { async *stream() { throw new Error('local tools must not call the model') } },
  }
  apply(ctx, {
    root,
    python: 'python',
    stateDir: join(root, '.lantern', 'test-state'),
  })
  await registered.find((definition) => definition.name === 'lantern_architecture')
    .execute({}, { signal: new AbortController().signal })
  assert.equal(spawned.length, 1)
  assert.deepEqual(spawned[0].argv.slice(-2), ['--state-dir', join(root, '.lantern', 'test-state')])
})

test('local and projection tools report Python stderr after the host closes', async () => {
  const registered = []
  const providers = []
  const error = "ModuleNotFoundError: No module named 'lantern'"
  const ctx = {
    tools: { register(tool) { registered.push(tool) } },
    systemPrompt: systemPromptRuntime(),
    subprocess: {
      async resolveExecutable(command) { return command },
      spawn(spec) {
        assert.deepEqual(spec.stdio.stderr, { maxBytes: 64 * 1024 })
        providers.push(spec.argv.at(-1))
        let close
        let settled = false
        const done = new Promise(resolve => {
          close = () => setImmediate(() => {
            settled = true
            resolve({ exitCode: 1, signal: null })
          })
        })
        return {
          stdin: { write() {}, end: close },
          stdout: (async function *() {})(),
          collected: { stderr: {
            readFrom(offset) {
              assert.equal(offset, 0)
              assert.equal(settled, true)
              return { text: 'old output' + 'x'.repeat(5000) + '\n' + error + '\r\n', lossy: false }
            },
          } },
          done,
        }
      },
    },
  }
  apply(ctx, { root, python: 'py', provider: 'mock', model: 'fixture' })
  for (const name of ['lantern_architecture', 'lantern_project']) {
    const tool = registered.find(t => t.name === name)
    await assert.rejects(tool.execute({}, {}), failure => {
      assert.match(failure.message, /exit code 1/)
      assert.match(failure.message, /Python stderr \(truncated\)/)
      assert.doesNotMatch(failure.message, /old output/)
      assert.ok(failure.message.endsWith(error))
      return true
    })
  }
  assert.deepEqual(providers, ['none', 'host'])
})

test('local operations terminate the host when the plugin timeout expires', async () => {
  const registered = []
  const calls = []
  const ctx = {
    tools: { register(definition) { registered.push(definition); return () => {} } },
    systemPrompt: systemPromptRuntime(),
    subprocess: hangingSubprocessRuntime(calls),
    llm: { async *stream() { throw new Error('timeout test must not call the model') } },
  }
  apply(ctx, { python: 'python', root: root, timeoutMs: 5 })
  await assert.rejects(
    () => registered.find((definition) => definition.name === 'lantern_architecture')
      .execute({}, { signal: new AbortController().signal }),
    { name: 'TimeoutError', message: 'Lantern operation timed out after 5ms' },
  )
  assert.deepEqual(calls, ['terminate'])
})

test('extended deterministic tools execute without the model', async () => {
  const registered = []
  const ctx = {
    tools: { register(definition) { registered.push(definition); return () => {} } },
    systemPrompt: systemPromptRuntime(),
    subprocess: subprocessRuntime(),
    llm: { async *stream() { throw new Error('deterministic tools must not call the model') } },
  }
  apply(ctx, { root, python: 'python' })
  const exec = { signal: new AbortController().signal }
  const byName = Object.fromEntries(registered.map((definition) => [definition.name, definition]))

  const quality = await byName.lantern_axis_quality.execute({}, exec)
  assert.deepEqual(quality.eligible, [])

  const relation = await byName.lantern_relations.execute({
    counts: [10, 10, 10, 10],
    errors: [1, 2, 3, 4],
  }, exec)
  assert.equal(relation.cells, 4)
  assert.equal(typeof relation.contrast_fraction, 'string')

  const conditions = await byName.lantern_conditions.execute({
    fit_counts: [10, 10, 10, 10],
    fit_errors: [0, 0, 1, 1],
    objective: 'sign',
    min_support: 1,
  }, exec)
  assert.equal(conditions.mode, 'reduce')
  assert.equal(conditions.reduction.status, 'ready')
  await assert.rejects(() => byName.lantern_conditions.execute({
    objective: 'validated', fit_counts: [10, 10], fit_errors: [1, 2],
    validation_partition: { source: 'b', version: 'v1', fingerprint: 'b1' },
  }, exec), /validation_counts/)
})

test('python resolution falls back from WindowsApps stub to the real launcher', async () => {
  const stub = 'C:\\Users\\lyq\\AppData\\Local\\Microsoft\\WindowsApps\\python.exe'
  const launcher = 'C:\\Users\\lyq\\AppData\\Local\\Programs\\Python\\Launcher\\py.exe'
  const seen = []
  const ctx = {
    subprocess: {
      async resolveExecutable(command) {
        seen.push(command)
        return command === 'python' ? stub : launcher
      },
    },
  }
  assert.equal(await resolveInterpreter(ctx, 'python'), launcher)
  assert.deepEqual(seen, ['python', 'py'])
})

test('python resolution recovers when primary resolution throws not-found', async () => {
  const launcher = 'C:\\Users\\lyq\\AppData\\Local\\Programs\\Python\\Launcher\\py.exe'
  const seen = []
  const ctx = {
    subprocess: {
      async resolveExecutable(command) {
        seen.push(command)
        if (command === 'python') throw new Error('command "python" was not found on PATH')
        return launcher
      },
    },
  }
  assert.equal(await resolveInterpreter(ctx, 'python'), launcher)
  assert.deepEqual(seen, ['python', 'py'])
})

test('python resolution keeps a configured real path untouched', async () => {
  const configured = join(root, '.venv', 'Scripts', 'python.exe')
  const ctx = {
    subprocess: {
      async resolveExecutable(command) {
        assert.equal(command, configured)
        return configured
      },
    },
  }
  assert.equal(await resolveInterpreter(ctx, configured), configured)
})

test('python config names missing fields and prefers profile values over the host environment', () => {
  assert.throws(() => requirePythonConfig({}, {}), /python and root/)
  assert.throws(() => requirePythonConfig({ python: 'py' }, {}), /needs root in/)
  assert.throws(() => requirePythonConfig({ root: '/tmp' }, {}), /needs python in/)
  const env = { LANTERN_ROOT: '/checkout', LANTERN_PYTHON: '/venv/bin/python' }
  assert.deepEqual(requirePythonConfig({ root: null, python: null }, env),
    { python: '/venv/bin/python', root: '/checkout' })
  assert.deepEqual(requirePythonConfig({ python: 'py', root: '/tmp' }, env),
    { python: 'py', root: '/tmp' })
})

test('python resolution reports all candidates failing', async () => {
  const ctx = {
    subprocess: {
      async resolveExecutable() {
        throw new Error('not found')
      },
    },
  }
  await assert.rejects(() => resolveInterpreter(ctx, 'python'), /real Python interpreter/)
})

