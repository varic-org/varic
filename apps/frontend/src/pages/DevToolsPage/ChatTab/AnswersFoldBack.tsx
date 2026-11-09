import React from 'react'
import { Box, Code, Flex, Text } from '@varic/ui'
import { Check, Minus } from '@varic/ui/icons'
import { cardSpans } from './questionChoices'
import type { FoldBackRow } from './messages'

// ─── The answers fold-back (plan §4) ──────────────────────────────────────────
//
// The user's answering send, rendered WITHOUT a bubble — it is not a remark, it is the
// settlement of the ask above it. Same gutter as the questions block with the bar gone
// NEUTRAL: accent means "needs you", neutral means "already answered".
//
// It renders identically live and on reload because it is fed identically: the rows come
// from foldBackRows(decodeQuestionsFence(ask), decodeAnswersFence(send)) — message bytes
// both times, never a done frame and never client state. Nothing here knows or can know
// which of the two it is drawing.
export const AnswersFoldBack = React.memo(function AnswersFoldBack({ rows }: { rows: FoldBackRow[] }) {
  return (
    <Flex justify="flex-start" mb="24px">
      <Box
        as="section"
        aria-label="Your answers"
        w="100%"
        maxW="100%"
        borderLeft="3px solid"
        borderLeftColor="border.default"
        pl="14px"
        py="2px"
      >
        <Text
          as="span"
          display="block"
          fontFamily="body"
          fontSize="10px"
          fontWeight={600}
          letterSpacing="0.08em"
          textTransform="uppercase"
          color="fg.muted"
          mb="6px"
        >
          Your answers
        </Text>
        <Flex direction="column" gap="6px">
          {rows.map(row => (
            <Flex key={row.key} align="baseline" gap="8px" wrap="wrap" fontSize="13px" lineHeight="1.5">
              <Box as="span" display="inline-flex" alignSelf="center" color="fg.muted" flexShrink={0} aria-hidden="true">
                {row.skipped ? <Minus size={12} /> : <Check size={12} />}
              </Box>
              <Text as="span" fontFamily="body" color="fg.muted">
                {/* The question as its card drew it: `code` as code, " -- " as a dash. */}
                {cardSpans(row.question).map((span, i) => span.code
                  ? <Code key={i} textStyle="codeSmall" bg="transparent" p="0" color="inherit">{span.text}</Code>
                  : <React.Fragment key={i}>{span.text}</React.Fragment>)}
              </Text>
              <Text as="span" color="fg.muted" aria-hidden="true">→</Text>
              <Text
                as="span"
                fontFamily="body"
                fontWeight={row.skipped ? 400 : 650}
                fontStyle={row.skipped ? 'italic' : 'normal'}
                color={row.skipped ? 'fg.muted' : 'fg.default'}
              >
                {row.answer}
              </Text>
            </Flex>
          ))}
        </Flex>
      </Box>
    </Flex>
  )
})
