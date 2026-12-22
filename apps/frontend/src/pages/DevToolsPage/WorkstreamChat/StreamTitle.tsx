import { useState } from 'react'
import { Box, Button, Flex, Input, Text } from '@varic/ui'
import { Check, GitBranch, Pencil } from '@varic/ui/icons'
import { devtoolsService } from '../../../services'
import type { Stream } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'

/** The workstream's name, renamed in place (a pencil shows on hover or focus), and the branch
 *  its code is on, which a click copies. */
export function StreamTitle({ stream, projectId, onRenamed }: { stream: Stream; projectId: number; onRenamed: () => Promise<void> }) {
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)
  const save = async () => {
    const name = (draft ?? '').trim()
    if (!name || name === stream.name) { setDraft(null); return }
    setSaving(true)
    setError('')
    try { await devtoolsService.renameStream(stream.id, name, projectId); await onRenamed(); setDraft(null) }
    catch (e) { setError(extractError(e, 'Could not rename the workstream.')) }
    finally { setSaving(false) }
  }
  const copy = () => void navigator.clipboard.writeText(stream.base_branch).then(() => {
    setCopied(true)
    window.setTimeout(() => setCopied(false), 1500)
  }).catch(() => {})
  return <Flex align="center" gap="10px" minW="0">
    {draft !== null ? <Flex align="center" gap="6px" minW="0">
      <Input autoFocus size="sm" h="28px" w="260px" maxW="40vw" value={draft} disabled={saving} aria-label="Workstream name" maxLength={120}
        onChange={e => setDraft(e.target.value)} onBlur={() => void save()}
        onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); void save() } else if (e.key === 'Escape') { setError(''); setDraft(null) } }} />
      {error && <Text role="alert" fontSize="12px" color="danger.solid" truncate>{error}</Text>}
    </Flex> : <Flex role="group" className="group" aria-label={stream.name} align="center" gap="2px" minW="0">
      <Text as="h1" fontSize="14px" fontWeight={600} truncate title={stream.name}>{stream.name}</Text>
      <Button variant="ghost" size="sm" px="4px" h="24px" minW="24px" color="fg.muted" opacity={0} _groupHover={{ opacity: 1 }} _focusVisible={{ opacity: 1 }}
        aria-label="Rename this workstream" title="Rename" onClick={() => { setError(''); setDraft(stream.name) }}><Pencil size={13} /></Button>
    </Flex>}
    {stream.base_branch && <Button variant="ghost" size="sm" h="22px" minH="22px" px="6px" gap="4px" borderRadius="5px" flexShrink={1} minW="0" color="fg.muted"
      _hover={{ bg: 'bg.hover', color: 'fg.default' }} title="Your code is on this branch. Click to copy its name." aria-label={`Branch ${stream.base_branch}. Copy its name`} onClick={copy}>
      <Box as="span" flexShrink={0} display="inline-flex">{copied ? <Check size={12} /> : <GitBranch size={12} />}</Box>
      <Text as="span" truncate fontFamily="mono" fontSize="11.5px" fontWeight={400}>{copied ? 'Copied' : stream.base_branch}</Text>
    </Button>}
  </Flex>
}
