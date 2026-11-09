/** The popovers that start a run — ask for the declared inputs, or just confirm —
 *  plus the small spinning refresh affordance they sit beside. Shared by the
 *  listing row and the builder topbar so the two can never drift.
 */
import { useState } from 'react'
import { Box, Flex, Text } from '../../../design-system'
import { Button, Input, Field } from '@varic/ui'
import { RefreshCw } from '@varic/ui/icons'
import { IconButton } from '../../../design-system/components/IconButton'
import { useCanvasPalette, MONO } from './workflowCanvas'
import type { RunInput } from './workflowRunInputs'
import { payloadFor, parsePrRef, prRefRepoMismatch } from './workflowRunInputs'

// small ↻ affordance — spins (globals.css ui-spin) and disables while its fetch is in flight
export function RefreshButton({ busy, label, onClick }: { busy: boolean; label: string; onClick: () => void }) {
  return (
    <IconButton aria-label={label} title={label} color='fg.muted' disabled={busy} onClick={onClick}>
      <Box as='span' display='inline-flex' animation={busy ? 'ui-spin 0.7s linear infinite' : undefined}>
        <RefreshCw size={13} />
      </Box>
    </IconButton>
  )
}

// `title` is optional and the builder does not pass it: there the popover hangs off
// a button whose workflow is already named in the topbar, so a title would repeat
// it. On the listing, where every row has a ▶ Run, naming the workflow is the whole
// point of confirming.
/** Asks for whatever the workflow declared, then hands back a trigger payload.
 *
 *  Replaces a popover hardwired to a PR number. A `pr` input keeps the URL parsing and
 *  the repo sanity check — that behaviour was worth keeping, it just was not worth
 *  being the ONLY thing a workflow could ask for.
 */
export function RunInputsPopover({ x, y, busy, label, inputs, initial, connRepo, title, onSubmit, onClose }: {
  x: number; y: number; busy: boolean; label: string; inputs: RunInput[]
  initial?: Record<string, string>; connRepo?: string; title?: string
  onSubmit: (payload: Record<string, unknown>) => void; onClose: () => void
}) {
  const pal = useCanvasPalette()
  const [values, setValues] = useState<Record<string, string>>(initial ?? {})
  const built = payloadFor(inputs, values)
  const error = 'error' in built ? built.error : ''
  // a pasted PR URL for another repo is the one cross-field check worth making
  const prInput = inputs.find(i => i.kind === 'pr')
  const parsed = prInput ? parsePrRef(values[prInput.name] ?? '') : null
  const mismatch = prRefRepoMismatch(parsed, connRepo ?? '')
  const blocked = !!error || mismatch
  const submit = () => { if (!blocked && !busy && 'payload' in built) onSubmit(built.payload) }
  return (
    <Box position="fixed" left={`${x}px`} top={`${y}px`} zIndex={60} w="272px" p="12px" bg={pal.surface}
      border={`1px solid ${pal.border}`} borderRadius="12px" boxShadow="0 10px 34px #1c202430"
      role="dialog" aria-label={label}
      onClick={e => e.stopPropagation()}>
      {title && <PopTitle text={title} />}
      {inputs.map((i, idx) => (
        <Box key={i.name} mb="8px">
          <Field label={i.label + (i.required ? '' : ' (optional)')}>
            <Input autoFocus={idx === 0} value={values[i.name] ?? ''}
              placeholder={i.kind === 'pr' ? 'e.g. 214 or a PR URL' : ''}
              fontFamily={i.kind === 'text' ? undefined : MONO} fontSize="13px" w="100%"
              aria-label={i.label}
              onChange={e => setValues(v => ({ ...v, [i.name]: e.target.value }))}
              onKeyDown={e => { if (e.key === 'Enter') submit(); else if (e.key === 'Escape') onClose() }} />
          </Field>
        </Box>
      ))}
      {(error || mismatch) && (
        <Text fontSize="11.5px" color="danger.solid" mb="8px">
          {mismatch ? `That URL is for ${parsed?.repo} — this project uses ${connRepo}` : error}
        </Text>
      )}
      {!inputs.length && <Text fontSize="12px" color={pal.muted} mb="8px">This workflow takes no inputs.</Text>}
      <Button variant="solid" w="100%" fontSize="12.5px" py="7px" h="auto"
        disabled={blocked || busy} loading={busy} onClick={submit}>▶ Run</Button>
    </Box>
  )
}

export function PopTitle({ text }: { text: string }) {
  return (
    <Text fontSize="12.5px" fontWeight={700} color="fg.default" mb="8px" title={text}
      overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{text}</Text>
  )
}

// The no-PR half of the row's confirm. Same shell as RunPrPopover — running is
// destructive either way, and the only difference is whether the run needs an input
// from you or just your word.
export function RunConfirmPopover({ x, y, busy, name, onConfirm, onClose }: {
  x: number; y: number; busy: boolean; name: string; onConfirm: () => void; onClose: () => void
}) {
  const pal = useCanvasPalette()
  return (
    <Box position="fixed" left={`${x}px`} top={`${y}px`} zIndex={60} w="260px" p="12px" bg={pal.surface}
      border={`1px solid ${pal.border}`} borderRadius="12px" boxShadow="0 10px 34px #1c202430"
      role="dialog" aria-label={`Run ${name}`}
      onClick={e => e.stopPropagation()}>
      <PopTitle text={`Run "${name}"?`} />
      <Text fontSize="11.5px" color="fg.muted" lineHeight="1.5">
        This runs for real — it can post comments and open PRs. There is no dry run.
      </Text>
      <Flex gap="8px" mt="10px">
        <Button variant="ghost" flex="1" fontSize="12.5px" py="7px" h="auto" onClick={onClose}>Cancel</Button>
        {/* autoFocus so a destructive confirm actually announces itself and takes the
            keyboard — the PR shape gets this free from its autoFocus input. */}
        <Button autoFocus variant="solid" flex="1" fontSize="12.5px" py="7px" h="auto" loading={busy} disabled={busy}
          onClick={onConfirm}>▶ Run now</Button>
      </Flex>
    </Box>
  )
}
