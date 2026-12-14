// Home's "Ready-made agents": the real templates, by category; Use asks where it runs (on the app)
// and then opens the template's setup sheet.
import { useEffect, useState } from 'react'
import { Badge, Box, Button, Flex, Grid, Text } from '@varic/ui'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentScope, AgentTemplate } from '../../../../services/agentsLocalTypes'
import { extractError } from '../../../../utils/apiError'
import { fresh, peek } from '../agentsCache'
import { scopeKey } from '../agentScope'
import { CATEGORIES, NEED_LABEL, TRIGGER_LABEL } from '../TemplateGallery/labels'

interface ReadyMadeProps { scope: AgentScope; onUse: (key: string) => void }

export function ReadyMade({ scope, onUse }: ReadyMadeProps) {
  const key = `templates:${scopeKey(scope)}`
  const [templates, setTemplates] = useState(() => peek<AgentTemplate[]>(key) ?? null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    fresh(key, () => service.templates(scope)).then(t => { if (live) { setTemplates(t); setError('') } })
      .catch(e => { if (live) setError(extractError(e, 'Could not load the ready-made agents.')) })
    return () => { live = false }
  }, [key])
  return <Box as="section" aria-label="Ready-made agents" mt="12px">
    <Text as="h2" fontSize="18px" fontWeight={600} letterSpacing="-0.01em">Ready-made agents</Text>
    <Text fontSize="13.5px" color="fg.muted" mt="4px">What agents can do for you. Use one and you’ll pick where it runs first.</Text>
    {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    {!templates && !error && <Text fontSize="13px" color="fg.muted">Loading…</Text>}
    {CATEGORIES.map(c => {
      const rows = templates?.filter(t => t.category === c.key) ?? []
      return rows.length > 0 && <Box key={c.key}>
        <Flex align="baseline" gap="8px" mt="20px" mb="4px"><Text as="h3" fontSize="13.5px" fontWeight={600}>{c.title}</Text>
          <Text fontSize="12.5px" color="fg.muted">{c.blurb}</Text></Flex>
        {rows.map(t => <Grid key={t.key} templateColumns={{ base: '1fr auto', md: '200px minmax(0, 1fr) auto auto' }} columnGap="16px" rowGap="4px"
          alignItems="center" py="10px" borderTopWidth="1px" borderColor="border.subtle">
          <Text fontSize="14px" fontWeight={600}>{t.title}</Text>
          <Text fontSize="13px" color="fg.muted" truncate title={t.blurb} gridColumn={{ base: '1 / -1', md: 'auto' }} order={{ base: 3, md: 0 }}>{t.blurb}</Text>
          <Flex gap="6px" wrap="wrap" order={{ base: 4, md: 0 }} gridColumn={{ base: '1 / -1', md: 'auto' }}>
            {t.triggers.slice(0, 1).map(x => <Badge key={x.kind}>{TRIGGER_LABEL[x.kind]}</Badge>)}
            {t.missing.map(n => <Badge key={n} tone="warning">{NEED_LABEL[n]} · not set up</Badge>)}
          </Flex>
          <Button size="sm" variant="outline" aria-label={`Use ${t.title}`} onClick={() => onUse(t.key)}>Use</Button>
        </Grid>)}
      </Box>
    })}
  </Box>
}
