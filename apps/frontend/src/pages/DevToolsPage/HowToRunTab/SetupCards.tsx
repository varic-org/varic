import type { ReactNode } from 'react'
import { Box, Button, Code, Flex, Text } from '@varic/ui'
import { Check, CircleAlert, TriangleAlert } from '@varic/ui/icons'
import { planTitle } from './setupCopy'
import { EARLIER_NEXT, EARLIER_TITLE } from './setupConversation'
import { SETUP_QUEUED } from './unwatchedCopy'
import type { PlanRow } from './setupCopy'

// The thread's four verdict cards. Each one borrows the chrome of a chat card that
// already exists and changes exactly what it has to:
//
//  · SetupPlanCard      — PlanCard's card, NOT PlanCard's single full-width <button>. A
//                         seven-row plan with per-row evidence is something you read, and
//                         wrapping it in one button makes every word a misfire.
//  · SetupStepFailedCard— MessageBubble's error role, which renders exactly one ghost
//                         Retry. This needs three actions and a caption, so it is built
//                         rather than bent, and it keeps role="alert" and the 3px gutter.
//  · SetupVerifyBand    — VerifyBand's band, promoted to a card (full border + radius) and
//                         with its body moved to fg.default: warning.solid on warning.subtle
//                         is 2.97:1 in the default palette, which is not a body colour.
//  · SetupSuccessCard   — ReviewCard's row, keeping its THREE-STATE RULE: the action is
//                         REPLACED by a sentence, never disabled.

const CARD = {
  bg: 'bg.surface',
  border: '1px solid',
  borderColor: 'border.default',
  borderRadius: '10px',
  px: '14px',
  py: '10px',
  mb: '24px',
} as const

export function SetupPlanCard({ rows, isLocal, worktree }: {
  rows: PlanRow[]
  isLocal: boolean
  /** 'in a worktree of main' — stated only when it is true. */
  worktree?: string
}) {
  if (!rows.length) return null
  return (
    <Box {...CARD} w="100%" maxW="100%">
      <Text fontFamily="body" fontSize="11px" color="fg.muted" lineHeight="1.4">
        Proposed steps · {rows.length}{worktree ? ` · ${worktree}` : ''}
      </Text>
      <Text fontFamily="body" fontSize="13px" fontWeight={650} color="fg.default" lineHeight="1.45" mb="8px">
        {planTitle(isLocal)}
      </Text>
      <Box as="ol" listStyleType="none" m="0" p="0">
        {rows.map(row => (
          <Box as="li" key={row.id} py="7px" borderTop="1px solid" borderTopColor="border.subtle">
            <Flex align="baseline" gap="8px" minW={0}>
              <Text as="span" fontFamily="body" fontSize="11px" color="fg.muted" flexShrink={0}>
                {row.n}
              </Text>
              <Code textStyle="codeSmall" bg="transparent" p="0" color="fg.default"
                whiteSpace="pre-wrap" wordBreak="break-word" minW={0}>{row.cmd}</Code>
            </Flex>
            {/* The evidence, pointing at the file that justified the step. A step with no
                `because` shows no line rather than a manufactured one. */}
            {row.because && (
              <Text fontFamily="body" fontSize="12px" color="fg.muted" lineHeight="1.45" ml="18px">
                because {row.because}
              </Text>
            )}
            {row.flags.length > 0 && (
              <Flex gap="6px" wrap="wrap" ml="18px" mt="3px">
                {row.flags.map(f => (
                  <Text key={f} as="span" fontFamily="body" fontSize="11px" color="fg.muted"
                    bg="bg.subtle" borderRadius="9999px" px="7px" py="1px">{f}</Text>
                ))}
              </Flex>
            )}
          </Box>
        ))}
      </Box>
    </Box>
  )
}

export interface SetupAction {
  label: string
  onClick: () => void
  primary?: boolean
}

export function SetupStepFailedCard({ title, detail, actions = [], caption }: {
  title: string
  detail: string
  actions?: SetupAction[]
  caption?: string
}) {
  return (
    <Box
      role="alert"
      bg="danger.subtle"
      borderLeft="3px solid"
      borderLeftColor="danger.solid"
      borderRadius="8px"
      px="12px"
      py="10px"
      mb="24px"
      w="100%"
      maxW="100%"
    >
      <Flex align="center" gap="6px">
        <Box as="span" display="inline-flex" color="danger.solid" flexShrink={0} aria-hidden="true">
          <TriangleAlert size={14} />
        </Box>
        {/* fg.default, not danger.solid: inside a tinted surface every sentence is the
            plain foreground. The gutter and the glyph carry the tone. */}
        <Text textStyle="bodySmall" color="fg.default" lineHeight="1.55" fontWeight={650}>
          {title}
        </Text>
      </Flex>
      {detail && (
        <Code display="block" textStyle="codeSmall" bg="transparent" p="0" mt="6px"
          color="fg.default" whiteSpace="pre-wrap" wordBreak="break-word">{detail}</Code>
      )}
      <ActionRow actions={actions} tone="danger" />
      {caption && (
        <Text fontFamily="body" fontSize="11px" color="fg.default" opacity={0.75} mt="8px">
          {caption}
        </Text>
      )}
    </Box>
  )
}

export function SetupVerifyBand({ title, body, note, actions }: {
  title: string
  body: string
  note?: string
  actions: SetupAction[]
}) {
  return (
    <Flex
      role="status"
      align="flex-start"
      gap="10px"
      px="12px"
      py="9px"
      mb="24px"
      w="100%"
      maxW="100%"
      bg="warning.subtle"
      border="1px solid"
      borderColor="warning.solid"
      borderRadius="8px"
      wrap="wrap"
    >
      <Box as="span" display="flex" color="warning.solid" pt="1px" flexShrink={0} aria-hidden="true">
        <CircleAlert size={15} />
      </Box>
      <Box flex="1" minW="200px">
        <Text fontSize="12px" fontWeight={700} color="fg.default">{title}</Text>
        <Text fontSize="12px" color="fg.default" lineHeight="1.45">{body}</Text>
        {note && (
          <Code display="block" textStyle="codeSmall" bg="transparent" p="0" mt="4px"
            color="fg.default" whiteSpace="pre-wrap">{note}</Code>
        )}
        <ActionRow actions={actions} tone="warning" />
      </Box>
    </Flex>
  )
}

export function SetupSuccessCard({ title, meta, action, replacedBy, children }: {
  title: string
  meta: string
  /** THE THREE-STATE RULE. When the action cannot be offered it is REPLACED by
   *  `replacedBy`, never rendered disabled: a dead button invites the hunt for the
   *  condition that would revive it, and here there is none the user can satisfy. */
  action?: SetupAction
  replacedBy?: string
  children?: ReactNode
}) {
  return (
    <Flex {...CARD} align="center" gap="10px" w="100%" maxW="100%">
      <Box as="span" display="inline-flex" color="success.solid" flexShrink={0} aria-hidden="true">
        <Check size={14} />
      </Box>
      <Box minW={0} flex="1">
        <Text fontFamily="body" fontSize="13px" fontWeight={650} color="fg.default" lineHeight="1.45">
          {title}
        </Text>
        {meta && (
          <Text fontFamily="body" fontSize="11px" color="fg.muted" lineHeight="1.4">{meta}</Text>
        )}
        {children}
        {!action && replacedBy && (
          <Text fontFamily="body" fontSize="12px" fontStyle="italic" color="accent.solid"
            lineHeight="1.45" mt="2px">{replacedBy}</Text>
        )}
      </Box>
      {action && (
        <Button
          variant="ghost"
          onClick={action.onClick}
          ml="auto"
          h="28px"
          minH="28px"
          px="11px"
          flexShrink={0}
          borderRadius="7px"
          border="1px solid"
          borderColor="border.default"
          bg="bg.canvas"
          color="fg.default"
          fontFamily="body"
          fontSize="11px"
          fontWeight={650}
          _hover={{ bg: 'bg.hover', borderColor: 'accent.solid' }}
        >
          {action.label}
        </Button>
      )}
    </Flex>
  )
}

/** R375's visible half: a terminal state always has something to press. */
export function ActionRow({ actions, tone }: { actions: SetupAction[]; tone?: 'danger' | 'warning' }) {
  if (!actions.length) return null
  return (
    <Flex gap="8px" mt="8px" wrap="wrap">
      {actions.map(a => (
        <Button
          key={a.label}
          variant={a.primary ? 'solid' : 'ghost'}
          size="sm"
          onClick={a.onClick}
          borderRadius="8px"
          fontSize="12px"
          fontWeight={600}
          color={a.primary ? undefined : tone === 'danger' ? 'danger.solid' : 'fg.default'}
        >
          {a.label}
        </Button>
      ))}
    </Flex>
  )
}

/** A press made while no box was connected (R425): nothing runs yet, so no spinner, no Stop.
 *  The Rulebook tab's off-card geometry — the same kind of nothing. */
export function QueuedCard({ reason }: { reason: string }) {
  return (
    <Box maxW="640px" border="1px solid" borderColor="border.default" borderRadius="8px"
      p="18px 20px" bg="bg.subtle" mb="20px">
      <Text textStyle="body" fontWeight={600} color="fg.default" mb="6px">{SETUP_QUEUED}</Text>
      {reason && <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6">{reason}</Text>}
    </Box>
  )
}

/** A setup file an older build left, with no runbook: what it is and what its check says now.
 *  Never an empty page over it (real e2e, 2026-09-28). */
export function EarlierSetupCard({ verdict }: { verdict: string }) {
  return (
    <Box border="1px solid" borderColor="border.default" borderRadius="8px" p="14px 16px" bg="bg.subtle" mb="24px">
      <Text textStyle="body" fontWeight={600} color="fg.default" mb="4px">{EARLIER_TITLE}</Text>
      <Text textStyle="bodySmall" color="fg.default" lineHeight="1.6">{verdict}</Text>
      <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6">{EARLIER_NEXT}</Text>
    </Box>
  )
}
