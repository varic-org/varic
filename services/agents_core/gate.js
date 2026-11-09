// The tool gate for claude and codex (a PreToolUse hook): asks the host before a tool runs.
// Silence lets it run; a deny prints the reason the model reads. Codex's own approval request
// (PermissionRequest) gets the gate's answer too. Copied into each chat home.
// Any failure denies, and it answers before the hook's 7200 s timeout: a hook that crashes or
// times out lets the tool run (PreToolUse) or lets codex's own reviewer decide (PermissionRequest).
const GIVE_UP_MS = 6600e3
let raw = ''
process.stdin.on('data', d => { raw += d }).on('end', async () => {
  const deadline = Date.now() + GIVE_UP_MS
  let event = (/"hook_event_name"\s*:\s*"(\w+)"/.exec(raw) || [])[1] || 'PreToolUse'
  let d
  try {
    const e = JSON.parse(raw)
    event = e.hook_event_name || 'PreToolUse'
    const body = { tool: e.tool_name, input: e.tool_input, event }
    do {
      if (Date.now() > deadline) throw new Error('no answer in time')
      const r = await fetch(process.env.VARIC_GATE_URL, {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
        signal: AbortSignal.timeout(300e3),
      })
      d = await r.json()
      body.id = d.id
    } while (d.decision === 'wait')
  } catch {
    d = { decision: 'deny', reason: 'The approval service did not answer.' }
  }
  const allow = d.decision === 'allow'
  const reason = d.reason || 'Blocked by a rule.'
  if (event === 'PermissionRequest') {
    const decision = allow ? { behavior: 'allow' } : { behavior: 'deny', message: reason }
    process.stdout.write(JSON.stringify({ hookSpecificOutput: { hookEventName: event, decision } }))
    return
  }
  if (allow) return
  process.stdout.write(JSON.stringify({ hookSpecificOutput: {
    hookEventName: 'PreToolUse', permissionDecision: 'deny', permissionDecisionReason: reason,
  } }))
})
