import React, { Suspense, lazy } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Box, Span, Text, Code } from '@varic/ui'
import { colors } from '../../../design-system'
// LAZY, and the reason is the landing page. Chat is what a project opens on now, and
// recharts is +97 kB gzipped — paid by every person on every load for a block that most
// answers do not contain. `React.lazy` moves it to the first chart anyone actually sees.
// The Suspense fallback is a fixed-height box, not a spinner: a chart arriving late must
// not shove the rest of the answer down the page as it lands.
const ChartBlock = lazy(() => import('./ChartBlock').then(m => ({ default: m.ChartBlock })))
import { CodeFence } from './CodeFence'
import { MarkdownLink } from '../../../design-system/components/MarkdownLink'

// What a fenced block turned out to be. react-markdown hands `pre` a single `code`
// child carrying the info string as `language-<lang>`; the routing decision — chart,
// highlighted code, or the unadorned frame — is made once, here, on that child.
type Fence = { className: string; lang?: string; code: string }

function readFence(children: React.ReactNode): Fence | null {
  if (!React.isValidElement<{ className?: string; children?: React.ReactNode }>(children)) return null
  const { className, children: body } = children.props
  const code = typeof body === 'string' ? body : Array.isArray(body) && body.every(p => typeof p === 'string')
    ? body.join('')
    : null
  if (code === null) return null
  const classes = className ?? ''
  return { className: classes, lang: /\blanguage-([\w+-]+)\b/.exec(classes)?.[1], code }
}

// The boxless answer canvas, lifted out of MessageBubble so the plan pane renders
// a plan with the SAME typography, spacing and code/table treatment the transcript
// uses. It moved rather than being copied on purpose: two markdown maps drift, and
// the drift is invisible until a table or a blockquote looks wrong in one place
// only. No new markdown dependency — this is react-markdown + remark-gfm, already
// the house renderer everywhere else in chat.
export function AnswerMarkdown({ children }: { children: string }) {
  return (
    <Box fontFamily="body" fontSize="14px" color={colors.text} lineHeight="1.6" wordBreak="break-word" className="md-bubble">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: MarkdownLink,
          p: ({ children }) => <Box as="p" mb="8px">{children}</Box>,
          h1: ({ children }) => <Text as="h1" fontFamily="body" fontSize="16px" fontWeight={700} color={colors.text} mb="8px" mt="14px" css={{ "&:first-child": { marginTop: 0 } }}>{children}</Text>,
          h2: ({ children }) => <Text as="h2" fontFamily="body" fontSize="15px" fontWeight={700} color={colors.text} mb="8px" mt="14px" css={{ "&:first-child": { marginTop: 0 } }}>{children}</Text>,
          h3: ({ children }) => <Text as="h3" fontFamily="body" fontSize="14px" fontWeight={600} color={colors.text} mb="6px" mt="12px" css={{ "&:first-child": { marginTop: 0 } }}>{children}</Text>,
          strong: ({ children }) => <Span fontWeight={700} color={colors.text}>{children}</Span>,
          em: ({ children }) => <Span fontStyle="italic" color={colors.text}>{children}</Span>,
          // Chakra's preflight strips list-style, and this map only ever restored the
          // INDENT (pl 18px) — so every bulleted answer in the product rendered as
          // indented text with no markers. A review's findings were the case that made
          // it obvious: nested lines floating under a heading, with nothing saying they
          // were a list. Restore the markers, and give a nested list its own so two
          // levels are distinguishable.
          ul: ({ children }) => (
            <Box as="ul" pl="20px" mb="8px"
                 css={{ listStyleType: 'disc', '& ul': { listStyleType: 'circle' } }}>
              {children}
            </Box>
          ),
          ol: ({ children }) => (
            <Box as="ol" pl="20px" mb="8px" css={{ listStyleType: 'decimal' }}>
              {children}
            </Box>
          ),
          // display:list-item is what actually paints the marker — Chakra's Box resets
          // display, so `as="li"` alone renders a plain block and the marker never shows.
          // A nested list needs to sit tight under its parent item, not float 8px away.
          li: ({ children }) => (
            <Box as="li" mb="4px"
                 css={{ display: 'list-item', '& > ul, & > ol': { marginTop: '4px', marginBottom: 0 } }}>
              {children}
            </Box>
          ),
          // INLINE code only. A fenced block never reaches here: `pre` below reads its
          // own child and renders it, so the block branch this map used to carry (an
          // unstyled <Code> inside the frame) is gone rather than dead.
          code: ({ children }) => (
            <Code
              textStyle="code"
              bg={colors.sectionBg}
              border={`1px solid ${colors.border}`}
              borderRadius="4px"
              px="5px"
              py="1px"
              color={colors.accent}
            >
              {children}
            </Code>
          ),
          // Three outcomes. A ```chart fence is a ChartBlock — and it owns its own frame,
          // so this one steps aside rather than wrapping a card in a code box. Any other
          // fence is a CodeFence (same frame, highlighted ink). Anything this cannot read
          // as a fence keeps today's plain frame, so an unexpected tree still renders.
          pre: ({ children }) => {
            const fence = readFence(children)
            if (fence?.className.includes('language-chart'))
              return (
                <Suspense fallback={<Box h="190px" />}>
                  <ChartBlock source={fence.code} />
                </Suspense>
              )
            if (fence) return <CodeFence code={fence.code.replace(/\n$/, '')} lang={fence.lang} />
            return (
              <Box
                as="pre"
                bg={colors.sectionBg}
                border={`1px solid ${colors.border}`}
                borderRadius="6px"
                px="12px"
                py="10px"
                overflowX="auto"
                mb="8px"
              >
                {children}
              </Box>
            )
          },
          blockquote: ({ children }) => (
            // 3px border.default on purpose: heavier AND darker than the trace's
            // 2px border.subtle rail, so the two rules can't be confused on the
            // boxless canvas (designer call).
            <Box
              as="blockquote"
              borderLeft="3px solid"
              borderColor="border.default"
              pl="10px"
              mb="8px"
              color={colors.muted}
              fontStyle="italic"
            >
              {children}
            </Box>
          ),
          hr: () => (
            <Box as="hr" border="none" borderTop={`1px solid ${colors.border}`} my="8px" />
          ),
          // Tables on the boxless canvas: border.subtle row hairlines + a bg.subtle
          // header row; wide tables scroll horizontally in their own container
          // (vertical scroll stays banned).
          table: ({ children }) => (
            <Box overflowX="auto" mb="8px">
              <Box as="table" w="100%" css={{ borderCollapse: 'collapse' }}>
                {children}
              </Box>
            </Box>
          ),
          th: ({ children }) => (
            <Box
              as="th"
              textAlign="left"
              bg="bg.subtle"
              px="10px"
              py="6px"
              borderBottom="1px solid"
              borderColor="border.subtle"
              fontWeight={700}
            >
              {children}
            </Box>
          ),
          td: ({ children }) => (
            <Box
              as="td"
              px="10px"
              py="6px"
              borderBottom="1px solid"
              borderColor="border.subtle"
            >
              {children}
            </Box>
          ),
        }}
      >
        {children}
      </ReactMarkdown>
    </Box>
  )
}
