// Varic's own tools (Slack, GitHub) for claude and codex: a stdio MCP server. Each call goes to VARIC_TOOLS_URL (the turn's
// proxy), and Varic runs it with its own token. Copied into the chat home beside the tool list.
const fs = require('fs')
const path = require('path')
const tools = JSON.parse(fs.readFileSync(path.join(__dirname, 'varic-tools.json'), 'utf8'))
const send = m => process.stdout.write(JSON.stringify({ jsonrpc: '2.0', ...m }) + '\n')

const GIVE_UP_MS = 6600e3 // as the gate hook: a call waiting on the person waits as long as it would

async function call(name, input) {
  try {
    const deadline = Date.now() + GIVE_UP_MS
    const body = { tool: name, input }
    let d
    do { // {wait: id}: the person has not answered yet; ask again
      if (Date.now() > deadline) throw new Error('no answer in time')
      const r = await fetch(process.env.VARIC_TOOLS_URL, {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body), signal: AbortSignal.timeout(300e3),
      })
      d = await r.json()
      body.wait = d.wait
    } while (d.wait)
    return d.error ? { content: [{ type: 'text', text: d.error }], isError: true }
      : { content: [{ type: 'text', text: d.text }, ...(d.images || []).map(image => ({ ...image, type: 'image' }))] }
  } catch (e) {
    return { content: [{ type: 'text', text: `Varic did not answer: ${e.message}` }], isError: true }
  }
}

let buf = ''
process.stdin.on('data', async d => {
  buf += d
  let i
  while ((i = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0, i).trim()
    buf = buf.slice(i + 1)
    if (!line) continue
    const m = JSON.parse(line)
    if (m.id === undefined) continue // a notification
    if (m.method === 'initialize') {
      send({ id: m.id, result: { protocolVersion: m.params?.protocolVersion || '2025-06-18',
        capabilities: { tools: {} }, serverInfo: { name: 'varic', version: '1' } } })
    } else if (m.method === 'tools/list') {
      send({ id: m.id, result: { tools: tools.map(t => ({ name: t.name, description: t.description,
        inputSchema: t.input_schema })) } })
    } else if (m.method === 'tools/call') {
      send({ id: m.id, result: await call(m.params.name, m.params.arguments || {}) })
    } else {
      send({ id: m.id, error: { code: -32601, message: `no method ${m.method}` } })
    }
  }
})
