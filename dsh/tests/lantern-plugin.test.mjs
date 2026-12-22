import { strict as assert } from 'node:assert'
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { name, inject, apply } from '../lantern-plugin.mjs'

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
  assert.equal(registered.length, 8)
  assert.deepEqual(
    registered.map((definition) => definition.name),
    [
      'lantern_project', 'lantern_architecture', 'lantern_evidence', 'lantern_distill',
      'lantern_axis_quality', 'lantern_relations', 'lantern_conditions',
      'lantern_review_operation',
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

test('local operations terminate the host when the plugin timeout expires', async () => {
  const registered = []
  const calls = []
  const ctx = {
    tools: { register(definition) { registered.push(definition); return () => {} } },
    systemPrompt: systemPromptRuntime(),
    subprocess: hangingSubprocessRuntime(calls),
    llm: { async *stream() { throw new Error('timeout test must not call the model') } },
  }
  apply(ctx, { python: 'python', timeoutMs: 5 })
  await assert.rejects(
    () => registered.find((definition) => definition.name === 'lantern_architecture')
      .execute({}, { signal: new AbortController().signal }),
    /Lantern host closed before returning a response/,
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

