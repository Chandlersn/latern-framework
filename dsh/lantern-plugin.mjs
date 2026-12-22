/**
 * Lantern projection tool for DeepSeek Harness.
 *
 * The host Agent drafts the task's observation axes before calling
 * `lantern_project`. Only the Python host's observe/propose requests go
 * through the model bridge selected by `agent.model.current()`.
 */

import { installGuidance } from './lib/guidance.mjs'
import { TOOLS, OUTPUT } from './lib/tools.mjs'
import { configValue, DEFAULT_TIMEOUT_MS, runHost, runLocalOperation, runProjection } from './lib/bridge.mjs'

export const name = 'lantern-projection'
export const inject = ['llm', 'tools', 'subprocess', 'systemPrompt']

export function apply(ctx, config = {}) {
  const timeoutMs = Number(configValue(config, 'timeoutMs', DEFAULT_TIMEOUT_MS))
  const localOperationCache = new Map()

  installGuidance(ctx)

  async function executeLocal(operation, args, exec) {
    if (operation !== 'architecture') return runLocalOperation(ctx, exec, operation, args, config)
    const key = JSON.stringify(args ?? {})
    if (localOperationCache.has(key)) return localOperationCache.get(key)
    const pending = runLocalOperation(ctx, exec, operation, args, config)
    localOperationCache.set(key, pending)
    try {
      return await pending
    } catch (error) {
      localOperationCache.delete(key)
      throw error
    }
  }

  for (const { operation, description, parameters } of TOOLS) {
    ctx.tools.register({
      name: 'lantern_' + operation,
      description,
      parameters,
      output: OUTPUT,
      timeoutMs,
      async execute(args, exec) {
        if (operation === 'project') return runProjection(ctx, exec, args, config)
        if (operation === 'research') {
          return runHost(ctx, exec, { operation: 'research', provider: 'host', request: args }, config)
        }
        return executeLocal(operation, args, exec)
      },
    })
  }
}
