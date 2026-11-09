import { useId, useState } from 'react'
import { ArrowDown, ArrowUp } from '@varic/ui/icons'
import { Box, Flex, Text, Button } from '@varic/ui'
import type { KnowledgeEntry } from '../../../services/devtoolsService'
import { EntryEditor } from './EntryEditor'
import { InlineMarkdown } from './InlineMarkdown'
import { CONVENTION_HINT, normalizeEntryText, smellsLikeConvention } from './budget'

const NEWLINE_WARNING =
  'Has line breaks — these split the entry in the prompt. Open Edit to fix.'

export function EntryRow({
  entry, index, isFirst, isLast, busy, onSave, onRetire, onMove,
}: {
  entry: KnowledgeEntry
  index: number
  isFirst: boolean
  isLast: boolean
  busy: boolean
  onSave: (id: number, text: string) => Promise<void>
  onRetire: (id: number) => void
  onMove: (id: number, dir: -1 | 1) => void
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(entry.text)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const textId = useId()

  // Seed the draft NORMALISED, so an entry that slipped through with line breaks is fixed
  // by pressing Save — the warning below is only actionable because of this line.
  const startEdit = () => { setDraft(normalizeEntryText(entry.text)); setError(null); setEditing(true) }
  const cancel = () => { setEditing(false); setError(null) }

  const save = () => {
    setSaving(true)
    setError(null)
    onSave(entry.id, draft.trim())
      .then(() => setEditing(false))
      .catch((e: string) => setError(e))
      .finally(() => setSaving(false))
  }

  return (
    <Box
      // Each entry is a group named by its own text, so Move up / Edit / Retire say which
      // entry they act on. While editing the text is not drawn: the stored text names it.
      role="group"
      aria-labelledby={editing ? undefined : textId}
      aria-label={editing ? entry.text : undefined}
      p="10px 12px" borderTop="1px solid" borderColor="border.default" _hover={{ bg: editing ? undefined : 'bg.hover' }}>
      <Flex align="flex-start" gap="10px">
        <Text textStyle="caption" color="fg.muted" w="18px" textAlign="right" pt="3px" flexShrink={0}>
          {index + 1}
        </Text>

        <Box flex="1" minW={0}>
          {editing ? (
            <EntryEditor
              value={draft}
              onChange={setDraft}
              onSave={save}
              onCancel={cancel}
              saveLabel="Save"
              busy={saving}
              error={error}
              autoFocus
            />
          ) : (
            <>
              {/* No whiteSpace="pre-wrap": normalised entries have no newlines, and for any
                  that slipped through the collapse is what you want to see. */}
              <Text id={textId} textStyle="bodySmall" color="fg.default" lineHeight="1.6" wordBreak="break-word">
                <InlineMarkdown>{entry.text}</InlineMarkdown>
              </Text>
              {/* DEFENSIVE, not remedial: the write path normalises on both stacks, so no
                  such entry should exist. It is kept because non-browser clients wrote here
                  before that landed and because normalise-on-Edit makes it a one-click fix.
                  Do NOT read this as evidence of a live data problem — there is no backfill.
                  Renders before the convention hint: this describes a real malformation, the
                  other is advice. */}
              {entry.text.includes('\n') && (
                <Text textStyle="caption" color="warning.solid" mt="4px" lineHeight="1.5">
                  {NEWLINE_WARNING}
                </Text>
              )}
              {smellsLikeConvention(entry.text) && (
                <Text textStyle="caption" color="warning.solid" mt="4px" lineHeight="1.5">
                  {CONVENTION_HINT}
                </Text>
              )}
            </>
          )}
        </Box>

        {!editing && (
          <Flex align="center" gap="2px" flexShrink={0}>
            <Button
              variant="ghost" size="sm" px="6px" onClick={() => onMove(entry.id, -1)}
              disabled={isFirst || busy} title="Move up" aria-label="Move up"
            >
              <ArrowUp size={14} strokeWidth={1.75} />
            </Button>
            <Button
              variant="ghost" size="sm" px="6px" onClick={() => onMove(entry.id, 1)}
              disabled={isLast || busy} title="Move down" aria-label="Move down"
            >
              <ArrowDown size={14} strokeWidth={1.75} />
            </Button>
            <Button variant="ghost" size="sm" onClick={startEdit} disabled={busy}>Edit</Button>
            <Button
              variant="ghost" size="sm" color="danger.solid" onClick={() => onRetire(entry.id)}
              disabled={busy} title="Retire this entry — runs stop seeing it"
            >
              Retire
            </Button>
          </Flex>
        )}
      </Flex>
    </Box>
  )
}
