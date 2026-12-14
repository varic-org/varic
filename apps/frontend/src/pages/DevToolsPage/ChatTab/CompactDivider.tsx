import React, { useId, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { MarkdownLink } from '../../../design-system/components/MarkdownLink'
import { Box, Flex, Span, Text, Code, Button } from '@varic/ui'
import { ChevronDown } from '@varic/ui/icons'
import { colors } from '../../../design-system'

// ─── Compact divider ─────────────────────────────────────────────────────────

export const compactLabel = (expanded: boolean) => `Conversation compressed · ${expanded ? 'hide' : 'show'} summary`

export const CompactDivider = React.memo(function CompactDivider({ summary }: { summary: string }) {
  const [expanded, setExpanded] = useState(false)
  const summaryId = useId()
  return (
    <Box mb="14px">
      <Flex align="center" gap="8px" mb="6px">
        <Box flex="1" h="1px" bg={colors.border} />
        <Button
          variant="plain"
          onClick={() => setExpanded(e => !e)}
          aria-expanded={expanded}
          aria-controls={summaryId}
          fontFamily="body"
          fontSize="11px"
          fontWeight={600}
          color="fg.muted"
          _hover={{ color: 'fg.default' }}
          display="inline-flex"
          alignItems="center"
          gap="4px"
          bg="transparent"
          border={`1px solid ${colors.border}`}
          borderRadius="4px"
          px="8px"
          py="2px"
          cursor="pointer"
          whiteSpace="nowrap"
          flexShrink={0}
        >
          {compactLabel(expanded)}
          <Box as="span" display="inline-flex" aria-hidden="true" transform={expanded ? 'rotate(180deg)' : undefined}>
            <ChevronDown size={12} />
          </Box>
        </Button>
        <Box flex="1" h="1px" bg={colors.border} />
      </Flex>
      {expanded && (
        <Box
          id={summaryId}
          bg={colors.sectionBg}
          border={`1px solid ${colors.border}`}
          borderRadius="8px"
          px="14px"
          py="10px"
          mb="4px"
        >
          <Text
            fontFamily="body"
            fontSize="11px"
            fontWeight={600}
            color="fg.muted"
            mb="8px"
          >
            Summary of earlier conversation
          </Text>
          <Box fontFamily="body" fontSize="13px" color={colors.text} lineHeight="1.6" wordBreak="break-word" className="md-bubble">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: MarkdownLink,
                p: ({ children }) => <Box as="p" mb="6px">{children}</Box>,
                h1: ({ children }) => <Text as="h1" fontFamily="body" fontSize="14px" fontWeight={700} color={colors.text} mb="6px">{children}</Text>,
                h2: ({ children }) => <Text as="h2" fontFamily="body" fontSize="14px" fontWeight={700} color={colors.text} mb="6px">{children}</Text>,
                h3: ({ children }) => <Text as="h3" fontFamily="body" fontSize="13px" fontWeight={600} color={colors.text} mb="4px">{children}</Text>,
                strong: ({ children }) => <Span fontWeight={700} color={colors.text}>{children}</Span>,
                ul: ({ children }) => <Box as="ul" pl="16px" mb="6px">{children}</Box>,
                ol: ({ children }) => <Box as="ol" pl="16px" mb="6px">{children}</Box>,
                li: ({ children }) => <Box as="li" mb="2px">{children}</Box>,
                code: ({ children }) => <Code textStyle="codeSmall" bg={colors.cardBg} borderRadius="3px" px="4px" py="1px" color={colors.accent}>{children}</Code>,
              }}
            >
              {summary}
            </ReactMarkdown>
          </Box>
        </Box>
      )}
    </Box>
  )
})
