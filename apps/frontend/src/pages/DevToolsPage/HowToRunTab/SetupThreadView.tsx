import { Box, Code, Flex, Text, VaricLoader } from '@varic/ui'
import { Lock } from '@varic/ui/icons'
import { AnswerMarkdown } from '../ChatTab/AnswerMarkdown'
import { AnswersFoldBack } from '../ChatTab/AnswersFoldBack'
import { QuestionsBlock } from '../ChatTab/QuestionsBlock'
import { dashes } from '../ChatTab/questionChoices'
import { TurnTrace } from '../ChatTab/TurnTrace'
import { ActivityAge } from './ActivityAge'
import { SetupPlanCard, SetupStepFailedCard, SetupSuccessCard, SetupVerifyBand } from './SetupCards'
import {
  planRows, runHeaderLabel, runTraceSteps, scanHeaderLabel, scanPhaseLine, scanTraceSteps,
  stepLabel, stoppedLine, successMeta, restingOnSuccess,
} from './setupCopy'
import {
  QUEUED_NOTE, STEP_FAILED_CAPTION, attemptFailedStep, pausedLine, secretSavedLine, serves, threadSegments,
} from './setupConversation'
import {
  CLOSED_ASK, CLOSED_ASK_STOPPED, PARTIAL_TITLE, partialBody, partlyUp, stopCaption, stopDetail, stopTitle,
} from './setupAutonomyCopy'
import { recordOffer, threadVisible } from './setupThread'
import { stoppingNote } from './unwatchedCopy'
import type { ReactNode } from 'react'
import type { FoldBackRow } from '../ChatTab/messages'
import type { ComposedAnswer } from '../ChatTab/QuestionsBlock'
import type { Question } from '../ChatTab/helpers'
import type { Message, ThreadState } from './setupThread'

// The conversation, in the Chat tab's grammar: the person's messages as bubbles, setup's
// narration as boxless prose, its commands as collapsed traces in between — in the order they
// happened — then what it is asking and what came of it. Nothing here starts or stops a run:
// the dock's composer and its one Stop are the only controls, so no card carries a Retry.
//
// Column width is NOT set here. The scroller in index.tsx owns the 820px column, because
// the jump-to-latest button's `ml="auto"` has to push against the same box the text is
// measured in.

/** Assistant prose: boxless, no avatar, no bubble — MessageBubble's assistant role. */
function Says({ children }: { children: ReactNode }) {
  return (
    <Text textStyle="bodySmall" color="fg.default" lineHeight="1.6" fontSize="14px" mb="24px" whiteSpace="pre-wrap">
      {children}
    </Text>
  )
}

/** MessageBubble's user role: a quiet neutral fill, the definition carried by a faint accent edge. */
function YouSaid({ text, queued }: { text: string; queued?: boolean }) {
  return (
    <Box mb="24px">
      <Box bg="bg.hover" borderRadius="12px" px="13px" py="9px" border="1px solid"
        borderColor="color-mix(in srgb, var(--color-accent) 28%, transparent)">
        <Text textStyle="body" color="fg.default" lineHeight="1.6" whiteSpace="pre-wrap" wordBreak="break-word">
          {text}
        </Text>
      </Box>
      {queued && <Text role="status" fontSize="12px" color="fg.muted" mt="4px">{QUEUED_NOTE}</Text>}
    </Box>
  )
}

/** A value saved as a project secret. Only the NAME is ever drawn. */
function SecretChip({ name, isLocal }: { name: string; isLocal: boolean }) {
  return (
    <Box mt="-16px" mb="24px">
      <Flex as="span" display="inline-flex" align="center" gap="6px" bg="bg.subtle" borderRadius="9999px"
        px="10px" py="3px" aria-label={`${name} saved, value hidden`}>
        <Box as="span" display="inline-flex" color="fg.muted" aria-hidden="true"><Lock size={12} /></Box>
        <Code textStyle="codeSmall" bg="transparent" p="0" color="fg.default">{name} = ••••</Code>
      </Flex>
      <Text fontSize="12px" color="fg.muted" mt="4px">{secretSavedLine(isLocal)}</Text>
    </Box>
  )
}

/** One run of the conversation in order. Consecutive answers fold back together where they
 *  were given; the LATEST verdict marker is where the result card sits, so what was said after
 *  it — and any question now open — reads below it, never above a stale "done". */
function Talk({ messages, isLocal, result, latest }: {
  messages: Message[]; isLocal: boolean; result?: ReactNode; latest?: Message
}) {
  const out: ReactNode[] = []
  let answers: FoldBackRow[] = []
  const flush = (key: string) => {
    if (answers.length) out.push(<AnswersFoldBack key={key} rows={answers} />)
    answers = []
  }
  messages.forEach((m, i) => {
    if (m.kind === 'answer') {
      answers.push({ key: m.key ?? String(i), question: m.text, answer: m.answer ?? '', skipped: !m.answer })
      return
    }
    flush(`a${i}`)
    if (m.kind === 'you') out.push(<YouSaid key={i} text={m.text} queued={m.queued} />)
    else if (m.kind === 'secret') out.push(<SecretChip key={i} name={m.text} isLocal={isLocal} />)
    else if (m.kind === 'verdict') { if (m === latest) out.push(<Box key={i}>{result}</Box>) }
    // Chat's own renderer: the agent writes markdown, and `**Results:**` must not paint raw.
    else out.push(<Box key={i} mb="24px"><AnswerMarkdown>{dashes(m.text)}</AnswerMarkdown></Box>)
  })
  flush('a-end')
  return <>{out}</>
}

export interface ThreadHandlers {
  onAnswer: (questions: Question[], answers: ComposedAnswer[]) => void
  /** The dock composer's text: a picked "Something else" answers with it. */
  composer: { draft: string; clear: () => void }
  onCopyLog: () => void
  onRecord: () => void
}

export function SetupThreadView({
  thread, questions, streaming, elapsedS, lastActivityAt, isLocal, recorded, stopping, sandboxed, result, h, doing = '',
}: {
  thread: ThreadState
  questions: Question[]
  streaming: boolean
  elapsedS: number
  lastActivityAt: number | null
  isLocal: boolean
  recorded: boolean
  /** Stop was taken and the run has not ended yet: say so, not that it has stopped. */
  stopping: boolean
  /** The run is in a thrown-away sandbox (a box), which changes what a stop leaves behind. */
  sandboxed: boolean
  /** What setup came to (`SetupResult`): drawn where the latest verdict landed, else last. */
  result?: ReactNode
  h: ThreadHandlers
  /** What the run is doing before its first row, from the live status (a runtime install). */
  doing?: string
}) {
  if (!threadVisible(thread)) return <>{result}</>
  // Only the latest marker draws the card; older ones are history the card has moved past.
  const lastVerdict = thread.messages.map(m => m.kind).lastIndexOf('verdict')

  const scanRows = scanTraceSteps(thread)
  const runRows = runTraceSteps(thread, thread.recipe ?? null)
  const plan = thread.recipe || thread.plan.length ? planRows(thread) : []
  // `thread.stored` as well as `recorded`: where the RUN writes its own row, the status
  // re-read is a beat behind the frame, and a press in that beat wrote it a second time.
  const offer = recordOffer(thread, recorded || thread.stored, !isLocal)
  // Waiting on the person is not failing: no failure or verdict card under an open question.
  const asking = questions.length > 0
  const failedStep = attemptFailedStep(thread, asking)

  // The steps all passed and the app still is not answering. That is a VERDICT, not an
  // emergency — role="status", never role="alert", and no Record anywhere near it.
  const ranButDead = !asking && !!thread.report && thread.report.end_passed === false
    && thread.report.steps.length > 0
    && thread.report.steps.every(s => s.state === 'ok' || s.state === 'skipped')
  // A run that ran NO command is not "the steps ran": nothing was tried at all.
  const ranNothing = !asking && !!thread.report && thread.report.steps.length === 0 && !thread.verified
    && !thread.blockedBy && thread.rejected.length === 0

  const scanning = thread.phase === 'scanning' || thread.phase === 'planning'
  const scanLabel = scanHeaderLabel(thread, elapsedS)
  const running = thread.phase === 'running' && streaming
  const segments = threadSegments(thread.messages, runRows.length)
  const lastRows = segments.map(s => s.kind).lastIndexOf('rows')

  const scan = (
    <>
      {scanning && scanRows.length === 0 && (
        <Flex direction="column" align="center" gap="10px" py="40px">
          <Box color="fg.muted"><VaricLoader height={40} durationS={1.8} variant="mono"
            label="Setting up how to run" /></Box>
          <Text fontSize="13px" color="fg.muted">{scanPhaseLine(thread, doing)}</Text>
        </Flex>
      )}
      {scanRows.length > 0 && (
        <Box mb="24px">
          <TurnTrace
            events={scanRows}
            phase={scanning ? 'streaming' : 'done'}
            headerLabel={scanLabel || undefined}
            liveFooter={scanning && streaming ? <ActivityAge since={lastActivityAt} /> : undefined}
          />
        </Box>
      )}
    </>
  )

  return (
    <Box w="100%">
      {segments[0]?.kind !== 'talk' && scan}
      {segments.map((seg, i) => seg.kind === 'talk' ? (
        <Box key={i}>
          <Talk messages={seg.messages} isLocal={isLocal} result={result} latest={thread.messages[lastVerdict]} />
          {i === 0 && scan}
        </Box>
      ) : (
        <Box key={i} mb="24px">
          <TurnTrace
            events={runRows.slice(seg.from, seg.to)}
            phase={i === lastRows && running ? 'streaming' : i === lastRows && thread.phase === 'failed' ? 'error' : 'done'}
            headerLabel={i === lastRows ? runHeaderLabel(thread, elapsedS) : undefined}
            liveFooter={i === lastRows && running ? <ActivityAge since={lastActivityAt} /> : undefined}
          />
        </Box>
      ))}

      {plan.length > 0 && <SetupPlanCard rows={plan} isLocal={isLocal} />}

      {questions.length > 0 && (
        // Answered in place: the run that asked carries on with the answer.
        <QuestionsBlock questions={questions} otherViaComposer={h.composer}
          onSubmit={answers => h.onAnswer(questions, answers)} />
      )}
      {/* Withdrawn when the run finished before anyone answered: nothing waits on them now. */}
      {!asking && thread.closedAsks > 0 && (
        <QuestionsBlock questions={[]} closed={thread.stopped ? CLOSED_ASK_STOPPED : CLOSED_ASK} onSubmit={() => {}} />
      )}

      {/* Varic's own account of a run it stopped at a limit (R439): not the agent's words. */}
      {thread.stopReport && !asking && (
        <SetupStepFailedCard
          title={stopTitle(thread.stopReport)}
          detail={dashes(stopDetail(thread.stopReport))}
          actions={[{ label: 'Copy the details', onClick: h.onCopyLog }]}
          caption={stopCaption(thread.stopReport)}
        />
      )}

      {/* Up, but not all of it: a part never ran, or only its login page was reached. */}
      {thread.partial && !asking && !thread.stopReport && partlyUp(thread.whyPartial) && (
        <SetupVerifyBand title={PARTIAL_TITLE} body={dashes(partialBody(thread.whyPartial))} actions={[]} />
      )}

      {/* Only once the run ended on it: a refusal it is still correcting is part of the work. */}
      {thread.rejected.length > 0 && thread.phase === 'failed' && (
        <SetupStepFailedCard
          title="varic wouldn’t accept what the AI proposed"
          detail={thread.rejected.join('\n')}
          actions={[{ label: 'Copy the details', onClick: h.onCopyLog }]}
          caption="The plan was refused, not patched up — a plan nobody reviewed is not a plan."
        />
      )}

      {thread.gaveUp && !asking && !thread.stopReport && <SetupStepFailedCard title="The AI stopped trying" detail={dashes(thread.gaveUp)} />}

      {thread.stopped && (stopping || stoppedLine(thread, sandboxed)) && <Says>{stopping ? stoppingNote(undefined, sandboxed) : stoppedLine(thread, sandboxed)}</Says>}
      {thread.phase === 'paused' && !restingOnSuccess(thread) && <Says>{pausedLine(isLocal)}</Says>}

      {/* A LIMIT, NOT AN ERROR: the sandbox reaches a fixed list of hosts, so the next run is
          refused the same way. What moves it is sending the details to whoever runs the
          deployment. Not beside a runbook: the card says it there. */}
      {thread.blockedBy && !thread.runbook && !thread.stopReport && (
        <SetupVerifyBand
          title="Varic couldn’t finish this here"
          body={dashes(thread.blockedBy)}
          actions={[{ label: 'Copy the details', onClick: h.onCopyLog }]}
        />
      )}

      {thread.error && !asking && <SetupStepFailedCard title="Setup didn’t finish" detail={dashes(thread.error)} />}

      {failedStep && (
        <SetupStepFailedCard
          title={`${stepLabel(thread.recipe ?? null, failedStep.id)} didn’t finish`}
          detail={failedStep.reason || failedStep.output || ''}
          caption={STEP_FAILED_CAPTION}
        />
      )}

      {ranButDead && (
        <SetupVerifyBand
          title="The steps ran — but the app isn’t answering"
          body={thread.report?.why_not_verified
            || 'Nothing was saved — varic only records a setup it has seen work.'}
          note={thread.report?.end_details.filter(d => !d.passed).map(d => d.detail).join('\n')}
          actions={[]}
        />
      )}

      {ranNothing && (
        <SetupVerifyBand
          title="The AI finished without running a single command"
          body="Nothing was tried this time, so there is nothing to check and nothing was saved."
          actions={[]}
        />
      )}

      {lastVerdict === -1 && result}

      {/* A runbook carries its own verdict (SetupRunbookCard); this is the replay's. */}
      {thread.verified && !asking && !thread.runbook && (thread.report || thread.recipe) && (
        <SetupSuccessCard
          title={isLocal ? (serves(thread) ? 'It’s running' : 'Its checks pass') : 'It completed'}
          meta={successMeta(thread.report, thread.recipe ?? null)}
          action={offer.offered ? { label: offer.label, onClick: h.onRecord } : undefined}
          replacedBy={offer.sentence}
        />
      )}
    </Box>
  )
}
