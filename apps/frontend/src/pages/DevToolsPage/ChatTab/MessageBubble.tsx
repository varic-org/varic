import React from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Check, FileText, TriangleAlert } from '@varic/ui/icons'
import { Box, Flex, Span, Text, Code, Button, Image } from '@varic/ui'
import { colors } from '../../../design-system'
import type { Message } from './types'
import { formatCost } from './messages'
import { modelIdLabel } from '../../../components/ModelPicker/gateway'
import { AnswerMarkdown } from './AnswerMarkdown'
import { MarkdownLink } from '../../../design-system/components/MarkdownLink'
import { SourcesNotice } from './SourcesNotice'
import { DownloadRow } from './DownloadRow'
import { HiddenNote } from '../../../components/HiddenNote'
import { hiddenSentence, isHidden } from '../../../utils/connectionAccess'

// ─── Message bubble ───────────────────────────────────────────────────────────

export const MessageBubble = React.memo(function MessageBubble({ msg, onRetry }: { msg: Message; onRetry?: () => void }) {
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
  // A teammate reading a shared chat: the answer's place holds one sentence and nothing else.
  if (!isUser && isHidden(msg)) {
    return <Flex justify="flex-start" mb="24px" borderLeft="3px solid transparent"><HiddenNote sentence={hiddenSentence(msg.hidden_by!, 'answer')} /></Flex>
  }

  return (
    <Flex
      justify={isUser ? 'flex-end' : 'flex-start'}
      // Boxless answers separate by WHITESPACE, not chrome: 24px to the next
      // turn (designer spacing spec — required). The user bubble keeps 10px.
      mb={isUser ? '10px' : '24px'}
      align="flex-start"
      gap="4px"
      className="msg-row"
      borderLeft="3px solid transparent"
      borderRadius="4px"
    >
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
            {/* The house markdown renderer (AnswerMarkdown). */}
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
            branch that shows an answer — the finished turn and the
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
      </Box>
    </Flex>
  )
})
