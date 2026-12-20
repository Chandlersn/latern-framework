import { strict as assert } from 'node:assert'
import { spawn } from 'node:child_process'
import { test } from 'node:test'
import { name, inject, apply } from '../lantern-plugin.mjs'

function subprocessRuntime() {
  return {
    async resolveExecutable(command) {
      assert.equal(command, 'python')
      return 'D:\\Python312\\python.exe'
    },
    spawn(spec) {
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

test('registers a DSH tool and routes Lantern observations through the current model', async () => {
  const registered = []
  const ctx = {
    tools: { register(definition) { registered.push(definition); return () => {} } },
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
  apply(ctx, { root: 'D:\\探索', python: 'python' })
  assert.equal(name, 'lantern-projection')
  assert.deepEqual(inject, ['llm', 'tools', 'subprocess'])
  assert.equal(registered.length, 1)
  const result = await registered[0].execute({
    subject: 'dsh-test',
    goals: ['amount'],
    axes: [{ key: 'amount', question: 'what is the amount' }],
    documents: { note: 'The amount is 7.' },
  }, {
    signal: new AbortController().signal,
    agent: { model: { current: () => ({ provider: 'mock', model: 'mock' }) } },
  })
  assert.equal(result.result.status, 'resolved')
  assert.deepEqual(result.result.answers, { amount: '7' })
  assert.deepEqual(result.host_model, { provider: 'mock', model: 'mock' })
})

