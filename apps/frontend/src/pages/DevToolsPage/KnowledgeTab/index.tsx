import { useCallback, useEffect, useState } from 'react'
import { BookOpen, Brain, Plus } from '@varic/ui/icons'
import { Box, Flex, Text, Heading, Button } from '@varic/ui'
import { EmptyState } from '../../../design-system/components/EmptyState'
import { devtoolsService } from '../../../services'
import type { KnowledgeEntry } from '../../../services/devtoolsService'
import { KB_MAX_ENTRIES, KB_MAX_INJECT_CHARS } from '../../../services/devtoolsService'
import { CapMeter } from './CapMeter'
import { EntryEditor } from './EntryEditor'
import { EntryRow } from './EntryRow'
import { injectedChars } from './budget'
import { extractError } from '../../../utils/apiError'

function Pointer({
  icon, title, body, action, onOpen,
}: {
  icon: React.ReactNode
  title: string
  body: string
  action: string
  onOpen: () => void
}) {
  return (
    <Flex
      align="flex-start" gap="12px" p="12px 14px"
      borderRadius="8px" border="1px solid" borderColor="border.default" bg="bg.subtle"
    >
      <Box color="fg.muted" lineHeight="0" mt="2px">{icon}</Box>
      <Box flex="1" minW={0}>
        <Text textStyle="bodySmall" fontWeight={600} color="fg.default">{title}</Text>
        <Text textStyle="caption" color="fg.muted" mt="2px" lineHeight="1.5">{body}</Text>
      </Box>
      <Button variant="outline" size="sm" onClick={onOpen} flexShrink={0}>{action}</Button>
    </Flex>
  )
}

/**
 * Knowledge v1 — maintainer-authored product intent (VERTICALS_TO_KNOWLEDGE_PLAN §2.4).
 *
 * What is STORED lives here; what was USED lives on the ticket's run detail
 * ("Context used" in TicketsTab/SidePanel). Both exist deliberately: an edit that
 * silently changes nothing is exactly how shadow mode lost trust.
 *
 * Lessons are NOT surfaced here in v1 (D14) — a lesson's confidence is earned from
 * run history, so editing its text would leave a score attached to something that no
 * longer exists. The Memory pointer below is read-only on purpose.
 */
export default function KnowledgeTab({
  projectId, onOpenRulebook, onOpenMemory,
}: {
  projectId: number
  onOpenRulebook: () => void
  onOpenMemory: () => void
}) {
  const [rows, setRows] = useState<KnowledgeEntry[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)
  const [draft, setDraft] = useState('')
  const [addError, setAddError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback((): Promise<void> =>
    devtoolsService.getKnowledge(projectId)
      .then(d => { setRows(d); setLoadError(null) })
      .catch(err => { setLoadError(extractError(err)) })
  , [projectId])

  useEffect(() => {
    let alive = true
    setLoading(true)
    devtoolsService.getKnowledge(projectId)
      .then(d => { if (alive) { setRows(d); setLoadError(null) } })
      .catch(err => { if (alive) setLoadError(extractError(err)) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [projectId])

  // The caps are code constants shared with the renderer (knowledge_core), not part
  // of the list response — the SPA mirrors the same two numbers.
  const maxEntries = KB_MAX_ENTRIES
  const maxChars = KB_MAX_INJECT_CHARS
  // The server already excludes retired entries; filtering again keeps the meter
  // honest if someone ever passes include_retired.
  const entries: KnowledgeEntry[] = (rows ?? [])
    .filter(e => e.status !== 'retired')
    .slice()
    .sort((a, b) => a.position - b.position)
  const atCap = entries.length >= maxEntries

  const handleAdd = () => {
    setSaving(true)
    setAddError(null)
    devtoolsService.createKnowledgeEntry(projectId, draft.trim())
      .then(load)
      .then(() => { setDraft(''); setAdding(false) })
      // The cap refusal (HTTP 400) lands here with the server's own guidance —
      // rendered verbatim in the composer, never flattened into a generic toast.
      .catch(err => setAddError(extractError(err)))
      .finally(() => setSaving(false))
  }

  const handleSave = (id: number, text: string): Promise<void> =>
    devtoolsService.updateKnowledgeEntry(projectId, id, text)
      .then(load)
      .catch(err => Promise.reject(extractError(err)))

  const handleRetire = (id: number) => {
    setBusy(true)
    setActionError(null)
    devtoolsService.retireKnowledgeEntry(projectId, id)
      .then(load)
      .catch(err => setActionError(extractError(err)))
      .finally(() => setBusy(false))
  }

  // Optimistic swap so the list doesn't flicker, then persist the full order. A
  // failed reorder refetches — the server's order wins, never a half-applied one.
  const handleMove = (id: number, dir: -1 | 1) => {
    const i = entries.findIndex(e => e.id === id)
    const j = i + dir
    if (i < 0 || j < 0 || j >= entries.length) return
    const next = entries.slice()
    const a = next[i]
    const b = next[j]
    next[i] = b
    next[j] = a
    setRows(next.map((e, k) => ({ ...e, position: k })))
    setBusy(true)
    setActionError(null)
    devtoolsService.reorderKnowledge(projectId, next.map(e => e.id))
      .then(load)
      .catch(err => { setActionError(extractError(err)); return load() })
      .finally(() => setBusy(false))
  }

  return (
    <Box flex="1" overflowY="auto" px="28px" py="20px">
      <Heading level={2} mb="6px">Knowledge</Heading>
      <Text textStyle="bodySmall" color="fg.muted" mb="20px" maxW="720px" lineHeight="1.6">
        {/* "Every blessed entry is injected into every run" used to live here too. It is
            now the injection-budget popover's job, said better and next to the numbers it
            explains. What stays is the ROUTING rule — this tab's boundary. */}
        What only you know about this product — who it&apos;s for, what it must never do, the
        business constraints the code can&apos;t reveal. Keep it to intent: conventions belong
        in the Rulebook, and lessons the agents learn belong in Memory.
      </Text>

      <Box maxW="880px" display="flex" flexDirection="column" gap="16px">
        {loading ? (
          <>
            {/* Tracks CapMeter's real height — it lost the numeric readout and the idle
                caption, so 118px here would jump the page on every load. */}
            <Box h="96px" borderRadius="8px" bg="bg.subtle" />
            <Box h="200px" borderRadius="8px" bg="bg.subtle" />
          </>
        ) : loadError ? (
          <Box p="12px 14px" borderRadius="8px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
            <Text textStyle="bodySmall" color="danger.solid" mb="8px">{loadError}</Text>
            <Button variant="outline" size="sm" onClick={() => load()}>Try again</Button>
          </Box>
        ) : (
          <>
            <CapMeter
              count={entries.length}
              maxEntries={maxEntries}
              chars={injectedChars(entries.map(e => e.text))}
              maxChars={maxChars}
            />

            {actionError && (
              <Box p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
                <Text textStyle="bodySmall" color="danger.solid">{actionError}</Text>
              </Box>
            )}

            <Box borderRadius="8px" border="1px solid" borderColor="border.default" overflow="hidden">
              <Flex align="center" justify="space-between" gap="10px" p="10px 12px" bg="bg.subtle">
                <Text textStyle="label" color="fg.default">Intent</Text>
                {!adding && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => { setDraft(''); setAddError(null); setAdding(true) }}
                    disabled={atCap || busy}
                    title={atCap ? `You're at the ${maxEntries}-entry cap — retire one first.` : ''}
                  >
                    <Plus size={14} strokeWidth={2} /> Add entry
                  </Button>
                )}
              </Flex>

              {adding && (
                <Box p="12px" borderTop="1px solid" borderColor="border.default">
                  <EntryEditor
                    value={draft}
                    onChange={setDraft}
                    onSave={handleAdd}
                    onCancel={() => { setAdding(false); setDraft(''); setAddError(null) }}
                    saveLabel="Add entry"
                    busy={saving}
                    error={addError}
                    autoFocus
                  />
                </Box>
              )}

              {entries.length === 0 && !adding ? (
                <EmptyState
                  compact
                  icon={<BookOpen size={24} strokeWidth={1.5} />}
                  title="No product intent yet"
                  description="Add the first thing an engineer joining today would need told, not read."
                />
              ) : (
                entries.map((e, i) => (
                  <EntryRow
                    key={e.id}
                    entry={e}
                    index={i}
                    isFirst={i === 0}
                    isLast={i === entries.length - 1}
                    busy={busy}
                    onSave={handleSave}
                    onRetire={handleRetire}
                    onMove={handleMove}
                  />
                ))
              )}
            </Box>
          </>
        )}

        {/* The three memories, discoverable from one place. Read-only pointers by
            design — consolidating those views into this tab is a follow-up, not v1. */}
        <Box>
          <Text textStyle="label" color="fg.muted" mb="8px">The other two memories</Text>
          <Flex direction="column" gap="8px">
            <Pointer
              icon={<BookOpen size={18} strokeWidth={1.5} />}
              title="Codebase Rulebook"
              body="How this repo is written — conventions scanned from the code itself. Anything derivable from the repo belongs there, not here."
              action="Open Rulebook"
              onOpen={onOpenRulebook}
            />
            <Pointer
              icon={<Brain size={18} strokeWidth={1.5} />}
              title="Memory (ReasoningBank)"
              body="Lessons the agents earned from past runs, with confidence scored by run history. Read-only here: an edited lesson would keep a score it no longer earned."
              action="Open Memory"
              onOpen={onOpenMemory}
            />
          </Flex>
        </Box>
      </Box>
    </Box>
  )
}
