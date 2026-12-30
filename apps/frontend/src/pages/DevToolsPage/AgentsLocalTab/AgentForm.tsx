// A new agent's setup, the center of its page: already made (Start blank or a ready-made agent's
// Use), it asks its name and "What should it do?", with lines to add. Its model, where it works and
// runs, what starts it and what it can touch are in the inspector on the right.
import { useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { Box, Button, Flex, Input, Text, Textarea } from '@varic/ui'
import { PanelRight, Plus, Sparkles } from '@varic/ui/icons'
import type { AgentInput, LocalAgent } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { EVERY } from './sourceAccess'
import { INSPECTOR_ID } from './AgentHeader'
import { AI_PANEL_ID } from './AiCreate'
import type { FormValues } from './AiCreate/useAiCreate'

export const STARTERS = ['Post the result in #eng.', 'Ask me before pushing, deleting or paying for anything.',
  'Keep it under 10 bullet points.', 'If a step fails, say which one and why.', 'Link every PR or file you used.']

/** Adds `line` on a line of its own after what is there. */
export const addLine = (text: string, line: string) => `${text.replace(/\s+$/, '')}${text.trim() ? '\n' : ''}${line}`

/** What Start blank makes: a name and where it lives; the rest is set on its page. */
export const blankAgent = (name: string, projectId: number, workspaceId: number | null | undefined): AgentInput => ({
  name, instructions: '', model: '', provider: '', project_id: projectId || null, workspace_id: workspaceId ?? null, box_id: null,
  tools: ['read', 'ls', 'find', 'grep'], workdir: '', effort: '', network: true, rules: [], proactive: '', proactive_tz: '', repos: [], sources: EVERY })

const token = (name: string) => `var(--chakra-colors-${name})`
// Indigo, violet, pink, teal. A wide button shows mostly two opposite sides of the turn, so opposites differ most.
const HUES = ['brand-solid', 'type-frontend-solid', 'type-gateway-solid', 'type-server-solid', 'brand-solid']
// The app's one rotation keyframe turns a gradient behind a border-shaped mask, so only the
// compositor works and the button's own box never changes.
const RING = {
  position: 'absolute', inset: '-1px', p: '1.5px', borderRadius: 'inherit', overflow: 'hidden', pointerEvents: 'none', transition: 'opacity 0.15s',
  maskImage: 'linear-gradient(black, black), linear-gradient(black, black)', maskClip: 'content-box, border-box', maskComposite: 'exclude',
  _before: { content: '""', position: 'absolute', top: '50%', left: '50%', w: '200px', h: '200px', m: '-100px', borderRadius: 'full',
    bgImage: `conic-gradient(${HUES.map(token).join(', ')})` },
} as const

/** The moving gradient border of Create via AI; still and softer while its panel is open. */
const GradientRing = ({ open }: { open: boolean }) => <Box as="span" aria-hidden="true" {...RING} opacity={open ? 0.6 : 1}
  css={{ '&::before': { animation: `ui-spin 5s linear infinite ${open ? 'paused' : 'running'}` },
    '@media (prefers-reduced-motion: reduce)': { '&::before': { animation: 'none' } } }} />

interface AgentFormProps {
  agent: LocalAgent
  details: boolean
  onDetails: () => void
  /** Saves its name and instructions; `start` also runs it once now. Throws what the server said. */
  onSave: (patch: { name: string; instructions: string }, start: boolean) => Promise<void>
  /** Saves the name alone, when its box loses focus, so the setup can be left without losing it. */
  onRename?: (name: string) => Promise<void>
  onCancel: () => void
  /** Create via AI: its panel, and the button that opens it (focus returns there). `applying`: it is
   *  filling the setup in, so nothing ends the setup until it is done. */
  ai?: { open: boolean; applying: boolean; onToggle: () => void; button: RefObject<HTMLButtonElement> }
  /** Values put in from outside (an applied draft); `n` changes each time. */
  fill?: Partial<FormValues> & { n: number }
  onChange?: (values: FormValues) => void
}

export function AgentForm({ agent, details, onDetails, onSave, onRename, onCancel, ai, fill, onChange }: AgentFormProps) {
  const [name, setName] = useState(fill?.name ?? agent.name)
  const [instructions, setInstructions] = useState(fill?.instructions ?? agent.instructions)
  useEffect(() => {
    if (fill?.name !== undefined) setName(fill.name)
    if (fill?.instructions !== undefined) setInstructions(fill.instructions)
  }, [fill?.n])
  useEffect(() => { onChange?.({ name, instructions }) }, [name, instructions])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const held = busy || !!ai?.applying
  const area = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { area.current?.focus() }, [])
  const question = `What should ${name.trim() || 'this agent'} do?`
  const save = async (start: boolean) => {
    setBusy(true)
    setError('')
    try { await onSave({ name: name.trim() || 'Untitled agent', instructions: instructions.trim() }, start) }
    catch (e) { setError(extractError(e, 'Could not save the agent.')) }
    finally { setBusy(false) }
  }
  const named = useRef(agent.name)
  const rename = async () => {
    const next = name.trim()
    if (!onRename || !next || next === named.current) return
    setError('')
    try { await onRename(next); named.current = next }
    catch (e) { setError(extractError(e, 'Could not save the name.')) }
  }
  return <>
    <Flex align="center" gap="10px" pl="32px" pr="24px" h="60px" flexShrink={0} borderBottomWidth="1px" borderColor="border.subtle">
      <Text as="h1" fontSize="20px" fontWeight={600} letterSpacing="-0.01em">Set up</Text>
      <Box flex="1" />
      {ai && <Button ref={ai.button} size="sm" variant="outline" aria-expanded={ai.open} aria-controls={ai.open ? AI_PANEL_ID : undefined}
        position="relative" borderColor="transparent" bg={ai.open ? 'accent.subtle' : undefined} onClick={ai.onToggle}><GradientRing open={ai.open} /><Sparkles size={14} />Create via AI</Button>}
      <Button size="sm" variant="ghost" disabled={held} onClick={onCancel}>Cancel</Button>
      <Button size="sm" variant="ghost" w="30px" h="30px" minW="30px" p="0" aria-label={details ? 'Hide capabilities' : 'Show capabilities'} aria-expanded={details}
        aria-controls={INSPECTOR_ID} color={details ? 'accent.solid' : 'fg.muted'} bg={details ? 'accent.subtle' : undefined} onClick={onDetails}><PanelRight size={16} /></Button>
    </Flex>
    <Box flex="1" minH="0" overflowY="auto" p="32px">
      <Box maxW="720px" mx="auto">
        <Flex as="label" align="center" gap="10px" fontSize="12.5px" fontWeight={600} color="fg.muted">Name
          <Input aria-label="Name" flex="1" maxW="320px" h="32px" fontSize="14px" fontWeight={500} placeholder="Name it" value={name} disabled={busy}
            onChange={e => setName(e.target.value)} onBlur={() => rename()} /></Flex>
        <Text as="h2" mt="24px" mb="6px" fontSize="24px" fontWeight={600} letterSpacing="-0.01em">{question}</Text>
        <Text mb="14px" fontSize="13.5px" color="fg.muted">The goal, the limits, how to report back.</Text>
        <Textarea ref={area} aria-label={question} rows={10} w="100%" borderRadius="10px" px="16px" py="14px" fontSize="15px" lineHeight="1.6"
          value={instructions} disabled={busy} placeholder="Each morning, read the commits since yesterday and write a short summary grouped by area."
          onChange={e => setInstructions(e.target.value)} />
        <Text mt="14px" mb="6px" fontSize="12.5px" color="fg.muted">Add a line</Text>
        <Flex gap="8px" wrap="wrap">
          {STARTERS.map(l => <Button key={l} size="sm" variant="outline" h="28px" px="10px" borderRadius="full" fontSize="12.5px" fontWeight={500} disabled={busy}
            onClick={() => setInstructions(t => addLine(t, l))}><Plus size={12} />{l}</Button>)}
        </Flex>
        {error && <Text role="alert" mt="16px" fontSize="13px" color="danger.solid">{error}</Text>}
        <Flex align="center" gap="10px" mt="28px" wrap="wrap">
          <Button h="38px" px="20px" fontSize="15px" disabled={held || !instructions.trim()} onClick={() => void save(true)}>{busy ? 'Saving…' : 'Save and start'}</Button>
          <Button h="38px" px="16px" fontSize="15px" variant="ghost" disabled={held} onClick={() => void save(false)}>Skip for now</Button>
          <Text fontSize="12.5px" color="fg.muted">When it runs, what it can touch and its model are on the right.</Text>
        </Flex>
      </Box>
    </Box>
  </>
}
