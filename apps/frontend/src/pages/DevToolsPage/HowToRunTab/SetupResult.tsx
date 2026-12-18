import { useCallback, useState } from 'react'
import { toaster } from '@varic/ui'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import { extractError } from '../../../utils/apiError'
import { SetupRecipeCard } from './SetupRecipeCard'
import { SetupRunbookCard } from './SetupRunbookCard'
import { saveRefusal, savedAs, verdictLine } from './setupConversation'
import { SAVED_WITH_PROJECT, keptInApp, savingResult } from './setupCopy'
import type { SetupRecipe, SetupStatus } from '../../../services/devtoolsService/setupTypes'
import type { ThreadState } from './setupThread'

// What setup came to: the runbook this run produced, else the one saved on disk, else a v1
// recipe. Left index.tsx at the 500-line ceiling along the page's own seam — the transcript
// above is the conversation, this is its result.
//
// NOT while the run is working. A document claiming how the project runs, shown while that
// is being tested, states as settled the very thing in question — and it sits last, so it
// would scroll the live run out of view. A conversation that is waiting or done has a result
// even though its stream is still open.

const WHY_PARTIAL = 'Some values had to be made up when this was set up, so parts of it were never tested.'

export function SetupResult({
  projectId, status, thread, working, live, isLocal, recipe, noTranscript, removedJustNow,
  onRecorded, onReplay, onRecheck, onRemove, onSetUpAgain,
}: {
  projectId: number
  status: SetupStatus | null
  thread: ThreadState
  /** The run is doing something right now (not waiting on the person, not done). */
  working: boolean
  /** The session that produced the verdict is still open, so what it started still runs. */
  live: boolean
  isLocal: boolean
  recipe: SetupRecipe | null
  noTranscript: boolean
  removedJustNow: boolean
  onRecorded: () => void
  onReplay: () => void
  onRecheck: () => void
  onRemove?: () => void
  onSetUpAgain: () => void
}) {
  const [runbookPath, setRunbookPath] = useState('')
  const [commitPaths, setCommitPaths] = useState<string[]>([])
  const [saving, setSaving] = useState(false)

  const save = useCallback(() => {
    setSaving(true)
    setupApi.recordRunbook(projectId, {
      runbook: thread.runbook,
      app_url: thread.appUrl,
      end_check: thread.endCheck,
      invented: thread.invented,
      verified: thread.verified,
      partial: thread.partial,
      commands: thread.commands,
    })
      .then(r => { setRunbookPath(r.path); setCommitPaths(r.commit_paths ?? []); onRecorded() })
      .catch(e => toaster.create({ description: extractError(e), type: 'error' }))
      .finally(() => setSaving(false))
  }, [projectId, thread, onRecorded])

  if (working) return null
  const verdict = verdictLine(thread, isLocal, live)

  if (thread.runbook) {
    // The run wrote its own row (`stored`), or there is no checkout for a file to live in:
    // the offer would be a second write, so a sentence takes the slot.
    const kept = keptInApp(thread.runbook, status)
    const selfSaved = noTranscript || thread.stored || Boolean(kept)
    // Saved from an earlier mount of this page: the file on disk is this very runbook.
    const onDisk = runbookPath ? null : savedAs(thread.runbook, status)
    // Offered only when both planes would take it; otherwise the reason stands in its place.
    const refusal = selfSaved || onDisk ? '' : saveRefusal(thread)
    return (
      <SetupRunbookCard
        runbook={thread.runbook}
        appUrl={thread.appUrl}
        partial={thread.partial}
        whyPartial={thread.whyPartial}
        invented={thread.invented}
        weakCheck={thread.weakCheck}
        blockedBy={thread.blockedBy}
        verdict={verdict}
        onRecord={selfSaved || refusal || onDisk ? undefined : save}
        savedLabel={selfSaved ? kept || SAVED_WITH_PROJECT : refusal || undefined}
        savedPath={onDisk?.path}
        healthy={onDisk?.healthy}
        // A worker's run saves its own result: the button waits for that, not a press.
        recording={saving || (!isLocal && savingResult(thread))}
        recordedPath={runbookPath}
        commitPaths={commitPaths}
      />
    )
  }

  if (status?.runbook) {
    // Read fresh from disk on every status, so a person's own edits are what they see.
    return (
      <SetupRunbookCard
        runbook={status.runbook}
        appUrl={status.app_url}
        partial={status.partial}
        whyPartial={status.partial ? WHY_PARTIAL : ''}
        invented={status.invented}
        verdict={verdict}
        savedPath={status.runbook_path}
        savedLabel={keptInApp(status.runbook, status) || undefined}
        healthy={status.healthy}
        staleCommit={status.stale_commit}
        fromClone={status.recorded_here === false}
      />
    )
  }

  if (!recipe) return null
  return (
    <SetupRecipeCard
      recipe={recipe}
      isLocal={isLocal}
      removedJustNow={removedJustNow}
      actions={removedJustNow
        ? [{ label: 'Set up again', onClick: onSetUpAgain }]
        : [{ label: 'Start it up', onClick: onReplay }, { label: 'Re-check (uses AI)', onClick: onRecheck }]}
      onRemove={onRemove}
      staleNote={thread.phase === 'failed'
        ? 'The check just now did not pass. This is the recipe on file, not a statement that the project is working.'
        : ''}
    />
  )
}
