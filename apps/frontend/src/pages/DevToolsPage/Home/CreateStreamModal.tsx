import React, { useState } from 'react'
import { Box, Flex, Text, Input, Button, Modal, Radio } from '@varic/ui'
import { GitBranch, GitMerge, GitPullRequest } from '@varic/ui/icons'
import { TargetBranchSelect } from '../TargetBranchSelect'
import type { Stream } from '../../../services/devtoolsService'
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
  // Create failure renders INLINE in this modal (R137: no native alerts) — the modal
  // stays open, so the user can fix the input and retry in place.
  const [error, setError] = useState<string | null>(null)
  const attach = mode === 'mine'
  // The server refuses work===target; not offering it is better than explaining it afterwards.
  const sameRef = attach && !!workBranch && workBranch === branch

  const submit = () => {
    if (busy || (attach && !workBranch) || sameRef) return
    setBusy(true)
    setError(null)
    devtoolsService.createStream(
      name.trim() || nextUntitled(streams), projectId, branch || undefined,
      attach ? workBranch : undefined,
    )
      .then(s => onCreated(s))
      .catch((e: { response?: { data?: { detail?: string } } }) =>
        setError(e?.response?.data?.detail ?? 'Could not create the workstream'))
      .finally(() => setBusy(false))
  }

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
          <Button onClick={submit} disabled={busy || (attach && !workBranch) || sameRef}>
            {busy ? 'Creating…' : 'Create workstream'}
          </Button>
        </Flex>
      </Modal.Body>
    </Modal>
  )
}
