// Slack's row in Integrations › Used by varic: one sentence, one action, and the dialog.
import { useEffect, useState } from 'react'
import { Button } from '@varic/ui'
import { RowLine } from '../../pages/DevToolsPage/IntegrationsTab/RowLine'
import type { SlackScope } from '../../services/agentsTriggerService'
import { rowSummary } from './model'
import { SlackDialog } from './SlackDialog'
import { useSlackKinds } from './useSlack'

const COLOR = { muted: 'fg.muted', ok: 'success.solid', bad: 'danger.solid' } as const

/** `section` is the page's `?section=`: `slack` or `slack-computer` opens the dialog. */
/** `solid`: the screen's one fill is this row's Connect (`soleSolidButton`); Fix always is. */
export function SlackSlot({ scope, section, solid }: { scope: SlackScope; section?: string; solid: boolean }) {
  const k = useSlackKinds(scope)
  const deep = section === 'slack' || section === 'slack-computer'
  const [open, setOpen] = useState(deep)
  useEffect(() => { if (deep) setOpen(true) }, [deep])
  const known = k.shown.map(x => ({ kind: x.kind, status: k.statusOf(x.kind) }))
    .flatMap(x => (x.status === 'unread' ? [] : [{ kind: x.kind, status: x.status }]))
  const row = rowSummary(known)
  return <>
    <RowLine markId="slack" tone={row.tone === 'muted' ? 'muted' : 'brand'} title="Slack" sentence={k.error || row.sentence}
      sentenceColor={k.error ? 'danger.solid' : COLOR[row.tone]} focused={deep}
      actions={<Button size="sm" variant={row.action === 'Fix' || (solid && row.action === 'Connect Slack') ? 'solid' : 'outline'} onClick={() => setOpen(true)}>{row.action}</Button>} />
    <SlackDialog open={open} onClose={() => setOpen(false)} scope={scope} shown={k.shown} note={k.note}
      status={k.status} other={k.other} onChanged={s => { k.setStatus(s); void k.load() }}
      start={section === 'slack-computer' ? 'computer' : section === 'slack' ? 'cloud' : null} />
  </>
}
