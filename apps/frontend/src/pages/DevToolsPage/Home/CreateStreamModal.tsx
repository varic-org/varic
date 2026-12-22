import React, { useEffect, useState } from 'react'
import { Box, Flex, Text, Input, Button, Modal, Radio, Select, Skeleton, Switch, toaster } from '@varic/ui'
import { GitBranch, GitMerge, GitPullRequest } from '@varic/ui/icons'
import { TargetBranchSelect } from '../TargetBranchSelect'
import type { IssueTrackerAnswer, Stream } from '../../../services/devtoolsService'
import { devtoolsService } from '../../../services'

// Lowest free integer among existing "Untitled Workstream N" names. The pattern still
// matches the pre-rename "Untitled Stream N" so numbering CONTINUES across the rename —
// otherwise a project that already had one gets a second card numbered 1.
export function nextUntitled(streams: Stream[]): string {
  const used = new Set<number>()
  for (const s of streams) {
    const m = s.name.match(/^Untitled (?:Work)?[Ss]tream (\d+)$/)
    if (m) used.add(parseInt(m[1], 10))
  }
  let n = 1
  while (used.has(n)) n++
  return `Untitled Workstream ${n}`
}

// FB-3: create-stream dialog — name + the (immutable) target branch, chosen once at
// creation. Moved here from the deleted StreamList sidebar; behavior unchanged.
export function CreateStreamModal({
  projectId,
  streams,
  onClose,
  onCreated,
}: {
  projectId: number
  streams: Stream[]
  onClose: () => void
  onCreated: (stream: Stream) => void
}) {
  const [name, setName] = useState('')
  const [branch, setBranch] = useState('')
  const [busy, setBusy] = useState(false)
  // FB-27/FB-30: 'fresh' = varic mints its own branch off the target (the shipped behaviour, and
  // still the default so nothing changes for anyone who ignores this). 'mine' = work on a branch
  // the user already has, delivering by pull request.
  const [mode, setMode] = useState<'fresh' | 'mine'>('fresh')
  const [workBranch, setWorkBranch] = useState('')
  // Optional. Given now, the key can be the branch name; the branch is named at creation.
  const [issueKey, setIssueKey] = useState('')
  // The tracker in effect and what to ask when Varic can't tell; null until it answers (a
  // submit before then creates no ticket). `slow`: still unanswered after 300ms.
  const [answer, setAnswer] = useState<IssueTrackerAnswer | null>(null)
  const [slow, setSlow] = useState(false)
  // Creating a ticket is on by default; switched off, it stays off for this dialog.
  const [optedOut, setOptedOut] = useState(false)
  // The inline question's answer: which tracker (when several) and where its tickets go.
  const [askTracker, setAskTracker] = useState('')
  const [askScope, setAskScope] = useState('')
  const [preview, setPreview] = useState<{ branch: string; error: string | null } | null>(null)
  // Create failure renders INLINE in this modal (R137: no native alerts) — the modal
  // stays open, so the user can fix the input and retry in place.
  const [error, setError] = useState<string | null>(null)
  const attach = mode === 'mine'
  // The server refuses work===target; not offering it is better than explaining it afterwards.
  const sameRef = attach && !!workBranch && workBranch === branch
  const fallbackName = nextUntitled(streams)
  const key = issueKey.trim()
  const tracker = answer?.tracker ?? null
  const required = !!answer?.required
  const ready = !!(tracker?.can_create && tracker.scope)
  const ask = !ready && (!tracker || tracker.can_create) ? answer?.ask ?? null : null
  const picked = ask ? (tracker ? ask.trackers[0] : ask.trackers.find(t => t.id === askTracker)) : undefined
  const answered = !!picked && !!askScope.trim()
  const scopeLabel = picked?.scopes?.find(s => s.value === askScope)?.label ?? askScope.trim()
  const creating = !key && !optedOut && (ready || answered)
  const keyHint = tracker?.scope_label.match(/^[A-Z][A-Z0-9_]+/)?.[0]
  // A ticket about to be created satisfies "required": the note says so only while nothing will.
  const ticketNote = required ? (creating ? '' : '(required)') : '(optional)'

  useEffect(() => {
    let live = true
    const timer = setTimeout(() => { if (live) setSlow(true) }, 300)
    devtoolsService.getIssueTracker(projectId)
      .then(a => { if (live) setAnswer(a ?? { tracker: null }) })
      .catch(() => { if (live) setAnswer({ tracker: null }) })
      .finally(() => clearTimeout(timer))
    return () => { live = false; clearTimeout(timer) }
  }, [projectId])

  // The branch this dialog would mint, from the server's own renderer — and its verdict on
  // the key. Debounced and aborted per keystroke so a stale answer never paints.
  useEffect(() => {
    if (attach) { setPreview(null); return }
    const controller = new AbortController()
    const timer = setTimeout(() => {
      devtoolsService.previewStreamBranch(projectId, name.trim() || fallbackName, key, branch, creating, controller.signal)
        .then(p => setPreview({ branch: p.branch, error: null }))
        .catch((e: { response?: { status?: number; data?: { detail?: string } } }) => {
          if (controller.signal.aborted) return
          setPreview(e?.response?.status === 422 ? { branch: '', error: e.response.data?.detail ?? null } : null)
        })
    }, 250)
    return () => { clearTimeout(timer); controller.abort() }
  }, [projectId, name, key, branch, attach, fallbackName, creating])
  const keyError = key ? preview?.error ?? null : null

  // The inline answer is saved for the workspace first (a 409: someone set it meanwhile — the
  // stored pair is used). It never blocks the workstream: anything else creates it without one.
  const withAnswer = (): Promise<boolean> => {
    if (!picked || !(ask && !key && !optedOut)) return Promise.resolve(creating)
    const without = () => { toaster.create({ description: 'Created without a ticket.', type: 'info' }); return false }
    if (!answered) return Promise.resolve(askTracker ? without() : false)
    return devtoolsService.fillIssueTracker(projectId, picked.id, askScope.trim())
      .then(() => true)
      .catch((e: { response?: { status?: number } }) => e?.response?.status === 409
        ? devtoolsService.getIssueTracker(projectId).then(a => !!(a?.tracker?.can_create && a.tracker.scope)).catch(() => false)
        : false)
      .then(ok => ok || without())
  }

  const needsTicket = required && !key && !creating
  const submit = () => {
    if (busy || (attach && !workBranch) || sameRef || keyError || needsTicket) return
    setBusy(true)
    setError(null)
    withAnswer()
      .then(create => devtoolsService.createStream(
        name.trim() || fallbackName, projectId, branch || undefined,
        attach ? workBranch : undefined, key || undefined, create, true,
      ))
      .then(s => {
        if (s.notice) toaster.create({ description: s.notice, type: 'info' })
        onCreated(s)
      })
      .catch((e: { response?: { data?: { detail?: string } } }) =>
        setError(e?.response?.data?.detail ?? 'Could not create the workstream'))
      .finally(() => setBusy(false))
  }

  const help = keyError ?? (required && !key && !creating ? 'Required: link a ticket or create one.' : null)
  const onScope = (v: string) => { setAskScope(v); setOptedOut(false) }
  const ticketRow = key ? null
    : !answer ? (slow ? <Skeleton h="12px" w="200px" borderRadius="sm" aria-hidden="true" /> : null)
      : ready ? (
        <Switch checked={!optedOut} onChange={(on: boolean) => setOptedOut(!on)}>
          <Text as="span" textStyle="bodySmall" color="fg.muted">
            Create a {tracker!.noun} in <Text as="span" color="fg.default" fontFamily="mono">{tracker!.scope_label}</Text>
          </Text>
        </Switch>
      ) : ask ? (
        <Flex align="center" gap="8px">
          <Text textStyle="bodySmall" color="fg.muted" flexShrink={0}>{tracker ? `Create a ${tracker.noun} in` : 'Ticket in'}</Text>
          {!tracker && (
            <Select size="sm" minW="120px" maxW="180px" aria-label="Ticket tracker" value={askTracker}
              onChange={e => { setAskTracker(e.target.value); setAskScope('') }}>
              <option value="" disabled>Tracker</option>
              {ask.trackers.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
            </Select>
          )}
          {picked && (picked.scopes
            ? (
              <Select size="sm" minW="120px" maxW="180px" aria-label={picked.scope_label} value={askScope}
                onChange={e => onScope(e.target.value)}>
                <option value="" disabled>Project</option>
                {picked.scopes.map(s => <option key={s.value} value={s.value}>{s.label} — {s.name}</option>)}
              </Select>
            ) : (
              <Input size="sm" w="120px" fontFamily="mono" spellCheck={false} autoComplete="off"
                aria-label={picked.scope_label} placeholder={picked.scope_label} value={askScope}
                onChange={(e: React.ChangeEvent<HTMLInputElement>) => onScope(e.target.value)}
                onKeyDown={(e: React.KeyboardEvent) => { if (e.key === 'Enter') submit() }} />
            ))}
          <Box flex="1" />
          <Switch w="auto" checked={creating} disabled={!answered} onChange={(on: boolean) => setOptedOut(!on)}
            aria-label={answered ? `Create a ${picked!.noun} in ${scopeLabel}` : 'Create a ticket'} />
        </Flex>
      ) : null

  return (
    <Modal open onOpenChange={(o: boolean) => { if (!o && !busy) onClose() }} size="sm" aria-label="New workstream">
      <Modal.Body>
        <Text fontSize="15px" fontWeight={700} color="fg.default" mb="12px">New workstream</Text>
        <Text fontSize="10px" fontWeight={700} letterSpacing="0.06em" color="fg.muted" mb="4px">NAME</Text>
        <Input
          name="workstream-name"
          type="text"
          aria-label="Workstream name"
          // The suggestion is a placeholder, not a value: a prefilled value lost its select-all
          // to the user's click into the focused field, and typing appended to it.
          placeholder={nextUntitled(streams)}
          value={name}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => setName(e.target.value)}
          onKeyDown={(e: React.KeyboardEvent) => { if (e.key === 'Enter') submit() }}
          autoFocus
          fontSize="13px"
          mb="14px"
        />
        <Text fontSize="10px" fontWeight={700} letterSpacing="0.06em" color="fg.muted" mb="4px" aria-hidden="true">
          TICKET{ticketNote && <> <Text as="span" fontWeight={500} letterSpacing="normal">{ticketNote}</Text></>}
        </Text>
        <Input
          name="workstream-issue"
          aria-label={ticketNote ? `Ticket ${ticketNote}` : 'Ticket'}
          type="text"
          placeholder={`${keyHint ?? 'PROJ'}-123`}
          value={issueKey}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => setIssueKey(e.target.value)}
          onKeyDown={(e: React.KeyboardEvent) => { if (e.key === 'Enter') submit() }}
          aria-invalid={!!keyError}
          aria-describedby="workstream-issue-help"
          fontFamily="mono"
          fontSize="13px"
        />
        <Text id="workstream-issue-help" role="status" fontSize="12px" mt={help ? '4px' : 0}
          color={keyError ? 'danger.solid' : 'fg.muted'}>
          {help}
        </Text>
        <Box mt="8px" mb="14px" minH="24px" aria-live="polite" aria-busy={!answer && slow}>
          {ticketRow}
        </Box>
        <Text fontSize="10px" fontWeight={700} letterSpacing="0.06em" color="fg.muted" mb="6px">BRANCH</Text>
        <Flex direction="column" gap="6px" mb="12px">
          <Radio
            name="stream-branch-mode" checked={!attach} onChange={() => setMode('fresh')}
            label={
              <Box>
                <Text fontSize="13px" color="fg.default">Start fresh</Text>
                <Text fontSize="11px" color="fg.muted" lineHeight="1.45">
                  varic works on its own branch and ships back into the branch below.
                </Text>
              </Box>
            }
          />
          <Radio
            name="stream-branch-mode" checked={attach} onChange={() => setMode('mine')}
            label={
              <Box>
                <Text fontSize="13px" color="fg.default">Use a branch I already have</Text>
                <Text fontSize="11px" color="fg.muted" lineHeight="1.45">
                  varic commits onto your branch, and opens a pull request when you ship.
                </Text>
              </Box>
            }
          />
        </Flex>

        {attach && (
          <Box mb="12px">
            <TargetBranchSelect
              projectId={projectId} value={workBranch} onChange={setWorkBranch}
              label="YOUR BRANCH" seed="none" exclude={branch ? [branch] : undefined}
              icon={<GitBranch size={14} />}
            />
          </Box>
        )}

        <TargetBranchSelect
          projectId={projectId} value={branch} onChange={setBranch}
          label={attach ? 'OPENS A PULL REQUEST INTO' : 'SHIPS INTO'}
          exclude={attach && workBranch ? [workBranch] : undefined}
          icon={attach ? <GitPullRequest size={14} /> : <GitMerge size={14} />}
        />
        <Text fontSize="11px" color="fg.muted" mt="6px" lineHeight="1.5">
          {attach
            ? 'Chosen now — a workstream’s branches can’t be changed later.'
            : 'The workstream ships into this branch. It’s chosen now and can’t be changed later.'}
        </Text>
        {!attach && preview?.branch && (
          <Text fontSize="12px" color="fg.muted" mt="8px" lineHeight="1.5">
            Branch will be{' '}
            <Text as="span" fontFamily="mono" color="fg.default" wordBreak="break-all">{preview.branch}</Text>
          </Text>
        )}

        {attach && workBranch && !sameRef && (
          <Text fontSize="11px" color="fg.muted" mt="8px" lineHeight="1.5">
            varic reads the last commit on {workBranch}. Uncommitted changes aren&rsquo;t included —
            commit them first if varic needs them. Your history is never rewritten.
          </Text>
        )}
        {sameRef && (
          <Text fontSize="11px" color="danger.solid" mt="8px" lineHeight="1.5" aria-live="polite">
            A workstream can&rsquo;t work on {workBranch} and open a pull request into {workBranch}.
            Pick a different target.
          </Text>
        )}

        {error && (
          <Box
            role="alert"
            bg="danger.subtle"
            borderLeft="3px solid"
            borderLeftColor="danger.solid"
            borderRadius="8px"
            px="12px"
            py="10px"
            mt="14px"
          >
            <Text fontSize="13px" color="fg.default" lineHeight="1.55">{error}</Text>
          </Box>
        )}

        <Flex justify="flex-end" gap="8px" mt="18px">
          <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={submit} disabled={busy || (attach && !workBranch) || sameRef || !!keyError || needsTicket}>
            {busy ? 'Creating…' : 'Create workstream'}
          </Button>
        </Flex>
      </Modal.Body>
    </Modal>
  )
}
