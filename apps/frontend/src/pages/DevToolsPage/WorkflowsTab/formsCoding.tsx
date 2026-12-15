// The coding node's form: objective, notes, harness, delivery and the on-failure
// choice. A plain FUNCTION returning the tree the single-file inspector built inline
// — NOT a component — so React reconciles it exactly as before. It returns a FRAGMENT
// of `sec` blocks so they are siblings inside the Inspector's fieldset.

import { Box, Flex, Text } from '../../../design-system'
import { Input, Select, Textarea } from '@varic/ui'
import { MONO } from './workflowCanvas'
import { isBoundBase } from './workflowRunInputs'
import { typeNote } from './inspectorMeta'
import type { InspectorCtx } from './inspectorCtx'
import { ISSUE_FIELDS } from './inspectorState'

function launchRunForm({
  flabel, lref, help, sec, pal, dirtify, setDirty, step, refs, name, setName, objective,
  setObjective, notes, setNotes, issueKey, setIssueKey, harnessId, setHarnessId, harnesses, deliveryMode,
  setDeliveryMode, deliveryBase, setDeliveryBase, branches, defaultBranch, onFailure,
  setOnFailure,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            <Box {...sec}>
              {lref('Objective', refs, t => { setObjective(o => o + t); setDirty(true) })}
              <Textarea value={objective} onChange={e => dirtify(setObjective)(e.target.value)} rows={4} w="100%"
                placeholder="What should the coding agent build/fix? Leave blank to use the previous step's output." />
              {help('Becomes the ticket the coding agent implements. Blank = the previous step\'s text (e.g. an LLM summary).')}
            </Box>
            <Box {...sec}>
              {lref('Notes', refs, t => { setNotes(o => o + t); setDirty(true) })}
              <Textarea value={notes} onChange={e => dirtify(setNotes)(e.target.value)} rows={3} w="100%"
                placeholder="Context / constraints (optional) — e.g. touch only app/health.py, add a test, no new deps." />
              {help('Extra context appended to the objective. Bindable from an upstream step.')}
            </Box>
            <Box {...sec}>
              {lref('Issue', refs, t => { setIssueKey(t); setDirty(true) })}
              <Input value={issueKey} onChange={e => dirtify(setIssueKey)(e.target.value)} w="100%"
                fontFamily={MONO} placeholder="PROJ-123, or {{ file.key }} from a Create ticket step" />
              {help('Optional. The ticket this work implements: its key names the branch and the pull request, which is commented on the ticket once it opens.')}
            </Box>
            <Box {...sec}>
              {flabel('Harness')}
              <Select value={harnessId} w="100%" onChange={e => dirtify(setHarnessId)(e.target.value)}>
                <option value="">Project default</option>
                {harnesses.map(h => (
                  <option key={h.id} value={h.id}>{h.name}{h.description ? ` — ${h.description.length > 60 ? `${h.description.slice(0, 60)}…` : h.description}` : ''}</option>
                ))}
                {/* a saved id no longer in the list (deleted custom) stays visible — the run will fail honestly */}
                {harnessId && !harnesses.some(h => h.id === harnessId) && <option value={harnessId}>{harnessId} (missing)</option>}
              </Select>
              {help('Which model bundle runs this coding step — the cost dial. Overrides the project harness for this node only.')}
            </Box>
            <Box {...sec}>
              {lref('Delivery', refs, t => { setDeliveryBase(t); setDirty(true) })}
              <Text fontSize="12px" color={pal.muted2} mt="-2px" mb="9px">Chosen here — overrides the project default.</Text>
              {(['pr', 'branch'] as const).map(m => {
                const sel = deliveryMode === m
                const amber = pal.typeStyle.launch_run?.text ?? pal.accent
                // branch mode with a {{ }} base = the fix-workflow shape — present it as
                // its own named variant (wording only; the mechanism is unchanged).
                const fixInPlace = m === 'branch' && isBoundBase(deliveryBase)
                return (
                  <Box key={m} onClick={() => dirtify(setDeliveryMode)(m)} cursor="pointer" mb="8px" p="11px 12px"
                    borderRadius="9px" border={`1px solid ${sel ? amber : pal.border}`} bg={sel ? pal.tint('launch_run') : 'transparent'}>
                    <Flex align="flex-start" gap="9px">
                      <Box w="14px" h="14px" mt="2px" borderRadius="50%" flexShrink={0}
                        border={`2px solid ${sel ? amber : pal.muted}`} boxShadow={sel ? `inset 0 0 0 3px ${amber}` : undefined} />
                      <Box>
                        <Text fontSize="13px" fontWeight={700} color={pal.text}>
                          {m === 'pr' ? 'Open a PR' : fixInPlace ? 'Fix in place (same PR)' : 'New branch from…'}</Text>
                        <Text fontSize="12px" lineHeight="1.45" color={pal.muted2}>
                          {m === 'pr' ? 'Pushes a work branch and opens a PR into the base you pick.'
                            : fixInPlace ? 'Builds on a staging branch; lands on the PR after your approval.'
                            : 'Commits a fresh branch off the base — no PR.'}</Text>
                      </Box>
                    </Flex>
                    {sel && (deliveryBase.trimStart().startsWith('{{') ? (
                      // bound base: the {{ token }} resolves at run time (e.g. the fetched PR head)
                      <Box mt="9px" onClick={e => e.stopPropagation()}>
                        <Input value={deliveryBase} onChange={e => dirtify(setDeliveryBase)(e.target.value)}
                          w="100%" fontFamily={MONO} fontSize="12px" />
                        <Flex align="center" justify="space-between" mt="5px" gap="8px">
                          <Text fontSize="12px" color={pal.muted2}>Resolved at run time from the earlier step.</Text>
                          <Box as="button" fontSize="10px" fontWeight={700} color={pal.accent} bg="none" border="none"
                            cursor="pointer" px="0" flexShrink={0}
                            onClick={() => dirtify(setDeliveryBase)('')}>use branch list</Box>
                        </Flex>
                      </Box>
                    ) : (
                      <Select mt="9px" value={deliveryBase} w="100%" onClick={e => e.stopPropagation()}
                        onChange={e => dirtify(setDeliveryBase)(e.target.value)}>
                        <option value="">{defaultBranch ? `${defaultBranch} (default)` : 'default branch'}</option>
                        {branches.filter(b => b !== defaultBranch).map(b => <option key={b} value={b}>{b}</option>)}
                      </Select>
                    ))}
                  </Box>
                )
              })}
            </Box>
            <Box {...sec}>
              {flabel('On failure')}
              <Text fontSize="12px" color={pal.muted2} mt="-2px" mb="9px">What happens if this node fails.</Text>
              {(['stop', 'continue'] as const).map(m => {
                const sel = onFailure === m
                const amber = pal.typeStyle.launch_run?.text ?? pal.accent
                return (
                  <Box key={m} onClick={() => dirtify(setOnFailure)(m)} cursor="pointer" mb="8px" p="11px 12px"
                    borderRadius="9px" border={`1px solid ${sel ? amber : pal.border}`} bg={sel ? pal.tint('launch_run') : 'transparent'}>
                    <Flex align="flex-start" gap="9px">
                      <Box w="14px" h="14px" mt="2px" borderRadius="50%" flexShrink={0}
                        border={`2px solid ${sel ? amber : pal.muted}`} boxShadow={sel ? `inset 0 0 0 3px ${amber}` : undefined} />
                      <Box>
                        {m === 'stop' ? (
                          <>
                            <Text fontSize="13px" fontWeight={700} color={pal.text}>Stop the workflow<Text as="span" fontSize="10.5px" fontWeight={700} ml="8px" color={pal.dangerText}>run marked Failed</Text></Text>
                            <Text fontSize="12px" lineHeight="1.45" color={pal.muted2}>The run halts here and is marked Failed with this node&apos;s reason. Nodes after it don&apos;t run. Default.</Text>
                          </>
                        ) : (
                          <>
                            <Text fontSize="13px" fontWeight={700} color={pal.text}>Continue on failure path<Text as="span" fontSize="10.5px" fontWeight={700} ml="8px" color={pal.warnText}>run marked Handled</Text></Text>
                            <Text fontSize="12px" lineHeight="1.45" color={pal.muted2}>Adds a ✗ output to this node — route it to a notify / fallback step. The run completes but is marked Handled, never Succeeded.</Text>
                          </>
                        )}
                      </Box>
                    </Flex>
                  </Box>
                )
              })}
              <Box mt="9px" p="9px 12px" borderRadius="7px" border={`1px dashed ${pal.warnBorder}`} bg={pal.warnBg} fontSize="11.5px" color={pal.muted2} lineHeight="1.55">
                Either way: <Text as="span" fontWeight={700} color={pal.warnText}>a failed node can never look green.</Text> The run turns amber at best — the failure stays visible in the list, the history dots, and the run header.
              </Box>
              {onFailure === 'continue' && (
                <Box mt="14px">
                  {flabel('Failure outputs · bindable on the ✗ path')}
                  <Flex wrap="wrap" gap="6px">
                    {['error.kind', 'error.message', 'error.node', 'error.ticket_id'].map(t => (
                      <Box key={t} px="10px" py="4px" borderRadius="999px" fontSize="11px" fontWeight={600} fontFamily={MONO}
                        border={`1px solid ${pal.dangerBorder}`} color={pal.dangerText}>{t}</Box>
                    ))}
                  </Flex>
                </Box>
              )}
            </Box>
            <Box {...sec}>{typeNote(pal, step.type)}</Box>
          </>
  )
}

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
        {help(<>Creates the ticket in the workspace’s tracker without asking — workspaces turn that off in Settings › Branches & PRs. Publishes <b>key</b> and <b>url</b>; bind a Coding agent’s Ticket to <b>{'{{ ' + step.id + '.key }}'}</b>. Never searches, never changes a status.</>)}
      </Box>
      <Box {...sec}>{typeNote(pal, step.type)}</Box>
    </>
  )
}

export { createIssueForm, launchRunForm }
