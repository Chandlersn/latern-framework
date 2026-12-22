import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { live, tasks } from '../studies/prompt.mjs'
export * from '../studies/prompt.mjs'

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2)
  if (args.length === 0) {
    console.log(JSON.stringify(tasks, null, 2))
  } else if (args.length === 1 && args[0] === '--live') {
    for (const id of Object.keys(tasks)) {
      const row = live(id, tasks[id])
      console.log(JSON.stringify(row))
      if (row.status !== 'review') process.exitCode = 1
      if (row.status === 'incomplete') break
    }
  } else {
    throw new Error('Expected no arguments to preview or --live to run the four DSH sessions')
  }
}
