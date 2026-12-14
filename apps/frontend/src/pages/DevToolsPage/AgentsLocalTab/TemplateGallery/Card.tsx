import { Badge, Button, Flex, Text } from '@varic/ui'
import { ChevronRight, Plus } from '@varic/ui/icons'
import type { AgentTemplate } from '../../../../services/agentsLocalTypes'
import { NEED_LABEL, TRIGGER_LABEL } from './labels'

const CARD = {
  variant: 'outline', h: 'auto', minH: '132px', p: '16px', borderRadius: '14px', bg: 'bg.canvas', textAlign: 'left',
  display: 'flex', flexDirection: 'column', alignItems: 'stretch', justifyContent: 'flex-start', gap: '8px', fontWeight: 'normal',
  _hover: { borderColor: 'accent.solid', bg: 'bg.subtle' },
} as const

export function TemplateCard({ template, onPick }: { template: AgentTemplate; onPick: () => void }) {
  return <Button {...CARD} minH="0" p="14px 16px" borderRadius="12px" flexDirection="row" alignItems="center" gap="14px" onClick={onPick}>
    <Flex direction="column" flex="1" minW="0" gap="2px">
      <Text fontSize="14px" fontWeight={600}>{template.title}</Text>
      <Text fontSize="13px" color="fg.muted" lineHeight="1.5" whiteSpace="normal">{template.blurb}</Text>
    </Flex>
    <Flex gap="6px" wrap="wrap" justify="flex-end" flexShrink={0} maxW="45%">
      {template.triggers.map(t => <Badge key={t.kind} variant="outline">{TRIGGER_LABEL[t.kind]}</Badge>)}
      {template.needs.map(n => <Badge key={n} tone={template.missing.includes(n) ? 'warning' : 'neutral'}>
        {NEED_LABEL[n]}{template.missing.includes(n) ? ' · not set up' : ''}</Badge>)}
    </Flex>
    <ChevronRight size={16} aria-hidden />
  </Button>
}

export function BlankCard({ onPick }: { onPick: () => void }) {
  return <Button {...CARD} minH="0" flexDirection="row" alignItems="center" gap="16px" p="20px" onClick={onPick}>
    <Flex align="center" justify="center" w="40px" h="40px" flexShrink={0} borderRadius="10px" bg="accent.subtle" color="accent.solid"><Plus size={20} aria-hidden /></Flex>
    <Flex direction="column" flex="1" minW="0" gap="3px">
      <Text fontSize="16px" fontWeight={600}>Start blank</Text>
      <Text fontSize="13px" color="fg.muted" whiteSpace="normal">Name it and say what it does. You set the rest on its page, right next to the chat.</Text>
    </Flex>
    <ChevronRight size={16} aria-hidden />
  </Button>
}
