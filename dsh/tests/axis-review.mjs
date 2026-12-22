import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'
import { reviewFirst, questionSheet } from '../studies/review.mjs'
export * from '../studies/review.mjs'

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2)
  const blank = args[0] === '--questions'
  if (blank) args.shift()
  if (!args.length || args.length > (blank ? 1 : 2)) {
    throw new Error('Usage: axis-review.mjs [--questions] reports.jsonl [labels.json]')
  }
  const read = path => readFileSync(path, 'utf8').trim()
  const runs = read(args[0]).split(/\r?\n/).map(line => JSON.parse(line))
  const sheets = args[1] ? JSON.parse(read(args[1])) : []
  if (args[1] && (!Array.isArray(sheets) || sheets.length !== runs.length)) {
    throw new Error('Expected one sheet per run')
  }
  const rows = blank ? runs.map(questionSheet) : runs.map((r, i) => reviewFirst(r, sheets[i]))
  console.log(JSON.stringify(rows, null, 2))
}
