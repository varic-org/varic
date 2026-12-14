// An agent's name and instructions, edited in the center of its page and saved together. Edits not
// yet saved are kept while you look elsewhere (another tab or agent), until Save or Discard.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, Input, Text, Textarea } from '@varic/ui'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { LocalAgent } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { peek, remember } from './agentsCache'
import { agentKey } from './agentScope'

interface Draft { name: string; instructions: string }

interface InstructionsEditorProps {
  agent: LocalAgent
  onSaved: (agent: LocalAgent) => void
  onClose: () => void
}

export function InstructionsEditor({ agent, onSaved, onClose }: InstructionsEditorProps) {
  const key = agentKey('instructions-draft', agent)
  const [kept] = useState(() => peek<Draft | null>(key) ?? null)
  const [name, setName] = useState(kept?.name ?? agent.name)
  const [instructions, setInstructions] = useState(kept?.instructions ?? agent.instructions)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const general = agent.name === 'General'
  const changed = name.trim() !== agent.name || instructions.trim() !== agent.instructions
  useEffect(() => { remember(key, changed ? { name, instructions } : null) }, [key, changed, name, instructions])
  const discard = () => { remember(key, null); onClose() }
  const save = async () => {
    setBusy(true)
    setError('')
    try { onSaved(await service.updateAgent(agent.id, { name: name.trim(), instructions: instructions.trim() })); remember(key, null); onClose() }
    catch (e) { setError(extractError(e, 'Could not save the instructions.')) }
    finally { setBusy(false) }
  }
  return <Flex direction="column" gap="12px" px="32px" py="20px" maxW="760px">
    {kept && changed && <Text role="status" fontSize="13px" color="fg.muted">Your unsaved changes are kept. Save them, or Discard.</Text>}
    <Flex align="center" gap="10px">
      <Text fontSize="13px" color="fg.muted" w="48px" aria-hidden>Name</Text>
      <Input size="sm" maxW="320px" aria-label="Name" value={name} disabled={busy || general} onChange={e => setName(e.target.value)} />
    </Flex>
    <Box>
      <Text fontSize="15px" fontWeight={600} mb="6px">What should {name.trim() || 'this agent'} do?</Text>
      <Textarea aria-label="Instructions" rows={10} fontSize="14.5px" lineHeight="1.6" value={instructions} disabled={busy}
        placeholder="Each morning, read the commits since yesterday and write a short summary grouped by area."
        onChange={e => setInstructions(e.target.value)} />
      <Text fontSize="12px" color="fg.muted" mt="6px">The goal, the limits, how to report back.</Text>
    </Box>
    {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    <Flex gap="8px">
      <Button disabled={busy || !changed || !name.trim()} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button>
      <Button variant="ghost" disabled={busy} onClick={changed ? discard : onClose}>{changed ? 'Discard' : 'Cancel'}</Button>
    </Flex>
  </Flex>
}
