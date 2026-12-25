// The transcript ladder: one element per reconciled message.
//
// A plain FUNCTION returning the array, NOT a component. The transcript holds live
// streaming state (a TurnTrace instance must survive the streaming -> done flip
// untouched), so a boundary here would remount it.

import React from 'react'
import { Flex } from '@varic/ui'
import { FENCE_ONLY_NOTE, transcriptBody } from './helpers'
import { splitForRender } from './trace'
import { CompactDivider } from './CompactDivider'
import { MessageBubble } from './MessageBubble'
import { doneTrace, TurnTrace } from './TurnTrace'
import type { TranscriptArgs } from './viewArgs'

function renderMessages({
  displayMessages, activeConvKey, loading, buffer, retryText, handleRetry,
}: TranscriptArgs) {
  return displayMessages.map((msg, i) => {
    // Keyed by message IDENTITY, not bare index: server id first, then the
    // session-stable clientKey minted at creation for streamed/synthetic
    // messages. INVARIANT: a rendered message's key never changes while the
    // transcript is mounted. The positional fallback survives only for server-loaded
    // rows without either (compact dividers) — appended-only lists, so their index
    // is stable under a mounted transcript. A bare index key would also let
    // React reuse same-position TurnTrace instances across a conversation
    // switch, carrying one turn's expanded/collapsed toggle onto another
    // conversation's turn.
    const msgKey = msg.id ?? msg.clientKey ?? `${activeConvKey ?? 'view'}:${i}`
    if (msg.role === 'compact') {
      return <CompactDivider key={msgKey} summary={msg.content} />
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
      // Its content is the SERVER'S error string, so no fence is stripped from it.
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
            onRetry={isRetryableError ? handleRetry : undefined}
          />
        </React.Fragment>
      )
    }
    if (msg.role === 'assistant' && msg.trace) {
      // Finished turn: the '▸ N steps · Ns' header collapses the trace ABOVE
      // the bubble — nothing ever renders below the bubble. Render-time split:
      // the final round is the bubble's text; earlier rounds render as
      // narration blocks inside the expanded trace (content itself stays the
      // full persisted text, so copy/scrollback/reload agree).
      const { bubble: rawBubble, events } = splitForRender(msg.content, msg.trace)
      // A body that is only a fence keeps the turn on screen with a note: a done turn can
      // reach here with no step rows, and would otherwise render nothing at all.
      const bubble = msg.role === 'assistant'
        ? (transcriptBody(rawBubble) || (rawBubble.trim() ? FENCE_ONLY_NOTE : ''))
        : rawBubble
      return (
        <React.Fragment key={msgKey}>
          {/* Spacing spec (required): collapsed-header→answer 10px (this mb);
              expanded trace→answer 12px (this mb + the woven pb 2px). */}
          {doneTrace(events, msg.trace)}
          {/* The answer simply appears below the last block; omitted when empty. */}
          {bubble.trim() ? (
            <MessageBubble
              msg={bubble === msg.content ? msg : { ...msg, content: bubble }}
            />
          ) : null}
        </React.Fragment>
      )
    }
    // The path a RELOADED message takes (no trace). A body that is only a fence shows the
    // note, never the raw fence and never silence.
    const stripped = msg.role === 'assistant'
      ? (transcriptBody(msg.content) || (msg.content.trim() ? FENCE_ONLY_NOTE : ''))
      : msg.content
    // Only an assistant turn that carries nothing is omitted: a user send may be
    // attachments alone, and that still renders.
    if (!stripped.trim() && !isRetryableError && !msg.hidden_by?.length
        && msg.role === 'assistant' && !msg.attachments?.length) return null
    return (
      <React.Fragment key={msgKey}>
        <MessageBubble
          msg={stripped === msg.content ? msg : { ...msg, content: stripped }}
          onRetry={isRetryableError ? handleRetry : undefined}
        />
      </React.Fragment>
    )
  })
}

export { renderMessages }
