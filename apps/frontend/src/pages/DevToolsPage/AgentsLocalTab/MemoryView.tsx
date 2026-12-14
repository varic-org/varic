import { useCallback, useEffect, useState } from 'react'
import { Box, Button, Flex, Input, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentMemory, LocalAgent } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { Chevron, FileBox, HEAD, HINT, SkillRow } from './MemoryParts'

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
  const [skillsOpen, setSkillsOpen] = useState(true)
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
        <Text as="h3" {...HEAD}><Button variant="plain" gap="6px" aria-expanded={skillsOpen} onClick={() => setSkillsOpen(!skillsOpen)}>
          Skills · {skills.length}<Chevron open={skillsOpen} /></Button></Text>
        <Text {...HINT}>How to do a kind of task, the way you want it. Tidied each week: duplicates merged, stale ones archived.
          Add <Text as="span" fontFamily="mono">pinned: true</Text> to a skill’s front matter to keep it as it is.</Text>
        {skillsOpen && (skills.length
          ? <Box>{skills.map(s => <SkillRow key={s.path} skill={s} onSave={t => save(s.path, t)} />)}</Box>
          : <Text fontSize="13px" color="fg.muted">No skills yet. It saves one when it learns a task it repeats.</Text>)}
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
        <Box>{archived.map(s => <SkillRow key={s.path} skill={s} onSave={t => save(s.path, t)} />)}</Box>
      </Flex>}
    </Flex>
  </Box>
}
