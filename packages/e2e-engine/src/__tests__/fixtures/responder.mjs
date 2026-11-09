import { createInterface } from 'node:readline'

let n = 0
createInterface({ input: process.stdin }).on('line', (line) => {
  const req = JSON.parse(line)
  const prompt = String(req.body.messages?.at(-1)?.content ?? '')
  n += 1
  if (prompt.includes('weather')) console.log(JSON.stringify({ tool_calls: [{ name: 'get_weather', arguments: { city: 'Pune' } }], text: '' }))
  else if (prompt.includes('echo')) console.log(JSON.stringify({ reply: `${req.wire} #${n}: ${prompt}` }))
  else console.log('null')
})
