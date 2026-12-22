import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runTrials } from '../studies/prompt.mjs'
import { trials, benchmark, reviewGrowth } from '../studies/growth.mjs'
export * from '../studies/growth.mjs'

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  runTrials(trials, benchmark, reviewGrowth)
}
