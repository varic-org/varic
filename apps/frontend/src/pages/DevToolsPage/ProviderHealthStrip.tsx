import { useEffect, useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Bot, GitBranch } from '@varic/ui/icons'
import { devtoolsService } from '../../services'
import type { CredentialStatus } from '../../services/devtoolsService'
import { connectionService } from '../../services/connectionService'
import type { Connection } from '../../services/connectionTypes'
import { COPY, accessInUse, chipView } from '../../components/ClaudeAccess/claudeAccess'
import { providerLabel } from '../../components/ModelPicker/catalog'
import { NO_AI, chipLabel, chipOpens, keyChips, showsClaude } from './providerHealth'

function HealthChip({
  label,
  ok,
  muted,
  title,
  onClick,
}: {
  label: string
  /** What hovering says, where it is more than the label and a verdict. */
  title?: string
  ok: boolean
  muted?: boolean
  onClick: () => void
}) {
  return (
    <Button
      variant="ghost"
      onClick={onClick}
      h="24px"
      minH="24px"
      px="8px"
      borderRadius="999px"
      border="1px solid"
      borderColor={ok ? 'border.subtle' : 'warning.solid'}
      bg={ok ? 'bg.surface' : 'warning.subtle'}
      color={ok ? 'fg.muted' : 'fg.default'}
      fontSize="11px"
      fontWeight={650}
      display="inline-flex"
      alignItems="center"
      gap="6px"
      opacity={muted ? 0.72 : 1}
      title={title ?? (ok ? `${label} connected` : `${label} needs attention`)}
      _hover={{ bg: ok ? 'bg.hover' : 'warning.subtle', color: 'fg.default' }}
    >
      <Box w="6px" h="6px" borderRadius="full" bg={ok ? 'success.solid' : 'warning.solid'} flexShrink={0} />
      {label}
    </Button>
  )
}

export function ProviderHealthStrip({
  projectId,
  isLocal,
  onOpenIntegrations,
  onOpenProviders,
  onOpenModels,
  onOpenHarness,
}: {
  projectId: number
  isLocal: boolean
  /** R294: every affordance that offers to FIX a credential lands on the surface that
   *  holds it. GitHub lives in Integrations... */
  onOpenIntegrations: () => void
  /** ...and every model account (Claude, OpenAI, Gemini) in Settings → AI providers... */
  onOpenProviders: () => void
  /** ...and the project's own server, under My model in its Settings › AI, where it is tested. */
  onOpenModels?: () => void
  /** ...and no AI at all in Settings → AI, where the project's AI is chosen. */
  onOpenHarness: () => void
}) {
  const [status, setStatus] = useState<CredentialStatus | null>(null)
  const [failed, setFailed] = useState(false)
  // Only read where the project spends a subscription token: the one thing the status
  // cannot say about it is that a run refused it.
  const [claudeRow, setClaudeRow] = useState<Connection | null>(null)
  useEffect(() => {
    let active = true
    setStatus(null)
    setFailed(false)
    setClaudeRow(null)
    devtoolsService.getCredentialStatus(projectId)
      .then(s => {
        if (!active) return
        setStatus(s)
        if (accessInUse(s) !== 'subscription' || !s.subscription_set) return
        connectionService.list(projectId, 'anthropic')
          .then(rows => { if (active) setClaudeRow(rows.find(r => r.acts) ?? rows[0] ?? null) })
          .catch(() => {})
      })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [projectId])

  if (failed) {
    return (
      <Button
        variant="ghost"
        onClick={onOpenIntegrations}
        h="24px"
        minH="24px"
        px="8px"
        borderRadius="999px"
        border="1px solid"
        borderColor="warning.solid"
        bg="warning.subtle"
        color="fg.default"
        fontSize="11px"
        fontWeight={650}
      >
        AI status unavailable
      </Button>
    )
  }

  if (!status) {
    return (
      <Flex align="center" gap="6px" color="fg.muted" fontSize="11px">
        <Bot size={12} />
        <Text as="span">Checking AI access...</Text>
      </Flex>
    )
  }

  const providerKeys = status.provider_keys_set ?? []
  // The chip follows how the project pays for Claude and has one name.
  const inUse = accessInUse(status)
  const chosen = inUse ? chipView(inUse, status, claudeRow) : null
  const claudeOk = chosen ? chosen.ok : isLocal
    ? Boolean(status.subscription_set || status.anthropic_valid)
    : Boolean(status.anthropic_valid)
  // The vendors this project's AI runs on, as the server resolved them: one chip each.
  const vendors = status.harness_providers ?? []
  const claudeShown = showsClaude(vendors)
  const chips = keyChips(vendors, providerKeys, Boolean(status.endpoint_ready))
  const githubOk = Boolean(status.github_valid)
  const allOk = vendors.length > 0 && (claudeOk || !claudeShown) && chips.every(c => c.ok) && githubOk
  const open = { harness: onOpenHarness, models: onOpenModels ?? onOpenProviders, providers: onOpenProviders }

  return (
    <Flex align="center" gap="5px" wrap="wrap">
      <Flex align="center" gap="5px" color="fg.muted" fontSize="11px" display={{ base: 'none', lg: 'flex' }}>
        <Bot size={12} />
        <Text as="span" fontWeight={650}>AI</Text>
      </Flex>
      {claudeShown && (
        <HealthChip label={chosen ? COPY.chip : isLocal ? 'Claude login' : 'Claude key'} title={chosen?.title}
          ok={claudeOk} muted={allOk} onClick={onOpenProviders} />
      )}
      {vendors.length === 0 && <HealthChip label={NO_AI} ok={false} onClick={open[chipOpens(null)]} />}
      {chips.map(c => (
        <HealthChip key={c.vendor} label={chipLabel(c.vendor, providerLabel)} ok={c.ok} muted={allOk}
          onClick={open[chipOpens(c.vendor)]} />
      ))}
      <Button
        variant="ghost"
        onClick={onOpenIntegrations}
        h="24px"
        minH="24px"
        px="8px"
        borderRadius="999px"
        border="1px solid"
        borderColor={githubOk ? 'border.subtle' : 'warning.solid'}
        bg={githubOk ? 'bg.surface' : 'warning.subtle'}
        color={githubOk ? 'fg.muted' : 'fg.default'}
        fontSize="11px"
        fontWeight={650}
        display={{ base: githubOk ? 'none' : 'inline-flex', xl: 'inline-flex' }}
        alignItems="center"
        gap="6px"
        opacity={allOk ? 0.72 : 1}
        title={githubOk ? 'GitHub connected' : 'GitHub needs attention'}
        _hover={{ bg: githubOk ? 'bg.hover' : 'warning.subtle', color: 'fg.default' }}
      >
        <GitBranch size={12} />
        <Box w="6px" h="6px" borderRadius="full" bg={githubOk ? 'success.solid' : 'warning.solid'} flexShrink={0} />
        GitHub
      </Button>
    </Flex>
  )
}
