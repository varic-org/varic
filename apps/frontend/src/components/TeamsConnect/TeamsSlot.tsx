// Teams' row in Integrations › Used by varic: one sentence, one action, and the dialog. Where Teams
// can't be (a personal workspace) the row is drawn back with the reason and no action.
import { useEffect, useState } from 'react'
import { Button } from '@varic/ui'
import { RowLine } from '../../pages/DevToolsPage/IntegrationsTab/RowLine'
import type { ChatScope } from '../../services/agentsTriggerService'
import { ROW_COLOR } from '../ChatConnect/model'
import { rowSummary } from './model'
import { TeamsDialog } from './TeamsDialog'
import { useTeamsStatus } from './useTeams'

/** `section` is the page's `?section=`: `teams` opens the dialog. `solid`: the screen's one fill
 *  is this row's Connect (`soleSolidButton`); Fix always is. */
export function TeamsSlot({ scope, section, solid }: { scope: ChatScope; section?: string; solid: boolean }) {
  const t = useTeamsStatus(scope)
  const deep = section === 'teams'
  const [open, setOpen] = useState(deep)
  useEffect(() => { if (deep) setOpen(true) }, [deep])
  const row = rowSummary(t.status)
  return <>
    <RowLine markId="teams" tone="brand" title="Microsoft Teams" sentence={t.error || (t.status ? row.sentence : '')}
      sentenceColor={t.error ? 'danger.solid' : ROW_COLOR[row.tone]} focused={deep} dimmed={!!t.status && !t.status.available}
      actions={t.status && row.action && <Button size="sm" variant={row.action === 'Fix' || (solid && row.action === 'Connect Teams') ? 'solid' : 'outline'}
        onClick={() => setOpen(true)}>{row.action}</Button>} />
    <TeamsDialog open={open} onClose={() => setOpen(false)} scope={scope} status={t.status} start={deep}
      onChanged={s => { t.setStatus(s); void t.load() }} />
  </>
}
