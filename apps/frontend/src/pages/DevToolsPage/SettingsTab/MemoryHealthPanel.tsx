// ReasoningBank memory health: the verdict banner, the two hero metrics, the stat
// strip and the top-lessons table. Read-only — it only ever GETs the stats.

import { useState, useEffect } from 'react'
import { Box, Flex, Grid, Text, Badge } from '@varic/ui'
import type { BadgeTone } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { ReasoningBankStats, ReasoningBankTopLesson } from '../../../services/devtoolsService'

// Memory-health scoring thresholds.
const MIN_SIGNAL = 10        // surfaced lessons (hit_total) needed before we score
const POISON_OK = 0.10       // recurrence at/below this is healthy
const POISON_BAD = 0.25      // recurrence above this is a review-worthy problem
const USEFUL_GOOD = 0.60     // usefulness at/above this is strong
const USEFUL_OK = 0.40       // usefulness at/above this is promising

const KIND_DOT: Record<string, string> = { avoid: 'danger.solid', prefer: 'success.solid', fact: 'info.solid' }
const KIND_BADGE_TONE: Record<string, BadgeTone> = { avoid: 'danger', prefer: 'success', fact: 'info' }
const KIND_LABEL: Record<string, string> = { avoid: 'Avoid', prefer: 'Prefer', fact: 'Fact' }

function pct(v: number): number {
  return Math.round(v * 100)
}

function usefulnessTone(v: number): string {
  if (v >= USEFUL_GOOD) return 'success.solid'
  if (v >= USEFUL_OK) return 'warning.solid'
  return 'fg.muted'
}

function recurrenceTone(v: number): string {
  if (v <= POISON_OK) return 'success.solid'
  if (v <= POISON_BAD) return 'warning.solid'
  return 'danger.solid'
}

type Verdict = { word: string; tone: BadgeTone; badgeVariant: 'subtle' | 'outline'; summary: string }

function computeVerdict(s: ReasoningBankStats): Verdict {
  if (s.hit_total < MIN_SIGNAL) {
    return {
      word: 'Learning',
      tone: 'neutral',
      badgeVariant: 'subtle',
      summary: 'Still gathering evidence — needs about 10 surfaced lessons before the scores mean anything.',
    }
  }
  if (s.recurred_rate <= POISON_OK && s.usefulness >= USEFUL_GOOD) {
    return {
      word: 'Healthy',
      tone: 'success',
      badgeVariant: 'subtle',
      summary: 'Recalled lessons are landing and almost never recur. Safe to switch this project to On.',
    }
  }
  if (s.recurred_rate <= POISON_OK && s.usefulness >= USEFUL_OK) {
    return {
      word: 'Promising',
      tone: 'success',
      badgeVariant: 'outline',
      summary: 'Low recurrence and decent usefulness. Trending toward On — give it a bit more signal first.',
    }
  }
  if (s.recurred_rate > POISON_OK && s.recurred_rate <= POISON_BAD) {
    return {
      word: 'Watch',
      tone: 'warning',
      badgeVariant: 'subtle',
      summary: 'Some recalled lessons are recurring. Keep it in Shadow and watch the recurrence rate before turning it On.',
    }
  }
  if (s.recurred_rate > POISON_BAD) {
    return {
      word: 'Review',
      tone: 'danger',
      badgeVariant: 'subtle',
      summary: 'Recalled lessons are recurring too often — the memory may be misleading runs. Review the top lessons before turning it On.',
    }
  }
  return {
    word: 'Inconclusive',
    tone: 'neutral',
    badgeVariant: 'subtle',
    summary: 'Recurrence is low but usefulness is weak — the signal is mixed. Keep it in Shadow for now.',
  }
}

function MetricBar({ value, tone, label }: { value: number; tone: string; label: string }) {
  return (
    <Box
      role="img"
      aria-label={label}
      h="6px"
      mt="10px"
      borderRadius="3px"
      bg="bg.hover"
      overflow="hidden"
    >
      <Box h="100%" w={`${pct(value)}%`} bg={tone} borderRadius="3px" />
    </Box>
  )
}

function HeroCard({
  title,
  hint,
  value,
  tone,
  caption,
  ariaLabel,
  scored,
}: {
  title: string
  hint: string
  value: number
  tone: string
  caption: string
  ariaLabel: string
  scored: boolean
}) {
  return (
    <Box p="14px 16px" borderRadius="8px" border="1px solid" borderColor="border.default" bg="bg.subtle">
      <Flex align="baseline" justify="space-between" gap="8px">
        <Text textStyle="label" color="fg.default">{title}</Text>
        <Text textStyle="caption" color="fg.muted">{hint}</Text>
      </Flex>
      <Text fontSize="28px" lineHeight="1.1" fontWeight="600" mt="8px" color={scored ? tone : 'fg.muted'}>
        {scored ? `${pct(value)}%` : '—'}
      </Text>
      {scored ? (
        <MetricBar value={value} tone={tone} label={ariaLabel} />
      ) : (
        <Box h="6px" mt="10px" borderRadius="3px" bg="bg.hover" />
      )}
      <Text textStyle="caption" color="fg.muted" mt="8px">
        {scored ? caption : 'needs ~10 surfaced lessons to score'}
      </Text>
    </Box>
  )
}

function TopLessonRow({ lesson }: { lesson: ReasoningBankTopLesson }) {
  const dot = KIND_DOT[lesson.kind] ?? 'fg.muted'
  const kindWord = KIND_LABEL[lesson.kind] ?? lesson.kind
  const hit = lesson.hit_count
  const helped = lesson.helped_count
  const miss = lesson.miss_count
  const neutral = Math.max(0, hit - helped - miss)
  return (
    <Grid
      templateColumns="20px 1fr 64px 96px 56px"
      gap="10px"
      alignItems="center"
      p="8px 12px"
      borderTop="1px solid"
      borderColor="border.default"
      _hover={{ bg: 'bg.hover' }}
    >
      <Box w="8px" h="8px" borderRadius="full" bg={dot} title={kindWord} aria-label={kindWord} />
      <Box minW="0">
        <Text textStyle="bodySmall" color="fg.default" title={lesson.title} whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis">
          {lesson.title}
        </Text>
        {lesson.agent && (
          <Text textStyle="caption" color="fg.muted" whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis">
            {lesson.agent}
          </Text>
        )}
      </Box>
      <Text textStyle="caption" color="fg.muted" textAlign="right">{pct(lesson.confidence)}%</Text>
      <Box>
        {hit === 0 ? (
          <Box h="6px" borderRadius="3px" bg="bg.hover" />
        ) : (
          <Flex h="6px" borderRadius="3px" overflow="hidden" bg="bg.hover">
            <Box h="100%" w={`${(helped / hit) * 100}%`} bg="success.solid" />
            <Box h="100%" w={`${(neutral / hit) * 100}%`} bg="bg.hover" />
            <Box h="100%" w={`${(miss / hit) * 100}%`} bg="danger.solid" />
          </Flex>
        )}
        <Text textStyle="caption" color="fg.muted" mt="4px">{hit === 0 ? '—' : `${helped}/${hit}`}</Text>
      </Box>
      <Text textStyle="caption" color="fg.default" textAlign="right">{hit}</Text>
    </Grid>
  )
}

function StatTile({ label, value, caption }: { label: string; value: string; caption: string }) {
  return (
    <Box p="12px 14px" borderRight="1px solid" borderColor="border.default">
      <Text textStyle="caption" color="fg.muted">{label}</Text>
      <Text fontSize="20px" fontWeight="600" color="fg.default" mt="2px">{value}</Text>
      <Text textStyle="caption" color="fg.muted" mt="2px">{caption}</Text>
    </Box>
  )
}

function MemoryHealthPanel({ projectId }: { projectId: number }) {
  const [stats, setStats] = useState<ReasoningBankStats | null>(null)
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(false)
    devtoolsService.getReasoningBankStats(projectId)
      .then(s => { if (alive) setStats(s) })
      .catch(() => { if (alive) setError(true) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [projectId])

  const heading = (
    <>
      <Text textStyle="label" color="fg.muted" mb="4px">Memory health</Text>
      <Text textStyle="bodySmall" color="fg.muted" mb="16px" lineHeight="1.5">
        How well this project&apos;s learned lessons are performing. Use it to decide whether to move from Shadow to On.
      </Text>
    </>
  )

  if (loading) {
    return (
      <Box mt="24px">
        {heading}
        <Box h="56px" borderRadius="8px" bg="bg.subtle" mb="12px" />
        <Grid templateColumns="1fr 1fr" gap="12px" mb="12px">
          <Box h="118px" borderRadius="8px" bg="bg.subtle" />
          <Box h="118px" borderRadius="8px" bg="bg.subtle" />
        </Grid>
        <Box h="72px" borderRadius="8px" bg="bg.subtle" mb="12px" />
        <Box h="120px" borderRadius="8px" bg="bg.subtle" />
      </Box>
    )
  }

  if (error || !stats) {
    return (
      <Box mt="24px">
        {heading}
        <Box p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid">
            Couldn&apos;t load memory health. Refresh to try again.
          </Text>
        </Box>
      </Box>
    )
  }

  if (stats.mode === 'off') {
    return (
      <Box mt="24px">
        {heading}
        <Box p="14px 16px" borderRadius="8px" border="1px solid" borderColor="border.default" bg="bg.subtle">
          <Text textStyle="bodySmall" color="fg.muted">
            ReasoningBank is Off — no lessons recorded. Switch to Shadow to start learning.
          </Text>
        </Box>
      </Box>
    )
  }

  if (stats.total === 0) {
    return (
      <Box mt="24px">
        {heading}
        <Box p="14px 16px" borderRadius="8px" border="1px solid" borderColor="border.default" bg="bg.subtle">
          <Text textStyle="label" color="fg.default" mb="2px">Learning…</Text>
          <Text textStyle="bodySmall" color="fg.muted">
            No lessons distilled yet. Run a few tickets and check back.
          </Text>
        </Box>
      </Box>
    )
  }

  const scored = stats.hit_total >= MIN_SIGNAL
  const verdict = computeVerdict(stats)
  const verdictBg = `${verdict.tone}.subtle`

  return (
    <Box mt="24px">
      {heading}

      <Flex
        align="center"
        gap="12px"
        p="12px 16px"
        borderRadius="8px"
        border="1px solid"
        borderColor={`${verdict.tone}.solid`}
        bg={verdictBg}
        mb="14px"
      >
        <Badge tone={verdict.tone} variant={verdict.badgeVariant}>{verdict.word}</Badge>
        <Text textStyle="bodySmall" color="fg.default" lineHeight="1.45">{verdict.summary}</Text>
      </Flex>

      <Grid templateColumns="1fr 1fr" gap="12px" mb="14px">
        <HeroCard
          title="Usefulness"
          hint="higher is better"
          value={stats.usefulness}
          tone={usefulnessTone(stats.usefulness)}
          caption={`helped ${stats.helped_total} of ${stats.hit_total} surfaced`}
          ariaLabel={`Usefulness ${scored ? pct(stats.usefulness) : 0} percent`}
          scored={scored}
        />
        <HeroCard
          title="Recurrence"
          hint="lower is better"
          value={stats.recurred_rate}
          tone={recurrenceTone(stats.recurred_rate)}
          caption={`recurred ${stats.miss_total} of ${stats.hit_total}`}
          ariaLabel={`Recurrence ${scored ? pct(stats.recurred_rate) : 0} percent`}
          scored={scored}
        />
      </Grid>

      <Grid
        templateColumns="repeat(4, 1fr)"
        borderRadius="8px"
        border="1px solid"
        borderColor="border.default"
        overflow="hidden"
        mb="14px"
      >
        <StatTile label="Active" value={`${stats.active}`} caption={`active · ${stats.retired} retired`} />
        <StatTile label="Avg confidence" value={`${pct(stats.avg_confidence)}%`} caption="across active lessons" />
        <StatTile label="Last 7 days" value={`+${stats.created_last_7d}`} caption="new this week" />
        <Box p="12px 14px">
          <Text textStyle="caption" color="fg.muted" mb="6px">By kind</Text>
          <Flex gap="6px" wrap="wrap">
            {(['avoid', 'prefer', 'fact'] as const).map(k => (
              <Badge key={k} tone={KIND_BADGE_TONE[k]} variant="outline">
                {KIND_LABEL[k]} {stats.by_kind[k] ?? 0}
              </Badge>
            ))}
          </Flex>
        </Box>
      </Grid>

      <Box borderRadius="8px" border="1px solid" borderColor="border.default" overflow="hidden">
        <Grid
          templateColumns="20px 1fr 64px 96px 56px"
          gap="10px"
          alignItems="center"
          p="8px 12px"
          bg="bg.muted"
        >
          <Box />
          <Text textStyle="caption" color="fg.muted">Lesson</Text>
          <Text textStyle="caption" color="fg.muted" textAlign="right">Conf</Text>
          <Text textStyle="caption" color="fg.muted">Track record</Text>
          <Text textStyle="caption" color="fg.muted" textAlign="right">Hits</Text>
        </Grid>
        {stats.top_lessons.length === 0 ? (
          <Box p="12px" borderTop="1px solid" borderColor="border.default">
            <Text textStyle="bodySmall" color="fg.muted">No surfaced lessons yet.</Text>
          </Box>
        ) : (
          stats.top_lessons.map((l, i) => <TopLessonRow key={i} lesson={l} />)
        )}
      </Box>
    </Box>
  )
}

export { MemoryHealthPanel }
