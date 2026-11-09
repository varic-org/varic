// The tool gate for Pi (an extension): asks the host before a tool runs; a block carries the
// reason the model reads. Copied into each chat home and loaded with `-e`.
export default function (pi: any) {
  pi.on('tool_call', async (event: any) => {
    let d: any = { decision: 'deny', reason: 'The approval service did not answer.' }
    try {
      const body: any = { tool: event.toolName, input: event.input }
      do {
        const r = await fetch(process.env.VARIC_GATE_URL as string, {
          method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
        })
        d = await r.json()
        body.id = d.id
      } while (d.decision === 'wait')
    } catch { /* fail closed */ }
    return d.decision === 'allow' ? undefined : { block: true, reason: d.reason || 'Blocked by a rule.' }
  })
}
