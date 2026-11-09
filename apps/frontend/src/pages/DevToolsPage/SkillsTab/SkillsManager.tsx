import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import type { ChangeEvent } from 'react'
import { Box, Flex, Text, colors, MarkdownEditor } from '../../../design-system'
import { Button, Input, Modal, ModalHeader, ModalTitle, ModalBody, ModalCloseButton } from '@varic/ui'
import { Wrench } from '@varic/ui/icons'
import { EmptyState } from '../../../design-system/components/EmptyState'
import { skillService } from '../../../services/skillService'
import type { Skill, SkillScope } from '../../../services/skillService'
import { ReturnsEditor, parseShape, serializeShape } from '../ReturnsEditor'
import type { Shape } from '../ReturnsEditor'

const BLANK = { name: '', description: '', body: '' }
const BLANK_SHAPE: Shape = { mode: 'text' }

// The workspace's reusable skills list + markdown editor. Rendered full-tab by SkillsTab and
// inside a full-screen modal (SkillsModal) from the workflow builder, which names the workspace
// through its project.
type SkillsWhere = { projectId: number; workspaceId?: never } | { workspaceId: number; projectId?: never }

export default function SkillsManager({ projectId, workspaceId, onChange }: SkillsWhere & { onChange?: () => void }) {
  const scope = useMemo<SkillScope>(() => projectId !== undefined ? { project_id: projectId } : { workspace_id: workspaceId }, [projectId, workspaceId])
  const [skills, setSkills] = useState<Skill[]>([])
  const [selId, setSelId] = useState<number | null>(null)
  const [draft, setDraft] = useState(BLANK)
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmingDelete, setConfirmingDelete] = useState(false)
  // What the skill hands back. Held as its own draft so it round-trips: the editor used
  // to PUT {name, description, body} only, and the endpoint read the missing field as
  // "clear it" — so renaming a lens silently stopped it being a reviewer (R167).
  const [shape, setShape] = useState<Shape>(BLANK_SHAPE)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback(() => {
    skillService.list(scope).then(setSkills).catch(() => setSkills([]))
  }, [scope])
  useEffect(() => { load() }, [load])

  const openSkill = (s: Skill) => { setSelId(s.id); setDraft({ name: s.name, description: s.description, body: s.body }); setShape(parseShape(s.returns)); setDirty(false); setError(''); setConfirmingDelete(false) }
  const newSkill = () => { setSelId(null); setDraft(BLANK); setShape(BLANK_SHAPE); setDirty(false); setError(''); setConfirmingDelete(false) }
  const edit = (patch: Partial<typeof BLANK>) => { setDraft(d => ({ ...d, ...patch })); setDirty(true) }

  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    if (!f) return
    const reader = new FileReader()
    reader.onload = async () => {
      // upload = immediately create the skill so it lands in the list, then open it
      const name = f.name.replace(/\.(md|markdown)$/i, '')
      setBusy(true); setError('')
      try {
        const saved = await skillService.create({ ...scope, name, description: '', body: String(reader.result) })
        load(); openSkill(saved); onChange?.()
      } catch {
        setError('Could not upload the skill.')
      } finally { setBusy(false) }
    }
    reader.readAsText(f)
    e.target.value = ''
  }

  const save = async () => {
    if (!draft.name.trim()) { setError('Give the skill a name.'); return }
    setBusy(true); setError('')
    try {
      const payload = { ...scope, name: draft.name.trim(), description: draft.description,
                        body: draft.body, returns: serializeShape(shape) }
      const saved = selId ? await skillService.update(selId, payload) : await skillService.create(payload)
      setSelId(saved.id); setDirty(false); load(); onChange?.()
    } catch {
      setError('Could not save the skill.')
    } finally { setBusy(false) }
  }

  const remove = async () => {
    if (!selId) { newSkill(); return }
    setConfirmingDelete(false)
    await skillService.remove(selId).catch(() => {})
    newSkill(); load(); onChange?.()
  }

  return (
    <Flex h="100%" overflow="hidden">
      {/* list */}
      <Box w="240px" borderRight={`1px solid ${colors.border}`} overflow="auto" flexShrink={0}>
        <Flex px="14px" py="12px" align="center" justify="space-between" borderBottom={`1px solid ${colors.border}`}>
          <Text fontSize="13px" fontWeight={700} color={colors.text}>Skills</Text>
          <Flex gap="6px">
            <Button variant="outline" fontSize="11px" px="8px" py="4px" h="auto" onClick={() => fileRef.current?.click()}>⬆ Upload</Button>
            <Button variant="solid" fontSize="11px" px="8px" py="4px" h="auto" onClick={newSkill}>+ New</Button>
          </Flex>
        </Flex>
        <Input ref={fileRef} type="file" accept=".md,.markdown,text/markdown" display="none" onChange={onFile} />
        {skills.length === 0 && (
          <EmptyState
            compact
            icon={<Wrench size={28} strokeWidth={1.5} />}
            title="No skills yet"
            description="Upload a .md or click + New."
          />
        )}
        {skills.map(s => (
          <Box key={s.id} onClick={() => openSkill(s)} cursor="pointer" px="14px" py="11px"
            borderBottom={`1px solid ${colors.border}`} bg={selId === s.id ? colors.sectionBg : 'transparent'}>
            <Text fontSize="13px" fontWeight={600} color={colors.text}>{s.name}</Text>
            <Text fontSize="11px" color={colors.muted} mt="2px" lineClamp={1}>{s.description || `${s.body.length} chars`}</Text>
          </Box>
        ))}
      </Box>

      {/* editor */}
      <Box flex="1" overflow="auto" p="20px">
        <Text fontSize="11px" letterSpacing="0.05em" textTransform="uppercase" color={colors.muted} fontWeight={700} mb="12px">
          {selId ? 'Edit skill' : 'New skill'}
        </Text>
        <Flex gap="12px" mb="14px" wrap="wrap">
          <Box flex="1" minW="200px">
            <Text fontSize="11px" letterSpacing="0.04em" textTransform="uppercase" color={colors.muted} fontWeight={700} mb="6px">Name</Text>
            <Input value={draft.name} onChange={e => edit({ name: e.target.value })} placeholder="e.g. Security review" w="100%" />
          </Box>
          <Box flex="2" minW="240px">
            <Text fontSize="11px" letterSpacing="0.04em" textTransform="uppercase" color={colors.muted} fontWeight={700} mb="6px">Description</Text>
            <Input value={draft.description} onChange={e => edit({ description: e.target.value })} placeholder="One line on what this skill does" w="100%" />
          </Box>
        </Flex>
        <Text fontSize="11px" letterSpacing="0.04em" textTransform="uppercase" color={colors.muted} fontWeight={700} mb="6px">Skill (markdown)</Text>
        <Box mb="14px">
          <MarkdownEditor value={draft.body} onChange={v => edit({ body: v ?? '' })} height={360} />
        </Box>
        <ReturnsEditor value={shape} onChange={s => { setShape(s); setDirty(true) }} />
        {error && <Text fontSize="12px" color="#dc2626" mb="10px">{error}</Text>}
        <Flex gap="8px">
          <Button variant="solid" fontSize="13px" px="16px" py="9px" h="auto" loading={busy} disabled={busy || !dirty} onClick={save}>
            {selId ? 'Save changes' : 'Create skill'}</Button>
          {selId && (confirmingDelete ? (
            <Flex align="center" gap="6px">
              <Text fontSize="12px" color={colors.muted}>Delete skill?</Text>
              <Button variant="danger" fontSize="13px" px="14px" py="9px" h="auto" onClick={remove}>Confirm</Button>
              <Button variant="outline" fontSize="13px" px="14px" py="9px" h="auto" onClick={() => setConfirmingDelete(false)}>Cancel</Button>
            </Flex>
          ) : (
            <Button variant="outline" fontSize="13px" px="16px" py="9px" h="auto" color={colors.riskOff} onClick={() => setConfirmingDelete(true)}>Delete</Button>
          ))}
        </Flex>
      </Box>
    </Flex>
  )
}

// Full-screen modal wrapper — opened from the agent node so building a workflow
// isn't lost. Closing returns to the builder; onClose can refresh the skill list.
export function SkillsModal({ projectId, open, onClose }: { projectId: number; open: boolean; onClose: () => void }) {
  return (
    <Modal open={open} onOpenChange={o => { if (!o) onClose() }} size="full">
      <ModalHeader>
        <ModalTitle>Skills</ModalTitle>
        <ModalCloseButton />
      </ModalHeader>
      <ModalBody p="0">
        <Box h="76vh"><SkillsManager projectId={projectId} /></Box>
      </ModalBody>
    </Modal>
  )
}
