import { Box, Code, Span } from '@varic/ui'
import { colors } from '../../../design-system'
import { highlight, type TokenKind } from './highlight'

// A fenced code block, highlighted. The frame is unchanged from the map it came out of
// (bg.subtle ground, 1px hairline, radius 6, its own horizontal scroll); only the ink
// inside it is new.
//
// FOUR KINDS, THREE TOKENS. There are exactly three ink colours in this design system,
// so strings and numbers share one ("literal") and a keyword separates on WEIGHT rather
// than on a fourth hue that no palette defines. Everything is a `var(--color-*)`, so a
// block looks right in light, dark, classic and iris without a second theme to maintain.
export function CodeFence({ code, lang }: { code: string; lang?: string }) {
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
      <Code textStyle="code" display="block" bg="transparent" p="0" color={colors.text} whiteSpace="pre">
        {highlight(code, lang).map((token, i) => (
          <Span key={i} {...INK[token.kind]}>{token.text}</Span>
        ))}
      </Code>
    </Box>
  )
}

const INK: Record<TokenKind, { color: string; fontWeight?: number; fontStyle?: string }> = {
  plain: { color: colors.text },
  comment: { color: colors.muted, fontStyle: 'italic' },
  literal: { color: colors.accent },
  keyword: { color: colors.text, fontWeight: 650 },
}
