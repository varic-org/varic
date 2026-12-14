// The Memory view's editors: a notes file with its size against its limit, and a skill as a row
// saying how many runs used it, that opens to edit it.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, Text, Textarea } from '@varic/ui'
import { ChevronRight, Pin } from '@varic/ui/icons'
import type { MemorySkill } from '../../../services/agentsLocalTypes'

export const HEAD = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.muted' } as const
export const HINT = { fontSize: '13px', color: 'fg.muted', lineHeight: '1.5' } as const

export const kb = (n: number) => `${(n / 1024).toFixed(1)} KB`
export const usedLabel = (n: number) => `Used ${n} time${n === 1 ? '' : 's'}`
/** What counts against a notes file's limit: its text without the § lines between entries. */
export const notesSize = (text: string) => text.trim().replace(/\n[ \t]*§[ \t]*(?=\n)/g, '').length

export function Chevron({ open }: { open: boolean }) {
  return <Box as="span" display="flex" transition="transform 0.15s" transform={open ? 'rotate(90deg)' : undefined}><ChevronRight size={14} /></Box>
}

export function FileBox({ title, file, hint, text, limit, onSave }: { title: string; file: string; hint: string; text: string; limit: number; onSave: (t: string) => Promise<void> }) {
  const [draft, setDraft] = useState(text)
  useEffect(() => { setDraft(text) }, [text])
  const size = notesSize(draft)
  const over = size > limit
  return <Flex as="section" direction="column" gap="6px">
    <Flex align="baseline" gap="8px"><Text as="h3" {...HEAD}>{title}</Text><Text fontFamily="mono" fontSize="11.5px" color="fg.muted">{file}</Text>
      <Text fontSize="12px" color={over ? 'danger.solid' : 'fg.muted'} ml="auto" title={`${size} of ${limit} characters`}>{kb(size)} of {kb(limit)}</Text></Flex>
    <Text {...HINT}>{hint}{over && ' Over the limit: a chat gets only the start.'}</Text>
    <Textarea aria-label={title} minH="96px" resize="vertical" fontFamily="mono" fontSize="12.5px" lineHeight="1.6" bg="bg.canvas"
      placeholder="Empty" value={draft} onChange={e => setDraft(e.target.value)} />
    {draft !== text && <Flex gap="8px" justify="flex-end"><Button size="sm" variant="ghost" onClick={() => setDraft(text)}>Discard</Button>
      <Button size="sm" onClick={() => void onSave(draft)}>Save</Button></Flex>}
  </Flex>
}

export function SkillRow({ skill, onSave }: { skill: MemorySkill; onSave: (t: string | null) => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(skill.text)
  const [sure, setSure] = useState(false)
  useEffect(() => { setDraft(skill.text) }, [skill.text])
  const about = skill.description || 'No description: it will not know when to use this.'
  return <Box borderTopWidth="1px" borderColor="border.subtle">
    <Flex align="center" gap="8px" py="8px">
      <Button variant="ghost" h="auto" p="0" flex="1" minW="0" justifyContent="flex-start" fontWeight="normal" gap="8px" title={about}
        aria-expanded={open} onClick={() => { setOpen(!open); setSure(false) }}>
        <Chevron open={open} />
        <Text as="span" fontFamily="mono" fontSize="13px" fontWeight={500} truncate>{skill.name}</Text>
        <Text as="span" fontSize="12px" color="fg.muted" whiteSpace="nowrap">{usedLabel(skill.used)} · {kb(skill.size)}</Text>
      </Button>
      {skill.pinned && <Box color="accent.solid" display="flex" title="Pinned: the weekly tidy leaves it as it is" aria-label="Pinned"><Pin size={14} /></Box>}
    </Flex>
    {open && <Flex direction="column" gap="6px" pb="12px" pl="22px">
      <Text fontSize="12.5px" color="fg.muted">{about}</Text>
      <Textarea aria-label={skill.name} minH="120px" resize="vertical" fontFamily="mono" fontSize="12.5px" lineHeight="1.6" bg="bg.canvas"
        value={draft} onChange={e => setDraft(e.target.value)} />
      <Flex gap="8px" align="center">
        {sure ? <><Text fontSize="12.5px">Delete {skill.name}?</Text>
          <Button size="sm" variant="ghost" onClick={() => setSure(false)}>Keep</Button>
          <Button size="sm" variant="danger" onClick={() => void onSave(null)}>Delete</Button></>
          : <Button size="sm" variant="link" color="danger.solid" onClick={() => setSure(true)}>Delete…</Button>}
        <Box flex="1" />
        <Button size="sm" disabled={draft === skill.text} onClick={() => void onSave(draft)}>Save</Button>
      </Flex>
    </Flex>}
  </Box>
}
