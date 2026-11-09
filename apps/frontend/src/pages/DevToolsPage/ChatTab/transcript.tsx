// The transcript ladder: one element per reconciled message.
//
// A plain FUNCTION returning the very array the single-file version built inline —
// NOT a component. The transcript holds live streaming state (a TurnTrace instance
// must survive the streaming -> done flip untouched), so a new boundary here would
// be a behaviour change; a function keeps React's reconciliation identical.
//
// index.tsx still wraps the call in the same useMemo, with the same dependency
// array, so the memo invalidates exactly when it did before.

import React from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Box, Code, Flex, Link, Span, Text } from '@varic/ui'
import { GitBranchPlus } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import { decodeAnswersFence, decodeQuestionsFence, FENCE_ONLY_NOTE, stripAnswersFence, transcriptBody } from './helpers'
import { foldBackRows } from './messages'
import { splitForRender } from './trace'
import { AnswersFoldBack } from './AnswersFoldBack'
import { CompactDivider } from './CompactDivider'
import { MessageBubble } from './MessageBubble'
import { PlanCard } from './PlanCard'
import { QuestionsBlock } from './QuestionsBlock'
import { ReviewCard } from './ReviewCard'
import { ShapeMissNotice } from './ShapeMissNotice'
import { TicketDraftBlock } from './TicketDraftBlock'
import { doneTrace, TurnTrace } from './TurnTrace'
import type { TranscriptArgs } from './viewArgs'

function renderMessages({
  displayMessages, activeConvKey, onOpenStream, conversationId, projectId, buildingPlan,
  handleTicketsDraftCreated, handleToggleHighlight, loading, buffer, retryText,
  handleRetry, plansBuilt, onOpenPlan, reviewsBuilt, extracting, readOnly,
  messagesLoading, handleDraftFixTickets, handleSubmitAnswers,
}: TranscriptArgs) {
  return displayMessages.map((msg, i) => {
    // Keyed by message IDENTITY, not bare index: server id first, then the
    // session-stable clientKey minted at creation for streamed/synthetic
    // messages. INVARIANT: a rendered message's key never changes while the
    // transcript is mounted — the provisional→real conversation re-key at the
    // done frame used to recompose the positional keys, remounting the whole
    // turn's subtree and collapsing its just-attached trace (maintainer-visible
    // jitter). The positional fallback survives only for server-loaded rows
    // without either (compact dividers) — appended-only lists, so their index
    // is stable under a mounted transcript. A bare index key would also let
    // React reuse same-position TurnTrace instances across a conversation
    // switch, carrying one turn's expanded/collapsed toggle onto another
    // conversation's turn.
    const msgKey = msg.id ?? msg.clientKey ?? `${activeConvKey ?? 'view'}:${i}`
    if (msg.role === 'compact') {
      return <CompactDivider key={msgKey} summary={msg.content} />
    }
    if (msg.role === 'stream-link' && msg.streamId != null) {
      const sid = msg.streamId
      return (
        <Flex key={msgKey} justify="flex-start" mb="10px">
          <Flex
            align="center" gap="8px" px="12px" py="9px" maxW="80%"
            bg={colors.cardBg} border="1px solid" borderColor="accent.solid" borderRadius="10px"
          >
            <GitBranchPlus size={15} color={colors.accent} />
            <Text fontFamily="body" fontSize="13px" color={colors.text}>
              Started a workstream from this →{' '}
              {onOpenStream ? (
                <Link as="button" onClick={() => onOpenStream(sid)} color={colors.accent} fontWeight={700}>
                  {msg.content || 'Open workstream'}
                </Link>
              ) : (
                <Span fontWeight={700} color={colors.accent}>{msg.content || 'workstream'}</Span>
              )}
            </Text>
          </Flex>
        </Flex>
      )
    }
    if (msg.role === 'dev-consul') {
      return (
        <Flex key={msgKey} justify="flex-start" mb="10px">
          <Box
            bg={colors.cardBg}
            border={`1px solid ${colors.border}`}
            borderRadius="12px"
            px="14px"
            py="10px"
            maxW="80%"
          >
            <Text
              fontFamily="body"
              fontSize="10px"
              fontWeight={600}
              color={colors.accent}
              mb="8px"
              textTransform="uppercase"
              letterSpacing="0.08em"
            >
              Dev Consul
            </Text>
            {msg.content ? (
              <Box
                fontFamily="body"
                fontSize="14px"
                color={colors.text}
                lineHeight="1.6"
                wordBreak="break-word"
                className="md-bubble"
              >
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    p: ({ children }) => <Box as="p" mb="6px">{children}</Box>,
                    strong: ({ children }) => <Span fontWeight={700} color={colors.text}>{children}</Span>,
                    ul: ({ children }) => <Box as="ul" pl="16px" mb="6px">{children}</Box>,
                    ol: ({ children }) => <Box as="ol" pl="16px" mb="6px">{children}</Box>,
                    li: ({ children }) => <Box as="li" mb="2px">{children}</Box>,
                    h3: ({ children }) => <Text as="h3" fontFamily="body" fontSize="14px" fontWeight={700} color={colors.accent} mt="10px" mb="4px">{children}</Text>,
                    h2: ({ children }) => <Text as="h2" fontFamily="body" fontSize="14px" fontWeight={700} color={colors.text} mt="12px" mb="6px">{children}</Text>,
                    code: ({ children }) => <Code textStyle="codeSmall" bg={colors.sectionBg} borderRadius="3px" px="4px" py="1px" color={colors.accent}>{children}</Code>,
                  }}
                >
                  {msg.content}
                </ReactMarkdown>
              </Box>
            ) : (
              <Text fontFamily="body" fontSize="13px" color={colors.muted}>
                Deliberating…
              </Text>
            )}
          </Box>
        </Flex>
      )
    }
    if (msg.role === 'ticket-draft' && msg.payload && conversationId && projectId !== null) {
      return (
        <TicketDraftBlock
          key={msgKey}
          tickets={msg.payload}
          conversationId={conversationId}
          projectId={projectId}
          planId={buildingPlan?.id}
          planRevision={buildingPlan?.revision}
          planContent={buildingPlan?.content}
          onCreated={(ids) => handleTicketsDraftCreated(i, ids)}
        />
      )
    }
    // ── The answers fold-back ──
    // A user send carrying a varic-answers block is the settlement of the ask above it,
    // not a remark — so it renders as the fold-back and NEVER as a user bubble. The rows
    // resolve ids → labels against the asking block, found by walking back to the nearest
    // preceding non-user message that asked (chat.py _settle_questions pairs it exactly
    // this way, and stops at the previous user turn for the same reason).
    if (msg.role === 'user') {
      const given = decodeAnswersFence(msg.content)
      if (given) {
        let asked: ReturnType<typeof decodeQuestionsFence> = null
        for (let j = i - 1; j >= 0; j--) {
          if (displayMessages[j].role === 'user') break
          asked = decodeQuestionsFence(displayMessages[j].content)
          if (asked) break
        }
        // Prose the user typed AROUND the block still renders — hiding text we did
        // understand is the same defect as hiding text we didn't.
        //
        // THE ANSWERS FENCE ONLY, because this is the USER'S message. `transcriptBody`
        // strips all four tags, which on a user message deletes text the user typed: ask
        // "why did you emit this?" and paste the plan fence you are asking about, and the
        // question arrives with its subject removed. Ours to hide is the block WE composed
        // (the answers fold-back renders it properly below); everything else in a user
        // message is theirs. (PR #451 review 5, self-review)
        const prose = stripAnswersFence(msg.content).trim()
        return (
          <React.Fragment key={msgKey}>
            {/* ATTACHMENTS KEEP THE BUBBLE ALIVE. A user turn whose entire text is the
                answers fence strips to '' — correct for the text, but it also dropped any
                attachments that turn carried, which is the vanished-attachment shape the
                fallthrough was just taught to avoid. Unreachable today (handleSubmitAnswers
                composes no attachments), and closed anyway: this is the identical latent
                pair, and six rounds have gone to exactly this shape. (PR #451 review 7) */}
            {(prose || msg.attachments?.length) ? (
              <MessageBubble
                msg={{ ...msg, content: prose }}
                onToggleHighlight={handleToggleHighlight}
              />
            ) : null}
            <AnswersFoldBack rows={foldBackRows(asked?.questions ?? [], given.answers)} />
          </React.Fragment>
        )
      }
    }
    // ── Per-turn trace (the turn is a timeline, the answer is the product) ──
    // While THIS turn streams, the woven flow IS the turn: narration blocks +
    // unified step rows in frame order under the spinner header (the one live
    // signal — the pure-liveness 'Thinking…' status feeds only the footer
    // strip now). The final round is promoted into the answer bubble on the
    // done frame — nothing renders as a bubble until then.
    const isLastMsg = i === displayMessages.length - 1
    if (loading && isLastMsg && msg.role === 'assistant') {
      // Fragment + Flex — the SAME element shape AND the same layout props as
      // the finished-turn branch below, so React keeps this TurnTrace instance
      // alive across the streaming → done flip and the swap itself moves
      // nothing (the done moment must cause zero layout movement —
      // expanded state, open panels and every pixel above the live edge
      // survive the flip untouched).
      return (
        <React.Fragment key={msgKey}>
          <Flex justify="flex-start" mb="10px">
            <TurnTrace
              events={buffer?.trace ?? []}
              phase="streaming"
              runtime={buffer?.traceRuntime}
            />
          </Flex>
        </React.Fragment>
      )
    }
    // Failed turn: the LAST message being role=error gets the Retry affordance when
    // the user message it answers is reconstructable (retryText non-null).
    const isRetryableError = msg.role === 'error' && i === displayMessages.length - 1 && !!retryText
    if (msg.role === 'error' && msg.trace) {
      // The failed turn's trace sits frozen-expanded between the partial bubble
      // (when one survived) and the error card. Narration blocks are omitted —
      // the persisted partial bubble above already carries that text.
      const errEvents = msg.trace.events.filter(e => e.t !== 'narration')
      // NO STRIP HERE, and the strip that was added last round is REVERTED. Its premise
      // was wrong: this message is not a model-authored partial, it is built as
      // `{role: 'error', content: error}` from the stream's onError, so its content is the
      // SERVER'S error string and no fence rule applies to it. The real partial stays above
      // as its own assistant message and is stripped on that branch.
      //
      // Stripping it also created a fresh live-vs-reload divergence — the exact class this
      // refactor exists to end — because only the live error carries `msg.trace`, so after
      // a reload the same error took the fallthrough and was not stripped. And since
      // `transcriptBody` trims, an error string ending in a newline allocated a new object
      // every render and defeated `React.memo(MessageBubble)`. (PR #451 review 6)
      return (
        <React.Fragment key={msgKey}>
          {errEvents.some(e => e.t === 'step') && (
            <Flex justify="flex-start" mb="10px">
              <TurnTrace
                events={errEvents}
                phase="error"
                runtime={msg.trace.runtime}
                durationMs={msg.trace.durationMs}
                failed
              />
            </Flex>
          )}
          <MessageBubble
            msg={msg}
            onToggleHighlight={handleToggleHighlight}
            onRetry={isRetryableError ? handleRetry : undefined}
          />
        </React.Fragment>
      )
    }
    // ── The created-plan card ──
    // Rendered where the plan turn's answer sits, from `msg.plan` — which is set
    // by the live done frame OR decoded from the message's own varic-plan fence on
    // reload, so both paths land on this identical branch. The prose above it is
    // the turn's answer minus the metadata fence.
    if (msg.role === 'assistant' && msg.plan) {
      const plan = msg.plan
      const { bubble, events } = msg.trace
        ? splitForRender(msg.content, msg.trace)
        : { bubble: msg.content, events: [] }
      const prose = transcriptBody(bubble)
      return (
        <React.Fragment key={msgKey}>
          {events.some(e => e.t === 'step') && (
            <Flex justify="flex-start" mb="10px">
              <TurnTrace
                events={events}
                phase="done"
                runtime={msg.trace?.runtime}
                durationMs={msg.trace?.durationMs}
                failed={msg.trace?.failed}
              />
            </Flex>
          )}
          {prose && (
            <MessageBubble
              msg={{ ...msg, content: prose }}
              onToggleHighlight={handleToggleHighlight}
            />
          )}
          <PlanCard
            plan={plan}
            ticketIds={plansBuilt?.get(plan.id)}
            onOpen={() => {
              if (conversationId) onOpenPlan?.({ planId: plan.id, title: plan.title, conversationId })
            }}
          />
        </React.Fragment>
      )
    }
    // ── The review's terminal row ──
    // Same construction as the plan card above (live done frame OR the message's own
    // varic-review fence on reload, one branch either way). `msg.review` is present ONLY
    // when the fence parsed, so a degraded review falls straight through to ordinary prose
    // — which is exactly what a turn whose terminal block we could not read is.
    if (msg.role === 'assistant' && !msg.plan && msg.review) {
      const review = msg.review
      const { bubble, events } = msg.trace
        ? splitForRender(msg.content, msg.trace)
        : { bubble: msg.content, events: [] }
      const prose = transcriptBody(bubble)
      return (
        <React.Fragment key={msgKey}>
          {events.some(e => e.t === 'step') && (
            <Flex justify="flex-start" mb="10px">
              <TurnTrace
                events={events}
                phase="done"
                runtime={msg.trace?.runtime}
                durationMs={msg.trace?.durationMs}
                failed={msg.trace?.failed}
              />
            </Flex>
          )}
          {prose && (
            <MessageBubble
              msg={{ ...msg, content: prose }}
              onToggleHighlight={handleToggleHighlight}
            />
          )}
          <ReviewCard
            review={review}
            ticketIds={reviewsBuilt?.get(review.id)}
            busy={extracting}
            disabled={readOnly || loading || messagesLoading}
            onDraftFixes={() => handleDraftFixTickets(review.id)}
          />
        </React.Fragment>
      )
    }
    // ── The questions block ──
    // Same construction as the plan card above, and for the same reason: `questions` is
    // decoded from the message's OWN bytes, so the just-streamed turn and the reloaded
    // row reach this branch through one code path, not two that must agree. The plan
    // branch above wins by sitting first — chat.py drops the questions when a turn emits
    // both, and a block the server threw away must not render as pressable here.
    if (msg.role === 'assistant' && !msg.plan) {
      const asked = decodeQuestionsFence(msg.content)
      if (asked) {
        // Settled by ADJACENCY (§4), exactly as chat.py _settle_questions pairs it: the
        // ask, then the next user turn. Answered ⇒ the fold-back below IS this block's
        // new state, so the ask does not also render. Anything else (the user typed past
        // it) leaves the ask pressable — nothing is parked, nothing expires.
        const next = displayMessages[i + 1]
        const settled = !!next && next.role === 'user' && !!decodeAnswersFence(next.content)
        const { bubble, events } = msg.trace
          ? splitForRender(msg.content, msg.trace)
          : { bubble: msg.content, events: [] }
        const prose = transcriptBody(bubble)
        return (
          <React.Fragment key={msgKey}>
            {doneTrace(events, msg.trace)}
            {prose && (
              <MessageBubble
                msg={{ ...msg, content: prose }}
                onToggleHighlight={handleToggleHighlight}
              />
            )}
            {!settled && (
              <QuestionsBlock
                questions={asked.questions}
                disabled={readOnly || loading || messagesLoading}
                onSubmit={handleSubmitAnswers}
              />
            )}
          </React.Fragment>
        )
      }
    }
    if (msg.role === 'assistant' && msg.trace) {
      // Finished turn: the '▸ N steps · Ns' header collapses the trace ABOVE
      // the bubble — nothing ever renders below the bubble. Render-time split:
      // the final round is the bubble's text; earlier rounds render as
      // narration blocks inside the expanded trace (content itself stays the
      // full persisted text, so copy/scrollback/reload agree).
      const { bubble: rawBubble, events } = splitForRender(msg.content, msg.trace)
      // STRIP EVERY FENCE, EVEN WITH NO CARD. This branch is the LIVE twin of the reload
      // fallthrough below, and it spent three review rounds one strip behind it: the plan
      // fence was added here in review 2, the review fence was added to the fallthrough in
      // review 4 and not here — so a live review turn whose done frame carried no `review`
      // (R145's exit gate demotes it) rendered raw ```varic-review JSON, while the very
      // same message after a refresh rendered correctly. `transcriptBody` is now the only
      // strip list in this file, so the two twins cannot drift again. (PR #451 review 5)
      // Same three outcomes as the fallthrough. A done turn can reach here with only
      // NARRATION events (no `step`), in which case no TurnTrace renders either — so an
      // all-fence body with a bare `bubble.trim() ?` guard produced an empty Fragment: the
      // turn gone from the screen entirely. (PR #451 review 5, self-review)
      const bubble = msg.role === 'assistant'
        ? (transcriptBody(rawBubble) || (rawBubble.trim() ? FENCE_ONLY_NOTE : ''))
        : rawBubble
      return (
        <React.Fragment key={msgKey}>
          {/* Spacing spec (required): collapsed-header→answer 10px (this mb);
              expanded trace→answer 12px (this mb + the woven pb 2px). */}
          {doneTrace(events, msg.trace)}
          {/* No choreography at the done moment: the answer simply
              appears below the last block — no fade, nothing else moves.
              OMITTED WHEN EMPTY, the same guard the card/questions/review branches all
              carry: a turn whose entire final round is the fence strips to '' and used to
              render an empty box under the trace. This branch was the one without the
              guard. (PR #451 review 5) */}
          {bubble.trim() ? (
            <MessageBubble
              msg={bubble === msg.content ? msg : { ...msg, content: bubble }}
              onToggleHighlight={handleToggleHighlight}
            />
          ) : null}
          {/* The plan/review card's slot, when the turn was armed and produced neither. */}
          {msg.shapeMiss && <ShapeMissNotice miss={msg.shapeMiss} />}
        </React.Fragment>
      )
    }
    // THE FALLTHROUGH, and it is the path a RELOADED message takes. Every branch above
    // needs something a reload does not have — `msg.plan`, `msg.review`, a matched
    // questions fence, or `msg.trace` (which `toClientMessage` never sets). It reached here
    // one fence at a time: the plan strip in review 3 (a refused plan rendered its raw JSON
    // after a refresh), then the review strip in review 4.
    //
    // THAT REVIEW-4 COMMENT WAS WRONG ABOUT WHY, and the wrongness was the danger. It said
    // this round stopped rehydrating `msg.review` on reload — it did not; `toClientMessage`
    // still attaches `{...reviewFence, rehydrated: true}`, so an ordinary reloaded review
    // takes the `msg.review` branch, which strips on its own. A later reader trusting that
    // sentence would delete that branch's strip as redundant and put raw JSON back on the
    // screen. What the fallthrough actually catches is the message that carries a review
    // fence WITHOUT a rehydrated card: a both-fences turn, or a refused/deleted one.
    // (PR #451 review 5)
    //
    // All of it is now `transcriptBody`, which is what every other branch calls too — the
    // drift between these twins produced three of the last five rounds' findings.
    //
    // OMITTED WHEN EMPTY, NOT FILLED BACK IN. The previous remedy for "the whole message
    // is a fence" was to fall back to `msg.content` — which renders the raw JSON the strip
    // had just removed. That is the reported bug wearing its own workaround as a disguise:
    // the two cases it must separate are "nothing survived the strip" (show no bubble, the
    // card or trace carries the turn) and "this message is genuinely empty" (also no
    // bubble). Neither wants the fence back. Every sibling branch already omits; this one
    // now agrees. (PR #451 review 5)
    // THE THIRD OUTCOME. Omitting the bubble is right when something else carries the turn
    // (a card, a trace) and catastrophic when nothing does: a refused-plan message has no
    // card and, after a reload, no trace either — so returning null answered the user's
    // message with silence. That is a worse failure than the raw JSON it replaced, and it
    // contradicts blessed R138 ("never silently un-said by a reload"). `FENCE_ONLY_NOTE`
    // keeps the turn visible without dumping metadata on the reader.
    // (PR #451 review 5, found reviewing my own fix before pushing it)
    const stripped = msg.role === 'assistant'
      ? (transcriptBody(msg.content) || (msg.content.trim() ? FENCE_ONLY_NOTE : ''))
      : msg.content
    // ONLY AN ASSISTANT TURN CAN BE OMITTED, and only when it carries nothing else.
    // `stripped` is `msg.content` verbatim for every other role, so this guard dropped a
    // shape the composer explicitly supports: `handleSend` permits a send with no text when
    // an attachment is present, so a screenshot dropped in with nothing typed is
    // `{role: 'user', content: '', attachments: [...]}` — and it rendered NOTHING, live and
    // after reload, while the assistant answered a message the user could no longer see.
    // `MessageBubble`'s own `mt={msg.content ? '8px' : '0'}` is the proof that
    // empty-content-with-attachments was always a supported, styled case.
    //
    // This is the vanished-turn bug again, fixed for assistants last round and left open
    // for every other role — the same one-of-a-pair miss, so the guard now names both
    // conditions instead of assuming the role. (PR #451 review 6)
    if (!stripped.trim() && !isRetryableError
        && msg.role === 'assistant' && !msg.attachments?.length) return null
    return (
      <React.Fragment key={msgKey}>
        <MessageBubble
          msg={stripped === msg.content ? msg : { ...msg, content: stripped }}
          onToggleHighlight={handleToggleHighlight}
          onRetry={isRetryableError ? handleRetry : undefined}
        />
        {/* The reload half of the shape-miss notice (R638): the row carries it now. */}
        {msg.shapeMiss && <ShapeMissNotice miss={msg.shapeMiss} />}
      </React.Fragment>
    )
  })
}

export { renderMessages }
