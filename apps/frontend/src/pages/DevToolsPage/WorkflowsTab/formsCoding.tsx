// The Create ticket node's form. A plain FUNCTION returning a FRAGMENT of `sec`
// blocks — NOT a component — so they are siblings inside the Inspector's form box.

import { Box } from '../../../design-system'
import { Input, Textarea } from '@varic/ui'
import { typeNote } from './inspectorMeta'
import type { InspectorCtx } from './inspectorCtx'
import { ISSUE_FIELDS } from './inspectorState'

function createIssueForm({ lref, flabel, help, sec, pal, dirtify, setDirty, step, refs, name, setName, issueCfg, setIssueCfg }: InspectorCtx) {
  const set = (k: string) => (v: string) => setIssueCfg(c => ({ ...c, [k]: v }))
  return (
    <>
      <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
      {ISSUE_FIELDS.map(([k, label, placeholder]) => (
        <Box key={k} {...sec}>
          {lref(label, refs, t => { set(k)((issueCfg[k] ?? '') + t); setDirty(true) })}
          {k === 'body'
            ? <Textarea value={issueCfg[k] ?? ''} onChange={e => dirtify(set(k))(e.target.value)} rows={4} w="100%" placeholder={placeholder} />
            : <Input value={issueCfg[k] ?? ''} onChange={e => dirtify(set(k))(e.target.value)} w="100%" placeholder={placeholder} />}
        </Box>
      ))}
      <Box {...sec}>
        {help(<>Creates the ticket in the workspace’s tracker without asking — workspaces turn that off in Settings › Branches & PRs. Publishes <b>key</b> and <b>url</b>; a later step reads them as <b>{'{{ ' + step.id + '.key }}'}</b>. Never searches, never changes a status.</>)}
      </Box>
      <Box {...sec}>{typeNote(pal, step.type)}</Box>
    </>
  )
}

export { createIssueForm }
