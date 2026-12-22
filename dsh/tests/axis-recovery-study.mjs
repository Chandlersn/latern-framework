import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runTrials } from '../studies/prompt.mjs'
import { reference, review, trials } from '../studies/devices.mjs'

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  runTrials(trials, reference, review, { capture: true })
}
