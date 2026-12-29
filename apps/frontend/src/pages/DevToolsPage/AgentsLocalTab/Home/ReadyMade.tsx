// Home's "Ready-made agents": the real templates as tiles led by the logo of where each one works, on
// a ground of their own so they never read as your agents. Use opens the template's setup sheet.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, Grid, Text, VendorMark } from '@varic/ui'
import { Check, FileText } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentScope, AgentTemplate } from '../../../../services/agentsLocalTypes'
import { extractError } from '../../../../utils/apiError'
import { fresh, peek } from '../agentsCache'
import { scopeKey } from '../agentScope'
import { NEED_LABEL, tileLine } from '../TemplateGallery/labels'

interface ReadyMadeProps {
  scope: AgentScope
  /** The templates your agents here were made from. */
  used: Set<string>
  onUse: (key: string) => void
}

function Tile({ template: t, used, onUse }: { template: AgentTemplate; used: boolean; onUse: () => void }) {
  // The app it works in says more than the AI login every one of them needs.
  const lacks = t.missing.find(n => n !== 'provider') ?? t.missing[0]
  return <Flex as="li" direction="column" p="22px 18px 20px" borderRadius="14px" bg="bg.surface">
    <Flex h="48px" align="center">{t.category === 'schedule' ? <FileText size={44} strokeWidth={1.6} aria-hidden />
      : <Box ml="-4px"><VendorMark id={t.category} size={52} tone="brand" /></Box>}</Flex>
    <Text as="h3" mt="14px" fontSize="17px" fontWeight={600} lineHeight="1.4">{t.title}</Text>
    <Text flex="1" mt="4px" minH="41px" fontSize="14px" lineHeight="1.45" color="fg.muted">{tileLine(t)}</Text>
    <Flex mt="16px" align="center" justify="space-between" gap="8px" wrap="wrap">
      <Button variant="outline" px="14px" aria-label={used ? `Use again: ${t.title}` : `Use ${t.title}`} onClick={onUse}>{used ? 'Use again' : 'Use'}</Button>
      {lacks ? <Text fontSize="13px" color="fg.muted">{NEED_LABEL[lacks]} not set up</Text>
        : used && <Flex align="center" gap="5px" fontSize="14px" fontWeight={500}><Box color="success.solid"><Check size={16} aria-hidden /></Box>In use</Flex>}
    </Flex>
  </Flex>
}

export function ReadyMade({ scope, used, onUse }: ReadyMadeProps) {
  const key = `templates:${scopeKey(scope)}`
  const [templates, setTemplates] = useState(() => peek<AgentTemplate[]>(key) ?? null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    fresh(key, () => service.templates(scope)).then(t => { if (live) { setTemplates(t); setError('') } })
      .catch(e => { if (live) setError(extractError(e, 'Could not load the ready-made agents.')) })
    return () => { live = false }
  }, [key])
  return <Box as="section" aria-label="Ready-made agents" flex="1" bg="accent.subtle">
    <Box maxW="1104px" mx="auto" px="32px" pt="28px" pb="36px">
      <Text as="h2" textStyle="h1" mb="16px">Ready-made agents</Text>
      {error && <Text role="alert" fontSize="14px" color="danger.solid">{error}</Text>}
      {!templates && !error && <Text fontSize="14px" color="fg.muted">Loading…</Text>}
      <Grid as="ul" listStyleType="none" templateColumns="repeat(auto-fit, minmax(min(220px, 100%), 1fr))" gap="14px">
        {templates?.map(t => <Tile key={t.key} template={t} used={used.has(t.key)} onUse={() => onUse(t.key)} />)}
      </Grid>
    </Box>
  </Box>
}
