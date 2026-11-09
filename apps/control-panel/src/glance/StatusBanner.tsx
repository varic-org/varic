import { Box, Flex, Text } from '@varic/ui'
import { colors } from '../design-system'
import type { BoxFleet, BoxAttentionItem } from '@varic/shared'

const HARD: ReadonlySet<BoxAttentionItem['severity']> = new Set(['failed', 'stale'])

interface BannerTheme {
  bg: string
  border: string
  color: string
  glyph: string
  headline: string
}

function bannerTheme(fleet: BoxFleet): BannerTheme {
  const attn = fleet.needs_attention
  const hardCount = attn.filter((a) => HARD.has(a.severity)).length

  if (hardCount > 0) {
    return {
      bg: colors.riskOffLight,
      border: `${colors.riskOff}55`,
      color: colors.riskOff,
      glyph: '▲',
      // The list's own count: "3 NEED ATTENTION" above "NEEDS ATTENTION (4)" is two answers.
      headline: `${attn.length} NEED${attn.length === 1 ? 'S' : ''} ATTENTION`,
    }
  }
  if (attn.length > 0) {
    // Only soft items (waiting) — amber tier, not red.
    return {
      bg: colors.warnLight,
      border: `${colors.warn}55`,
      color: colors.warn,
      glyph: '◆',
      headline: `${attn.length} WAITING`,
    }
  }
  return {
    bg: colors.riskOnLight,
    border: `${colors.riskOn}44`,
    color: colors.riskOn,
    glyph: '●',
    headline: 'ALL SYSTEMS UP',
  }
}

function freshnessText(lastSuccessAt: number | null, pollFailed: boolean, now: number): { text: string; stale: boolean } {
  if (lastSuccessAt === null) return { text: 'connecting…', stale: false }
  const age = Math.floor((now - lastSuccessAt) / 1000)
  if (pollFailed || age > 10) return { text: `⚠ stale — last update ${age}s ago`, stale: true }
  return { text: `updated ${age}s ago`, stale: false }
}

export default function StatusBanner({
  fleet,
  lastSuccessAt,
  pollFailed,
  now,
}: {
  fleet: BoxFleet | null
  lastSuccessAt: number | null
  pollFailed: boolean
  now: number
}) {
  if (!fleet) {
    return (
      <Box
        bg={colors.sectionBg}
        borderRadius="card"
        px="20px"
        py="14px"
        mb="24px"
        border="1px solid"
        borderColor={colors.border}
      >
        <Text textStyle="h2" fontSize="14px" color={colors.muted}>
          connecting…
        </Text>
      </Box>
    )
  }

  const t = bannerTheme(fleet)
  const fresh = freshnessText(lastSuccessAt, pollFailed, now)
  const n = fleet.boxes.length
  const subtext = `${n} box${n === 1 ? '' : 'es'} · ${fleet.needs_attention.length ? 'see below' : 'all healthy'}`
  const assertive = t.glyph === '▲'

  return (
    <Box
      role="status"
      aria-live={assertive ? 'assertive' : 'polite'}
      bg={t.bg}
      borderRadius="card"
      px="20px"
      py="14px"
      mb="24px"
      border="1px solid"
      borderColor={fresh.stale ? colors.riskOff : t.border}
    >
      <Flex align="center" justify="space-between" gap="16px">
        <Flex align="center" gap="12px" minW={0}>
          <Text as="span" fontSize="20px" lineHeight="1" color={t.color}>
            {t.glyph}
          </Text>
          <Box minW={0}>
            <Text
              textStyle="h2"
              fontSize="18px"
              fontWeight={700}
              letterSpacing="0.3px"
              color={t.color}
            >
              {t.headline}
            </Text>
            <Text textStyle="body" fontSize="12px" color={colors.muted}>
              {subtext}
            </Text>
          </Box>
        </Flex>
        <Text
          as="span"
          textStyle="code"
          fontSize="12px"
          color={fresh.stale ? colors.riskOff : colors.muted}
          whiteSpace="nowrap"
          flexShrink={0}
        >
          {fresh.text}
        </Text>
      </Flex>
    </Box>
  )
}
