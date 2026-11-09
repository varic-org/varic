import { useEffect, useRef, useState } from 'react'
import { Box, Flex, Text, Button } from '@varic/ui'
import { MarkdownEditor, inlineMarkdownCommands } from '../../../design-system'
import { KB_MAX_ENTRY_CHARS } from '../../../services/devtoolsService'
import { CONVENTION_HINT, normalizeEntryText, smellsLikeConvention } from './budget'

const NEAR_CAP = Math.round(KB_MAX_ENTRY_CHARS * 0.8)

const NORMALISED_NOTICE =
  'Line breaks removed — an entry is one line in the prompt. Check it still reads right.'

/**
 * The one text surface for both "add" and "edit" — same 300-char ceiling, same
 * admission nudge, same keyboard contract (⌘/Ctrl+Enter saves, Esc cancels).
 * The cap is enforced here as well as server-side: nobody should type 400
 * characters and only then be told.
 *
 * Markdown authoring uses the app's real `MarkdownEditor` (the same one the Rulebook tab
 * uses), sized for a one-sentence field rather than a document: 150px, live preview beside
 * the source so there is no mode to toggle, and a toolbar restricted to
 * `inlineMarkdownCommands`. The restriction is the point — an entry is injected as
 * `- <text>` on ONE line, so a heading or list button would emit markdown that is inert
 * after the bullet, or worse fabricates a second entry. A toolbar must not offer a button
 * whose output the surface then strips.
 *
 * The counter counts RAW SOURCE, never rendered length: `**never**` is 11 characters against
 * the cap, not 5, because raw source is what is stored, what `render_knowledge` measures, and
 * what the model reads. Bolding three words in a 280-char entry can push it over — correct,
 * and it must be visible.
 */
export function EntryEditor({
  value, onChange, onSave, onCancel, saveLabel, busy, error, autoFocus,
}: {
  value: string
  onChange: (v: string) => void
  onSave: () => void
  onCancel: () => void
  saveLabel: string
  busy: boolean
  error: string | null
  autoFocus?: boolean
}) {
  const [normalised, setNormalised] = useState(false)
  // MDEditor owns its textarea and its `textareaProps` refuses a `ref`, so reach it through
  // the wrapper we already render rather than adding a second editor ref to keep in sync.
  const boxRef = useRef<HTMLDivElement>(null)
  const caretToEnd = useRef(false)

  // Paste replaces the whole value, so React lands the caret wherever it likes; put it back
  // at the end so the author can keep typing where they were.
  useEffect(() => {
    if (!caretToEnd.current) return
    caretToEnd.current = false
    const ta = boxRef.current?.querySelector('textarea')
    if (ta) ta.setSelectionRange(ta.value.length, ta.value.length)
  })

  // The lossiness is the risk, so it is VISIBLE and never silent: normalise in the textarea
  // (paste, and blur to catch typed Enters) so the author sees the stored string before
  // saving. Never keystroke-by-keystroke — pressing Enter mid-entry should collapse on blur,
  // not have the key swallowed.
  const normalise = (raw: string, moveCaret: boolean) => {
    const next = normalizeEntryText(raw)
    if (next === raw) return
    caretToEnd.current = moveCaret
    setNormalised(true)
    onChange(next)
  }

  const len = value.length
  const trimmed = value.trim()
  const over = len > KB_MAX_ENTRY_CHARS
  const canSave = trimmed.length > 0 && !over && !busy
  const hint = smellsLikeConvention(trimmed)

  return (
    <Box>
      <Box
        ref={boxRef}
        borderRadius="6px"
        border="1px solid"
        borderColor={over || error ? 'danger.solid' : 'border.default'}
        overflow="hidden"
      >
        <MarkdownEditor
          value={value}
          height={150}
          preview="live"
          commands={inlineMarkdownCommands}
          extraCommands={[]}
          onChange={v => { setNormalised(false); onChange(v ?? '') }}
          textareaProps={{
            autoFocus,
            placeholder:
              "One sentence of product intent — who this is for, what it must never do, a business constraint the code can't reveal.",
            onPaste: (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
              // Normalise the RESULTING value, not the clipboard fragment — the paste may
              // land in the middle of what is already there.
              const el = e.currentTarget
              setTimeout(() => normalise(el.value, true), 0)
            },
            onBlur: (e: React.FocusEvent<HTMLTextAreaElement>) => normalise(e.currentTarget.value, false),
            onKeyDown: (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); if (canSave) onSave() }
              if (e.key === 'Escape') { e.preventDefault(); onCancel() }
            },
          }}
        />
      </Box>

      {normalised && (
        <Text textStyle="caption" color="warning.solid" mt="6px" lineHeight="1.5">
          {NORMALISED_NOTICE}
        </Text>
      )}

      {hint && (
        <Text textStyle="caption" color="warning.solid" mt="6px" lineHeight="1.5">
          {CONVENTION_HINT}
        </Text>
      )}

      {error && (
        <Box mt="8px" px="10px" py="7px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid" lineHeight="1.5">{error}</Text>
        </Box>
      )}

      <Flex align="center" gap="8px" mt="8px">
        <Button variant="solid" size="sm" onClick={onSave} disabled={!canSave}>
          {busy ? 'Saving…' : saveLabel}
        </Button>
        <Button variant="ghost" size="sm" onClick={onCancel} disabled={busy}>Cancel</Button>
        <Box flex="1" />
        <Text
          textStyle="caption"
          color={over ? 'danger.solid' : len >= NEAR_CAP ? 'warning.solid' : 'fg.muted'}
        >
          {len}/{KB_MAX_ENTRY_CHARS}{over ? ` · ${len - KB_MAX_ENTRY_CHARS} over` : ''}
        </Text>
      </Flex>
    </Box>
  )
}
