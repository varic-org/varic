import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Box, Button, Flex, Heading, Skeleton, StatusBadge, Text, toaster } from '@varic/ui'
import { ArrowDown } from '@varic/ui/icons'
import { devtoolsService } from '../../../services'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import { extractError } from '../../../utils/apiError'
import { EarlierSetupCard, QueuedCard } from './SetupCards'
import { SetupAutonomyControl } from './SetupAutonomyControl'
import { SetupModelControl } from './SetupModelControl'
import { modelLocked, newerLive, setupModelGate, showsLive } from './setupLive'
import { SetupDock } from './SetupDock'
import { useConnectProvider } from '../../../components/ConnectProvider'
import { SetupModeChooser } from './SetupModeChooser'
import { SetupResult } from './SetupResult'
import { RecheckModal, RemoveModal } from './SetupModals'
import { SetupThreadView } from './SetupThreadView'
import { SetupRunbookCard } from './SetupRunbookCard'
import { removalTargets, unsupportedReason } from './setupCopy'
import { isFixedUserHost } from '../../../utils/runnerStatus'
import {
  NOTHING_YET, TELL_YOU, TRY_IT, answerPlan, composerPlaceholder, earlierLine, pageBlank, pendingQuestions,
  questionsOpened, resultKind, resumeKey, statusBadge, turnActive,
} from './setupConversation'
import { lastAttemptLine } from './unwatchedCopy'
import { useSetupGates } from './useSetupGates'
import { useSetupRun } from './useSetupRun'
import { useSetupStatus } from './useSetupStatus'
import { useStickToBottom } from '../ChatTab/lifecycle'
import { threadVisible } from './setupThread'
import type { ComposedAnswer } from '../ChatTab/QuestionsBlock'
import type { Question } from '../ChatTab/helpers'
import type { ModelGate } from '../Onboarding/onboardingState'

// "How to run this project" — setup as ONE conversation with the person, on both planes.
//
// First time only, a chooser: Try it yourself, or I'll tell you how (nothing runs until the
// first send). After that there is one composer, always live — a message to a running setup is
// read before its next step, never a restart — and one Stop, in the dock. Questions are answered
// in place and the same run carries on. A reload rebuilds the whole thread from the server's
// transcript, pending questions and a pause included.
//
// THE GEOMETRY IS CHAT'S: a fixed header, a transcript that takes every remaining pixel, and a
// docked composer — the composer is the last child of a full-height column whose transcript
// carries flex="1". The loading state uses the same three bands so nothing jumps.

export default function HowToRunTab({ projectId, isLocal, needsModel: projectGate = null, onChooseAI }: {
  projectId: number
  isLocal: boolean
  /** This local project's AI is not ready: no run is offered, and the dock fixes it in place —
   *  the shared connect dialog (its own server included), or where the AI is chosen. */
  needsModel?: ModelGate | null
  onChooseAI: () => void
}) {
  // A provider connected here changes what setup's model picker may offer: the status re-reads.
  const connect = useConnectProvider({ projectId, onConnected: () => refreshRef.current() })
  const [recheckOpen, setRecheckOpen] = useState(false)
  const [removeOpen, setRemoveOpen] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [removedJustNow, setRemovedJustNow] = useState(false)
  const [repoPath, setRepoPath] = useState('')
  const [shouldAutoScroll, setShouldAutoScroll] = useState(true)
  const [chosen, setChosen] = useState('')
  const [focusKey, setFocusKey] = useState(0)
  const [draft, setDraft] = useState('')
  const threadRef = useRef<HTMLDivElement>(null)
  const endRef = useRef<HTMLDivElement>(null)
  const openedRef = useRef(false)
  // A message delivered to a run this tab has no stream for shows up on the next status read.
  const refreshRef = useRef(() => {})
  const run = useSetupRun(projectId, useCallback(() => refreshRef.current(), []))
  const { status, loading, recorded, setRecorded, serverRun, stopping, stopServerRun, now, load, refresh } =
    useSetupStatus(projectId, run.streaming)
  refreshRef.current = refresh

  const t = run.thread
  const followed = useMemo(() => [...t.steps, ...t.messages, ...t.asks], [t.steps, t.messages, t.asks])
  const { scrollToBottom, handleMessagesScroll, rePin } = useStickToBottom({
    messagesContainerRef: threadRef,
    setShouldAutoScroll,
    displayMessages: followed,
    loading: run.streaming,
    streamingProgress: run.lastActivityAt ?? 0,
  })

  // Re-read after a run ENDS, whatever it concluded: the provenance and the top bar's dot both
  // come from the status. And after a press the server QUEUED (no box yet).
  useEffect(() => {
    if (t.phase === 'done' || t.phase === 'failed' || t.phase === 'paused') load()
  }, [t.phase, load])

  useEffect(() => { if (run.queuedAt) load() }, [run.queuedAt, load])

  // THE THREAD FROM THE SERVER when this tab has none of its own — a reload, a new window — and
  // on every poll of a run it has no stream for. A thread this tab streamed is richer than the
  // transcript (the scan, the full verdict), so it is never overwritten by one.
  // And ONCE MORE when a run this tab only followed by the poll ends (paused, stopped): the
  // status that says so is the last one the poll reads, and without it the tab kept "Setting up".
  const followedRef = useRef(false)
  useEffect(() => {
    if (!status || run.streaming || t.phase === 'awaiting-brief') return
    if (serverRun || run.lost || followedRef.current || !threadVisible(t)) run.seed(status)
    followedRef.current = serverRun
  }, [status])

  // "Stop, do X instead": once the stop has landed, the run what was sent meanwhile opens.
  const resumedRef = useRef('')
  const resume = resumeKey(status, { streaming: run.streaming, stopping })
  useEffect(() => {
    if (!resume || resumedRef.current === resume) return
    resumedRef.current = resume
    run.resume()
  }, [resume])

  // The removal sheet names the worktree by PATH, read from the project — never assembled.
  useEffect(() => {
    let cancelled = false
    devtoolsService.getProject(projectId)
      .then(p => { if (!cancelled) setRepoPath((p as { repo_path?: string }).repo_path ?? '') })
      .catch(() => {})
    return () => { cancelled = true }
  }, [projectId])

  // The thread opening is the one moment the page moves on its own; after that the pin decides.
  useEffect(() => {
    if (t.phase === 'idle') { openedRef.current = false; return }
    if (openedRef.current) return
    openedRef.current = true
    endRef.current?.scrollIntoView()
  }, [t.phase])

  const recipe = status?.recipe ?? null
  const questions: Question[] = useMemo(() => pendingQuestions(t, recipe, isLocal), [t, recipe, isLocal])
  // A question that opens is brought into view even when the person had scrolled away: the
  // badge says "Waiting for your answer", so the question it means must be on screen.
  // Only the FIRST one: a later ask scrolling the page moves the card under the cursor.
  const askCount = useRef(0)
  useEffect(() => {
    if (questionsOpened(askCount.current, questions.length)) { rePin(); scrollToBottom() }
    askCount.current = questions.length
  }, [questions.length])
  const gates = useSetupGates({ status, thread: t, recipe, streaming: run.streaming, serverRun }, stopServerRun, run.letGo)
  const live = gates.running
  // What the run is doing right now (R733), and whether setup's model may change (R732): with
  // a pick, what blocks setup is the pick's credential, not the project's AI.
  const liveStatus = newerLive(run.live, status?.live_status)
  const runState = liveStatus?.state ?? status?.state ?? ''
  const needsModel = setupModelGate(status?.setup_model, projectGate)

  const onAnswer = useCallback((qs: Question[], given: ComposedAnswer[]) => {
    rePin()
    const plan = answerPlan(t, qs, given)
    const send = () => {
      for (const a of plan.answers) run.answer(a.id, a.value)
      // A replay's consent: the step ids a fresh capture may run.
      if (plan.approve.length && !live) run.capture(plan.approve)
    }
    // A secret goes to the project's environment — where the ask said it would land — BEFORE
    // the answer tells setup it is there. The value never rides the capture body.
    if (!Object.keys(plan.secrets).length) { send(); return }
    devtoolsService.updateAppEnv(projectId, plan.secrets)
      .then(() => send())
      .catch(e => toaster.create({ description: extractError(e), type: 'error' }))
  }, [projectId, run, rePin, t, live])

  // Typed text answers the question that is open, when it is a question; otherwise it is a
  // message. Either way it goes to the run, never around it.
  const openQuestion = t.asks.find(a => a.id && a.kind === 'question')
  const onSend = useCallback((text: string) => {
    rePin()
    if (openQuestion?.id) run.answer(openQuestion.id, text)
    else run.send(text)
  }, [rePin, run, openQuestion])

  const copyLog = useCallback(() => {
    navigator.clipboard?.writeText(JSON.stringify(t.report ?? t.steps, null, 2)).catch(() => {})
  }, [t])

  const record = useCallback(() => {
    if (!t.recipe) return
    setupApi.record(projectId, t.recipe)
      .then(() => { setRecorded(true); load() })
      .catch(e => toaster.create({ description: extractError(e), type: 'error' }))
  }, [projectId, t.recipe, setRecorded, load])

  const forget = useCallback(() => {
    setRemoving(true)
    setupApi.forget(projectId)
      .then(() => { setRemovedJustNow(true); setRemoveOpen(false); setRecorded(false); load() })
      .catch(e => toaster.create({ description: extractError(e), type: 'error' }))
      .finally(() => setRemoving(false))
  }, [projectId, setRecorded, load])

  const capture = useCallback((approve: string[]) => { rePin(); run.capture(approve) }, [rePin, run])
  const replay = useCallback(() => { rePin(); run.replay() }, [rePin, run])
  const tryIt = useCallback(() => { setChosen(TRY_IT); capture([]) }, [capture])
  const tellYou = useCallback(() => {
    setChosen(TELL_YOU); run.brief(); setFocusKey(k => k + 1)
    setupApi.chooseTell(projectId).catch(() => {})
  }, [run, projectId])

  // The server remembers "I'll tell you how", so a reload goes straight back to the brief.
  useEffect(() => { if (gates.awaitingBrief) { setChosen(TELL_YOU); run.brief() } }, [gates.awaitingBrief])

  const unsupported = unsupportedReason(status)
  const neverVerified = !recipe || recipe.verified.status !== 'ok'
  const working = turnActive(t, live)
  const badge = statusBadge(t, live)
  const lastAttempt = !threadVisible(t) && !gates.chooser && !live ? lastAttemptLine(status?.last_attempt, now) : ''
  const kind = resultKind(t, status, recipe)
  const earlier = kind === 'earlier' && !threadVisible(t) && status ? earlierLine(status) : ''
  const blank = pageBlank({
    chooser: gates.chooser, chosen, lastAttempt, queued: gates.queued, threadVisible: threadVisible(t), result: kind,
  })

  const result = (
    <SetupResult
      projectId={projectId}
      status={status}
      thread={t}
      working={working}
      live={live}
      isLocal={isLocal}
      recipe={recipe}
      noTranscript={gates.noTranscript}
      removedJustNow={removedJustNow}
      onRecorded={() => { setRecorded(true); load() }}
      onReplay={replay}
      // Never opens on a recipe nothing has verified: there is nothing to replace yet.
      onRecheck={() => (neverVerified ? capture([]) : setRecheckOpen(true))}
      onRemove={isLocal && !removedJustNow ? () => setRemoveOpen(true) : undefined}
      onSetUpAgain={() => { setRemovedJustNow(false); capture([]) }}
    />
  )

  const header = (
    <Box flexShrink={0} px="28px" pt="20px" pb="12px">
      <Flex align="center" gap="12px">
        <Heading level={2}>How to run this project</Heading>
        <Box flex="1" />
        <Box aria-live="polite">{badge && <StatusBadge label={badge.label} tone={badge.tone} />}</Box>
      </Flex>
    </Box>
  )

  const dock = (<>
    <SetupDock
      thread={t}
      status={status}
      recipe={recipe}
      loading={loading}
      running={live}
      elapsedS={run.elapsedS}
      canStop={gates.canStop}
      stopping={stopping}
      chooser={gates.chooser}
      placeholder={composerPlaceholder(t, { live, questionOpen: Boolean(openQuestion), knows: Boolean(recipe || status?.runbook), stopping })}
      draft={draft}
      onDraft={setDraft}
      focusKey={focusKey}
      needsModel={needsModel}
      onConnectModel={() => (needsModel?.harness ? onChooseAI()
        : void (needsModel?.server ? connect.connect('endpoint') : connect.connectAny()))}
      onSend={onSend}
      onCapture={() => capture([])}
      onReplay={replay}
      onStop={gates.stop}
      live={liveStatus}
      toolbar={<Flex align="center" gap="8px">
        <SetupAutonomyControl projectId={projectId} isLocal={isLocal} value={status?.autonomy} loading={loading} />
        <SetupModelControl projectId={projectId} block={status?.setup_model} connect={connect}
          locked={modelLocked({ live, state: runState, stopping })} nextRun={live && runState === 'done'} />
      </Flex>}
    />
    {connect.dialog}
  </>)

  if (loading && !status) {
    return (
      <Flex direction="column" h="100%" minH={0}>
        {header}
        <Box flex="1" minH={0} px="28px" pb="20px">
          <Flex direction="column" gap="10px" maxW="820px" mx="auto" aria-busy="true">
            {['60%', '90%', '40%'].map(w => <Skeleton key={w} width={w} height="14px" />)}
          </Flex>
        </Box>
        {dock}
      </Flex>
    )
  }

  if (unsupported) {
    return (
      <Flex direction="column" h="100%" minH={0}>
        {header}
        <Box flex="1" minH={0} overflowY="auto" px="28px" pb="20px">
          {/* THE DEPLOYMENT IS WHAT IS OFF, and the body is the server's own sentence, naming
              who can switch it on. A runbook recorded earlier is still drawn. */}
          <Box maxW="640px" border="1px solid" borderColor="border.default" borderRadius="8px"
            p="18px 20px" bg="bg.subtle" mb="20px">
            <Text textStyle="body" fontWeight={600} color="fg.default" mb="6px">
              {isFixedUserHost()
                ? 'Setup is not available on this computer yet'
                : 'Setup is switched off on this deployment'}
            </Text>
            <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6">{unsupported}</Text>
          </Box>
          {status?.runbook && (
            <Box maxW="820px">
              <SetupRunbookCard
                runbook={status.runbook}
                appUrl={status.app_url}
                partial={status.partial}
                invented={status.invented}
                savedPath={status.runbook_path}
                healthy={status.healthy}
                staleCommit={status.stale_commit}
                fromClone={status.recorded_here === false}
              />
            </Box>
          )}
        </Box>
      </Flex>
    )
  }

  return (
    <Flex direction="column" h="100%" minH={0}>
      {header}

      <Box ref={threadRef} role="log" aria-label="Setup transcript"
        flex="1" minH={0} overflowY="auto" px="28px" pb="20px"
        position="relative" onScroll={handleMessagesScroll} tabIndex={-1}>
        <Box maxW="820px" mx="auto" minH="100%">
          {gates.queued && <QueuedCard reason={status?.queued_reason ?? ''} />}

          {earlier && <EarlierSetupCard verdict={earlier} />}
          {gates.chooser && <SetupModeChooser isLocal={isLocal} needsModel={needsModel?.line ?? ''} onTry={tryIt} onTell={tellYou} />}
          {chosen && !gates.chooser && <Text textStyle="bodySmall" color="fg.muted" mb="24px">You chose: {chosen}</Text>}
          {blank && <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6" mb="24px">{NOTHING_YET}</Text>}

          {lastAttempt && <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6" mb="24px">{lastAttempt}</Text>}

          {run.lost && serverRun && <Text role="status" textStyle="bodySmall" color="fg.muted" mb="12px">Reconnecting…</Text>}

          {gates.showThread ? <SetupThreadView
            thread={t}
            questions={questions}
            streaming={run.streaming}
            elapsedS={run.elapsedS}
            lastActivityAt={run.lastActivityAt}
            isLocal={isLocal}
            recorded={recorded}
            stopping={stopping}
            sandboxed={Boolean(status?.sandboxed)}
            doing={showsLive(liveStatus) ? liveStatus.command ?? '' : ''}
            result={result}
            h={{ onAnswer, composer: { draft, clear: () => setDraft('') }, onCopyLog: copyLog, onRecord: record }}
          /> : result}

          <div ref={endRef} />

          {!shouldAutoScroll && (
            <Button
              variant="plain"
              onClick={() => { rePin(); scrollToBottom() }}
              position="sticky"
              bottom="12px"
              display="flex"
              alignItems="center"
              justifyContent="center"
              w="28px"
              h="28px"
              borderRadius="50%"
              border="1px solid"
              borderColor="border.default"
              bg="bg.surface"
              color="accent.solid"
              ml="auto"
              boxShadow="0 2px 8px rgba(0,0,0,0.16)"
              flexShrink={0}
              title="Scroll to bottom"
              aria-label="Scroll to bottom"
            >
              <ArrowDown size={14} />
            </Button>
          )}
        </Box>
      </Box>

      {dock}

      {recipe && (
        <RecheckModal
          open={recheckOpen}
          onClose={() => setRecheckOpen(false)}
          onConfirm={() => { setRecheckOpen(false); capture([]) }}
          recipe={recipe}
          busy={run.streaming}
        />
      )}
      <RemoveModal
        open={removeOpen}
        onClose={() => setRemoveOpen(false)}
        onConfirm={forget}
        targets={removalTargets(t.report, repoPath)}
        busy={removing}
      />
    </Flex>
  )
}
