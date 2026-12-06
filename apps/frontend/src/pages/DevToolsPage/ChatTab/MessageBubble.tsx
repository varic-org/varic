import React from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, FileText, Star, TriangleAlert } from '@varic/ui/icons'
import { Box, Flex, Span, Text, Code, Button, Image } from '@varic/ui'
import { colors, TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal } from '../../../design-system'
import type { ChatMode, Message } from './types'
import { formatCost } from './messages'
import { modelIdLabel } from '../../../components/ModelPicker/gateway'
import { MODE_TONE } from './modes'
import { AnswerMarkdown } from './AnswerMarkdown'
import { MarkdownLink } from '../../../design-system/components/MarkdownLink'
import { SourcesNotice } from './SourcesNotice'
import { DownloadRow } from './DownloadRow'

// The stamp under a user bubble naming the mode that send was armed with. A Record keyed
// by ChatMode rather than an `=== 'plan'` test: adding a mode to the type without giving it
// a stamp is then a compile error, not a send that silently renders unlabelled.
const MODE_STAMPS: Record<ChatMode, string> = { plan: 'Plan', review: 'Review' }

// ─── Highlight button ─────────────────────────────────────────────────────────

// The ☆ marks an answer as a high-priority signal: ticket extraction then weights it
// heavily when deciding scope, requirements and acceptance criteria. The tooltip says
// THAT, not "Highlight message" — a label that names the gesture and not the effect
// leaves a user with no reason to press it. (Until 2026-08-16 the local extractor
// ignored the flag entirely, so the honest tooltip had to wait for the feature to
// become real on this plane.)
const STAR_TIP_ON = 'Starred — ticket extraction will weight this answer heavily. Click to unstar.'
const STAR_TIP_OFF = 'Star this answer so ticket extraction weights it heavily.'

function HighlightButton({ messageId, highlighted, onToggle }: { messageId: string; highlighted: boolean; onToggle: (id: string) => void }) {
  const tip = highlighted ? STAR_TIP_ON : STAR_TIP_OFF
  return (
    <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
      <TooltipTrigger asChild>
    <Button
      variant="plain"
      className="msg-highlight-btn"
      onClick={(e) => { e.stopPropagation(); onToggle(messageId) }}
      aria-label={tip}
      cursor="pointer"
      fontSize="14px"
      px="4px"
      py="2px"
      lineHeight={1}
      flexShrink={0}
      color={highlighted ? colors.accent : colors.muted}
      opacity={highlighted ? 1 : 0}
      transition="opacity 0.15s, color 0.15s"
    >
      <Star size={14} fill={highlighted ? 'currentColor' : 'none'} />
    </Button>
      </TooltipTrigger>
      <Portal>
        <TooltipPositioner>
          <TooltipContent>{tip}</TooltipContent>
        </TooltipPositioner>
      </Portal>
    </TooltipRoot>
  )
}

// ─── Message bubble ───────────────────────────────────────────────────────────

export const MessageBubble = React.memo(function MessageBubble({ msg, onToggleHighlight, onRetry }: { msg: Message; onToggleHighlight?: (id: string) => void; onRetry?: () => void }) {
  if (msg.role === 'error') {
    // Failed-turn card (R137): persists in the transcript where the turn failed.
    // Only the border/icon carry danger — the message body stays fg.default.
    return (
      <Flex justify="flex-start" mb="10px">
        <Box
          role="alert"
          bg="danger.subtle"
          borderLeft="3px solid"
          borderLeftColor="danger.solid"
          borderRadius="8px"
          px="12px"
          py="10px"
          maxW="80%"
        >
          <Flex align="center" gap="6px">
            <Box as="span" display="inline-flex" color="danger.solid" flexShrink={0} aria-hidden="true">
              <TriangleAlert size={14} />
            </Box>
            <Text textStyle="bodySmall" color="fg.default" lineHeight="1.55">
              {msg.content}
            </Text>
          </Flex>
          {onRetry && (
            <Button
              variant="ghost"
              onClick={onRetry}
              aria-label="Retry last message"
              display="inline-flex"
              h="auto"
              minH="auto"
              px="10px"
              py="4px"
              mt="8px"
              fontSize="12px"
              fontWeight={700}
              color="danger.solid"
              _hover={{ bg: 'bg.hover' }}
            >
              Retry
            </Button>
          )}
        </Box>
      </Flex>
    )
  }

  // The `success` role is what the app says after it DID something — "Tickets
  // created: GE-001". That is an app event, not a good-versus-bad outcome, so it
  // takes the accent rather than the success green. (The role name is on the wire
  // and in stored messages; renaming it is a migration, recolouring it is not.)
  if (msg.role === 'success') {
    return (
      <Flex justify="flex-start" mb="10px">
        <Text textStyle="bodySmall" color={colors.accent} lineHeight="1.55" fontStyle="italic">
          {msg.content}
        </Text>
      </Flex>
    )
  }

  if (msg.role === 'warning') {
    return (
      <Flex justify="flex-start" mb="10px">
        <Box
          bg="accent.subtle"
          border="1px solid"
          borderColor="accent.solid"
          borderRadius="8px"
          px="12px"
          py="8px"
          maxW="100%"
        >
          <Text textStyle="bodySmall" color={colors.accent} lineHeight="1.55">
            {msg.content}
          </Text>
        </Box>
      </Flex>
    )
  }

  if (msg.role === 'system') {
    return (
      <Flex justify="flex-start" mb="10px">
        <Box
          bg="success.subtle"
          borderLeft={`3px solid ${colors.riskOn}`}
          borderRadius="8px"
          px="12px"
          py="8px"
          maxW="80%"
        >
          <Flex align="center" gap="6px" mb="6px">
            <Box as="span" display="inline-flex" color="success.solid" flexShrink={0} aria-hidden="true">
              <Check size={12} />
            </Box>
            <Text
              fontFamily="body"
              fontSize="10px"
              fontWeight={600}
              color={colors.riskOn}
              textTransform="uppercase"
              letterSpacing="0.07em"
            >
              read-only
            </Text>
          </Flex>
          <Box fontFamily="body" fontSize="13px" color={colors.text} lineHeight="1.6" wordBreak="break-word" className="md-bubble">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: MarkdownLink,
                p: ({ children }) => <Box as="p" mb="6px">{children}</Box>,
                strong: ({ children }) => <Span fontWeight={700} color={colors.text}>{children}</Span>,
                ul: ({ children }) => <Box as="ul" pl="16px" mb="6px">{children}</Box>,
                ol: ({ children }) => <Box as="ol" pl="16px" mb="6px">{children}</Box>,
                li: ({ children }) => <Box as="li" mb="2px">{children}</Box>,
                code: ({ children }) => <Code textStyle="codeSmall" bg={colors.sectionBg} borderRadius="3px" px="4px" py="1px" color={colors.accent}>{children}</Code>,
              }}
            >
              {msg.content}
            </ReactMarkdown>
          </Box>
        </Box>
      </Flex>
    )
  }

  const isUser = msg.role === 'user'
  const canHighlight = !!(msg.id && onToggleHighlight)

  return (
    <Flex
      justify={isUser ? 'flex-end' : 'flex-start'}
      // Boxless answers separate by WHITESPACE, not chrome: 24px to the next
      // turn (designer spacing spec — required). The user bubble keeps 10px.
      mb={isUser ? '10px' : '24px'}
      align="flex-start"
      gap="4px"
      className="msg-row"
      // Highlight is an ANSWER-only affordance. The star button was already gated to
      // !isUser, but this treatment was not — so a user message could render highlighted
      // (accent bar + tint) with no control to turn it off, and the accent pull landed
      // on the one message the user already knows they wrote. Highlighting exists to
      // mark what the assistant said that mattered.
      borderLeft={msg.highlighted && !isUser ? `3px solid ${colors.accent}` : '3px solid transparent'}
      bg={msg.highlighted && !isUser ? 'accent.subtle' : 'transparent'}
      borderRadius="4px"
      transition="background 0.15s"
    >
      {!isUser && canHighlight && (
        <HighlightButton messageId={msg.id!} highlighted={!!msg.highlighted} onToggle={onToggleHighlight!} />
      )}
      {/* Boxless answer: the assistant container carries ZERO chrome — no bg,
          border, radius, shadow or padding — and spans the full turn column at
          full width, the same w=100%/maxW=760px the trace uses. The user bubble
          is untouched. */}
      <Box
        // Two constraints pull against each other here, and BOTH came out of real use.
        // (1) The user's message must not share a surface with anything the ASSISTANT
        //     renders: it was bg.subtle — which IS `sectionBg`, the inset surface the
        //     answer's own code blocks and tables use — so a message and a code snippet
        //     were the same fill and the eye could not tell who said what.
        // (2) It must not SHOUT: the first fix used accent.subtle + an accent.solid
        //     border, and a saturated outline plus a tint, repeated down the right of
        //     every turn, made it "hard to move eye from there".
        // So: a distinct NEUTRAL (bg.hover, one step off sectionBg in both modes) with
        // the definition coming from a border rather than from colour. Different
        // surface, no pull. Colour in this transcript stays reserved for things that
        // actually want you — the questions block's accent bar, an error.
        bg={isUser ? 'bg.hover' : 'transparent'}
        borderRadius={isUser ? '12px' : '0'}
        px={isUser ? '13px' : '0'}
        py={isUser ? '9px' : '0'}
        border={isUser ? '1px solid' : 'none'}
        // A THIN, VERY LIGHT PRIMARY EDGE. The fill stays the quiet neutral — the
        // earlier accent.subtle fill + accent.solid border was two signals shouting —
        // but the border now carries a trace of the accent so the message reads as the
        // user's without pulling the eye.
        //
        // color-mix rather than a new palette token, and rather than accent.subtle:
        // accent.subtle is a FILL tint (#EAF2EC light) and would all but vanish against
        // this bubble's own fill (#F5F3EE). Mixing the accent down to 28% keeps it
        // derived from whatever the active palette's accent is — Classic green, Iris
        // indigo, light or dark — so it can never drift from the brand or need a second
        // value maintained by hand. Same technique DiffPane already uses for its
        // add/remove tints.
        borderColor={isUser
          ? 'color-mix(in srgb, var(--color-accent) 28%, transparent)'
          : 'transparent'}
        // Full width for BOTH sides. The user bubble was capped at min(72%, 620px) so a
        // short question read as a short bubble; with the turn column uncapped that left
        // every question hugging the right edge at a width unrelated to the answer beneath
        // it. Its accent fill + radius are what say "you" now — the narrowness was doing a
        // job the colour does better.
        maxW="100%"
        w="100%"
        minW={0}
        boxShadow="none"
      >
        {isUser ? (
          <>
            {msg.content && (
              <Text textStyle="body" color={colors.text} lineHeight="1.6" whiteSpace="pre-wrap" wordBreak="break-word">
                {msg.content}
              </Text>
            )}
            {msg.attachments && msg.attachments.length > 0 && (
              <Flex gap="6px" wrap="wrap" mt={msg.content ? '8px' : '0'}>
                {msg.attachments.map(a => (
                  a.kind === 'image' && a.url ? (
                    <Image
                      key={a.id}
                      src={a.url}
                      alt={a.name}
                      loading="lazy"
                      maxW="180px"
                      maxH="180px"
                      borderRadius="8px"
                      border={`1px solid ${colors.border}`}
                      objectFit="cover"
                      display="block"
                    />
                  ) : (
                    <Flex
                      key={a.id}
                      align="center"
                      gap="6px"
                      bg={colors.sectionBg}
                      border={`1px solid ${colors.border}`}
                      borderRadius="8px"
                      px="8px"
                      py="6px"
                      maxW="200px"
                    >
                      <FileText size={14} color={colors.muted} />
                      <Text
                        fontFamily="body"
                        fontSize="12px"
                        color={colors.text}
                        whiteSpace="nowrap"
                        overflow="hidden"
                        textOverflow="ellipsis"
                      >
                        {a.name}
                      </Text>
                    </Flex>
                  )
                ))}
              </Flex>
            )}
          </>
        ) : (
          <Box>
            {/* The house markdown renderer (AnswerMarkdown) — shared verbatim with
                the plan pane so a plan reads exactly like an answer. */}
            <AnswerMarkdown>{msg.content}</AnswerMarkdown>
            {/* No streaming cursor here anymore — while a turn streams, no
                answer element exists at all; liveness lives in TurnTrace. */}
          </Box>
        )}
        {/* WHAT THIS TURN WROTE (R412) — the download row, directly under the answer and
            above the account and the cost line, which is the mockup's order and the
            reading order: what was said, what came with it, where it came from, what it
            cost. Here rather than in transcript.tsx for SourcesNotice's reason — every
            branch that shows an answer renders through this component, so a file cannot
            be downloadable on four paths and lost on the fifth. */}
        {!isUser && msg.files && <DownloadRow files={msg.files} />}
        {/* WHAT THIS ANSWER CONSULTED (R410) — between the answer and its cost line, which
            is where the mockup puts it and where the reader is already looking for the
            turn's provenance. It lives HERE and not in transcript.tsx on purpose: every
            branch that shows an answer — plan, review, questions, finished turn and the
            RELOADED fallthrough — renders through this one component, so the account
            cannot exist on four of those paths and be missing from the fifth. */}
        {!isUser && msg.sources && <SourcesNotice sources={msg.sources} />}
        {!isUser && (msg.tokens_input != null || msg.tokens_output != null || msg.cost_usd != null) && (
          // The answer footer: a plain metadata line — no border-top, no box
          // (the boxless answer's only chrome is whitespace).
          <Text textStyle="codeSmall" color="fg.muted" mt="8px">
            {[
              msg.tokens_input != null ? `in ${msg.tokens_input}` : null,
              msg.tokens_output != null ? `out ${msg.tokens_output}` : null,
              msg.cost_usd != null ? formatCost(msg.cost_usd) : null,
              msg.model_used ? modelIdLabel(msg.model_used) : null,
            ].filter((s): s is string => s != null).join(' · ')}
          </Text>
        )}
        {/* The mode this send was armed with — a stamp under the bubble, because
            it answers the question ("what did
            this send actually do differently?"). Both can show at once. */}
        {isUser && msg.mode && (
          <Flex justify="flex-end" mt="6px">
            {/* The stamp carries the MODE's tone, not the accent — scrolling back through
                a long conversation, the colour is what lets you find the plan turns
                without reading every stamp. Measured 5.0–7.3:1 against the user bubble
                (bg.hover) across all four palettes; this is 10px text, so AA is the floor
                that matters and none of the four is near it. */}
            <Text fontFamily="body" fontSize="10px" fontWeight={700} letterSpacing="0.04em"
              color={MODE_TONE[msg.mode].solid}>
              → {MODE_STAMPS[msg.mode]}
            </Text>
          </Flex>
        )}
      </Box>
      {/* NO highlight star on a user message. This was the mirror of the !isUser
          one above — star outside the bubble on whichever side
          the row aligns to — so the affordance existed on BOTH roles. Highlighting
          marks what the ASSISTANT said that mattered; a control to star your own
          question is chrome with no job, and it sat in the corner of every message
          the user wrote. Deleting the render is the fix: the `isUser` half of this
          feature has no remaining surface, so it cannot drift back. */}
    </Flex>
  )
})
