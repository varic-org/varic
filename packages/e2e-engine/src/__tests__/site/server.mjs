import { createServer } from 'node:http'
import { writeFileSync, mkdirSync } from 'node:fs'
import { join } from 'node:path'

if (process.env.SITE_BOOT_FAIL) {
  console.error('cannot boot: port taken')
  process.exit(1)
}
const out = process.env.E2E_OUT
mkdirSync(out, { recursive: true })
const server = createServer((req, res) => {
  if (req.url === '/api/model') {
    res.writeHead(200, { 'Content-Type': 'application/json' })
    return res.end(JSON.stringify({ url: process.env.E2E_MODEL_URL, worker: process.env.E2E_WORKER }))
  }
  res.writeHead(200, { 'Content-Type': 'text/html' })
  res.end('<!doctype html><title>Site</title><h1>Hello site</h1><button>Go</button>')
  if (process.env.SITE_DIE_AFTER_FIRST) setTimeout(() => process.exit(5), 20)
})
server.listen(0, '127.0.0.1', () => {
  const state = join(out, 'state.json')
  writeFileSync(state, JSON.stringify({ greeting: 'hi', pid: process.pid }))
  console.log(`READY http://127.0.0.1:${server.address().port} ${state}`)
})
process.on('SIGTERM', () => process.exit(0))
process.stdin.on('end', () => process.exit(0)).resume()
