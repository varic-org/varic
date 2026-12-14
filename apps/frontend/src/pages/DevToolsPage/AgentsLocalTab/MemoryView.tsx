import { useCallback, useEffect, useState } from 'react'
import { Box, Button, Flex, Input, Text, Textarea } from '@varic/ui'
import { Pin, TriangleAlert } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentMemory, LocalAgent, MemorySkill } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'

const HEAD = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.muted' } as const
const HINT = { fontSize: '13px', color: 'fg.muted', lineHeight: '1.5' } as const

export function MemoryView({ agent, onStarted }: { agent: LocalAgent; onStarted: (session: number) => void }) {
  const [mem, setMem] = useState<AgentMemory | null>(null)
  const [error, setError] = useState('')
  const [what, setWhat] = useState('')
  const load = useCallback(async () => {
    try { setMem(await service.memory(agent.id)); setError('') } catch (e) { setError(extractError(e, 'Could not read its memory.')) }
  }, [agent.id])
  useEffect(() => { void load() }, [load])
  const save = async (path: string, text: string | null) => {
    try { setMem(await service.editMemory(agent.id, path, text)); setError('') } catch (e) { setError(extractError(e, 'Could not save.')) }
  }
  const settle = async (pid: number, approve: boolean) => {
    try { setMem(await service.settleMemory(agent.id, pid, approve)); setError('') }
    catch (e) { setError(extractError(e, 'Could not save.')); void load() }
  }
  const [busy, setBusy] = useState(false)
  const teach = async () => {
    if (busy || !what.trim()) return
    setBusy(true)
    try { const r = await service.learn(agent.id, what.trim()); setWhat(''); onStarted(r.session) }
    catch (e) { setError(extractError(e, 'Could not start learning.')) }
    finally { setBusy(false) }
  }
  if (!mem) return <Text px="32px" py="16px" color={error ? 'danger.solid' : 'fg.muted'}>{error || 'Loading memory…'}</Text>
  const skills = mem.skills.filter(s => !s.archived)
  const archived = mem.skills.filter(s => s.archived)
  return <Box flex="1" minH="0" overflowY="auto" position="relative" px="32px" pt="20px" pb="32px">
    <Flex direction="column" gap="22px" maxW="760px">
      <Text {...HINT}>What {agent.name} keeps across all its chats and scheduled runs. A chat gets the notes and people when it starts;
        skills load only when a task needs one. It writes these itself as it learns, and reviews every 10 turns of a chat.
        Entries are separated by a line holding only §.
        Your changes reach it at its next message.</Text>
      {error && <Flex role="alert" align="center" gap="10px" p="12px 14px" borderWidth="1px" borderColor="danger.solid/30" bg="danger.subtle"
        borderRadius="10px" fontSize="13px" color="danger.solid"><TriangleAlert size={16} /><Text flex="1">{error}</Text></Flex>}
      {mem.pending.length > 0 && <Flex direction="column" gap="8px">
        <Text as="h3" {...HEAD}>Waiting for you · {mem.pending.length}</Text>
        <Text {...HINT}>Its reviews add notes and new skills on their own. Any other change they make, and any change that names a new outside site or reads like an attack, waits here until you approve it.</Text>
        {mem.pending.map(p => <Flex key={p.id} direction="column" gap="6px" borderWidth="1px" borderRadius="10px" px="12px" py="10px">
          <Text fontSize="13.5px" whiteSpace="pre-wrap">{p.what}</Text>
          {p.new_text && <Box as="pre" fontFamily="mono" fontSize="12px" bg="bg.canvas" p="8px" borderRadius="6px" maxH="200px"
            overflow="auto" whiteSpace="pre-wrap">{p.new_text}</Box>}
          <Flex gap="8px"><Button size="sm" onClick={() => void settle(p.id, true)}>Approve</Button>
            <Button size="sm" variant="ghost" onClick={() => void settle(p.id, false)}>Reject</Button></Flex>
        </Flex>)}
      </Flex>}
      <FileBox title="Notes" file="MEMORY.md" hint="Conventions and facts about this project that every chat needs." text={mem.notes}
        limit={mem.limits['MEMORY.md']} onSave={t => save('MEMORY.md', t)} />
      <FileBox title="People" file="PEOPLE.md" hint="Anything about one person, by name and Slack id when known: role, time zone, how they want things." text={mem.people}
        limit={mem.limits['PEOPLE.md']} onSave={t => save('PEOPLE.md', t)} />
      <Flex direction="column" gap="8px">
        <Text as="h3" {...HEAD}>Skills · {skills.length}</Text>
        <Text {...HINT}>How to do a kind of task, the way you want it. Tidied each week: duplicates merged, stale ones archived.
          Add <Text as="span" fontFamily="mono">pinned: true</Text> to a skill’s front matter to keep it as it is.</Text>
        {!skills.length && <Text fontSize="13.5px" color="fg.muted">None yet.</Text>}
        {skills.map(s => <SkillRow key={s.path} skill={s} onSave={t => save(s.path, t)} />)}
        <Text as="h3" {...HEAD} mt="14px">Teach it something</Text>
        <Flex gap="8px">
          <Input flex="1" aria-label="What to learn" placeholder="Teach it something: how you deploy, a folder, a page, what you just did"
            value={what} disabled={busy} onChange={e => setWhat(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && !e.nativeEvent.isComposing && !e.repeat) void teach() }} />
          <Button variant="outline" disabled={busy || !what.trim()} onClick={() => void teach()}>Learn</Button>
        </Flex>
      </Flex>
      {archived.length > 0 && <Flex direction="column" gap="8px">
        <Text as="h3" {...HEAD}>Archived · {archived.length}</Text>
        {archived.map(s => <SkillRow key={s.path} skill={s} onSave={t => save(s.path, t)} />)}
      </Flex>}
    </Flex>
  </Box>
}

function FileBox({ title, file, hint, text, limit, onSave }: { title: string; file: string; hint: string; text: string; limit: number; onSave: (t: string) => Promise<void> }) {
  const [draft, setDraft] = useState(text)
  useEffect(() => { setDraft(text) }, [text])
  const size = draft.trim().replace(/\n[ \t]*§[ \t]*(?=\n)/g, '').length
  const over = size > limit
  return <Flex direction="column" gap="6px">
    <Flex align="baseline" gap="8px"><Text as="h3" {...HEAD}>{title}</Text><Text fontFamily="mono" fontSize="11px" color="fg.muted">{file}</Text>
      <Text fontSize="12px" color={over ? 'danger.solid' : 'fg.muted'} ml="auto">{size} / {limit}</Text></Flex>
    <Text {...HINT}>{hint}{over && ' Over the limit: a chat gets only the start.'}</Text>
    <Textarea aria-label={title} minH="96px" resize="vertical" fontFamily="mono" fontSize="13px" bg="bg.canvas"
      placeholder="Empty" value={draft} onChange={e => setDraft(e.target.value)} />
    {draft !== text && <Flex gap="8px"><Button size="sm" onClick={() => void onSave(draft)}>Save</Button>
      <Button size="sm" variant="ghost" onClick={() => setDraft(text)}>Discard</Button></Flex>}
  </Flex>
}

function SkillRow({ skill, onSave }: { skill: MemorySkill; onSave: (t: string | null) => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(skill.text)
  const [sure, setSure] = useState(false)
  useEffect(() => { setDraft(skill.text) }, [skill.text])
  return <Box borderWidth="1px" borderRadius="10px" px="12px" py="10px">
    <Button variant="ghost" h="auto" p="0" w="100%" justifyContent="flex-start" textAlign="left" fontWeight="normal" onClick={() => setOpen(!open)}>
      <Flex direction="column" minW="0" gap="2px">
        <Text fontSize="14px" fontWeight={500}>{skill.pinned && <Pin size={12} />} {skill.name}</Text>
        <Text fontSize="12.5px" color="fg.muted" truncate>{skill.description || 'No description: it will not know when to use this.'}</Text>
      </Flex>
    </Button>
    {open && <Flex direction="column" gap="8px" mt="10px">
      <Textarea aria-label={`${skill.name} skill`} minH="180px" resize="vertical" fontFamily="mono" fontSize="13px" bg="bg.canvas"
        value={draft} onChange={e => setDraft(e.target.value)} />
      <Flex gap="8px" align="center">
        {draft !== skill.text && <Button size="sm" onClick={() => void onSave(draft)}>Save</Button>}
        {sure ? <><Text fontSize="13px">Delete this skill?</Text>
          <Button size="sm" variant="outline" colorPalette="red" onClick={() => void onSave(null)}>Delete</Button>
          <Button size="sm" variant="ghost" onClick={() => setSure(false)}>Keep</Button></>
          : <Button size="sm" variant="ghost" ml="auto" onClick={() => setSure(true)}>Delete…</Button>}
      </Flex>
    </Flex>}
  </Box>
}
