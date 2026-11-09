import { Badge, Button, Flex, Text } from '@varic/ui'
import { Plus } from '@varic/ui/icons'
import type { AgentTemplate } from '../../../../services/agentsLocalTypes'
import { NEED_LABEL, TRIGGER_LABEL } from './labels'

const CARD = {
  variant: 'outline', h: 'auto', minH: '132px', p: '16px', borderRadius: '14px', bg: 'bg.canvas', textAlign: 'left',
  display: 'flex', flexDirection: 'column', alignItems: 'stretch', justifyContent: 'flex-start', gap: '8px', fontWeight: 'normal',
  _hover: { borderColor: 'accent.solid', bg: 'bg.subtle' },
} as const

export function TemplateCard({ template, onPick }: { template: AgentTemplate; onPick: () => void }) {
  return <Button {...CARD} onClick={onPick}>
    <Text fontSize="15px" fontWeight={600}>{template.title}</Text>
    <Text fontSize="13px" color="fg.muted" lineHeight="1.5" whiteSpace="normal">{template.blurb}</Text>
    <Flex gap="6px" wrap="wrap" mt="auto" pt="4px">
      {template.triggers.map(t => <Badge key={t.kind} variant="outline">{TRIGGER_LABEL[t.kind]}</Badge>)}
      {template.needs.map(n => <Badge key={n} tone={template.missing.includes(n) ? 'warning' : 'neutral'}>
        {NEED_LABEL[n]}{template.missing.includes(n) ? ' · not set up' : ''}</Badge>)}
    </Flex>
  </Button>
}

export function BlankCard({ onPick }: { onPick: () => void }) {
  return <Button {...CARD} borderStyle="dashed" bg="transparent" minH="96px" justifyContent="center" alignItems="center" onClick={onPick}>
    <Plus size={20} aria-hidden />
    <Text fontSize="15px" fontWeight={600}>Start blank</Text>
    <Text fontSize="13px" color="fg.muted" whiteSpace="normal" textAlign="center">Write the instructions yourself.</Text>
  </Button>
}
