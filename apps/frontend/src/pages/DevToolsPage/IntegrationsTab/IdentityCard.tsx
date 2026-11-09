// One identity SLOT — Slack, Claude, OpenAI or Gemini (GitHub has its own). Never a list,
// never an "add another".
//
// THE SAME ROW AS A CONNECTION. It used to be its own shape: a name over a blurb, a separate
// dot-and-sentence, and up to three inline buttons, promoted onto a tinted card whenever the
// slot was empty or merely unchecked. On a fresh project that painted the whole section
// amber — two warning-coloured cards saying, in effect, "you have not finished setting up",
// which is the one thing a brand-new project already knows.
//
// The locked mock draws identities as quiet lines in one bordered container in BOTH of its
// states, empty and settled (`docs/mocks/integrations-mock.html`, `render()` → `.boxed`),
// with an outline action and a kebab. Only a REJECTED row gets tinted ground, and only a
// rejected row gets the fill — which is exactly the rule the connections list follows, so
// the two halves of the screen are finally one screen.
import { useState } from 'react'
import { Box, Button, Field, Flex, Input, Text } from '@varic/ui'
import type { Connection } from '../../../services/connectionTypes'
import type { IdentitySlotDef } from './catalog'
import type { SlotPolicy, ValidationState } from './credentialState'
import { SENTENCE_COLOR, markTone, needsAttention, statusLabel, stampsOf } from './credentialState'
import { RowLine } from './RowLine'
import { RowMenu } from './ConnectionRow'
import { FieldHelp } from './FieldHelp'

export interface IdentityCardProps {
  def: IdentitySlotDef
  row: Connection | null
  state: ValidationState
  checking: boolean
  formOpen: boolean
  /** This slot owns the screen's one solid button, and which one it is. */
  solid: 'connect' | 'save' | null
  focused: boolean
  busy: boolean
  /** The connection list could not be read. Every action here acts on a row this
   *  component was told does not exist, so none of them may be offered. */
  unavailable?: boolean
  error: string
  /** A fact about this slot that is not a failure, said once under the row. */
  note?: string
  /** Desktop-local Claude: a SUBSCRIPTION SIGN-IN, not a key field. Present only on the
   *  plane where it applies — never a picker, because the runner ignores the other one. */
  onSignIn?: () => void
  onOpenForm: () => void
  onCloseForm: () => void
  onSave: (values: Record<string, string>) => void
  onCheck: () => void
  /** Whether the vendor can be asked AT ALL, by any door. Was `Boolean(row.can_check)` here,
   *  which greyed the item out for the local Claude subscription — a credential that IS
   *  checkable, just through `POST /credentials/revalidate/` rather than the row's own
   *  endpoint. `checkPath` picks the door once and both this and the handler read it. */
  canCheck: boolean
  /** Whether a Remove here reaches anything — it does not for a keychain-held subscription.
   *  Decided in the leaf; this component only draws it. */
  policy: SlotPolicy
  onRemove: () => void
  now: number
}

export function IdentityCard(props: IdentityCardProps) {
  const {
    def, row, state, checking, solid, focused, busy, unavailable, error, note,
    onSignIn, onCheck, canCheck, policy, onRemove, now,
  } = props
  const locked = busy || Boolean(unavailable)
  const [confirmingRemove, setConfirmingRemove] = useState(false)
  const shown: ValidationState = checking ? 'checking' : state
  const { error: vendorError, validatedAt, scopes } = stampsOf(row)

  // ONE short line. An empty slot says so — "Not connected" — because under a heading that
  // already says what the group is for, the blurb was the row explaining itself; it moved
  // to the add form. After a verdict it says what the vendor said.
  const sentence = statusLabel(shown, { error: vendorError, validatedAt, now })

  // A desktop project connects a subscription; a cloud one is handed a token. "Connect
  // Claude" is the ONE verb for it: the checklist step, How to run and this button say it.
  //
  // AN EXPIRED GRANT OVERRIDES BOTH LABELS, and this is where the release's expired state
  // actually lands. The remedy work was designed on the connection ROW, but the only two
  // credentials the product can ask a vendor about — GitHub and Claude — are exactly the two
  // that render as fixed identity SLOTS and never as rows. A `Reconnect` that existed only on
  // `ConnectionRow` would be a button on the one kind of row that can never reach the state
  // it answers: the R314 defect rebuilt, with the diagnosis and the fix on different screens.
  //
  // "Replace" is not wrong here so much as misleading: it sends someone looking for a
  // different token when the account is right and only the grant has ended.
  const primary = state === 'expired'
    ? 'Reconnect'
    : onSignIn
      ? (state === 'unset' ? `Connect ${def.name}` : 'Reconnect')
      : (state === 'unset' ? (def.addLabel ?? 'Add key') : 'Replace')
  // `onOpenForm` opens the add dialog on this card's fields — the same form every door
  // opens, not an inline one of its own.
  const act = onSignIn ?? props.onOpenForm

  const line = (
    <RowLine
      markId={def.key}
      tone={markTone(shown)}
      title={def.name}
      sentence={sentence}
      sentenceColor={SENTENCE_COLOR[state === 'unset' ? 'unset' : shown]}
      focused={focused}
      actions={(
        <>
          <Button variant={solid === 'connect' ? 'solid' : 'outline'} size="sm"
            disabled={locked} onClick={act}>
            {state === 'invalid' ? 'Fix' : primary}
          </Button>
          {/* From the ROW, like every connection below — and a slot with no row cannot be
              checked either: `check()` returns early on one, so the item did nothing. */}
          <RowMenu name={def.name} busy={locked}
            canCheck={canCheck} canRemove={policy.canRemove}
            onCheck={onCheck} onEdit={act}
            onRemove={() => setConfirmingRemove(true)} />
        </>
      )}
    >
      {scopes.length > 0 && (
        <Text textStyle="caption" color="fg.muted" mt="8px">scopes: {scopes.join(', ')}</Text>
      )}
      {confirmingRemove && (
        <RemoveConfirm def={def} busy={busy}
          onConfirm={() => { setConfirmingRemove(false); onRemove() }}
          onCancel={() => setConfirmingRemove(false)} />
      )}
      {note && <Text textStyle="caption" color="fg.muted" mt="8px">{note}</Text>}
      {error && <Text textStyle="caption" color="danger.solid" mt="10px">{error}</Text>}
    </RowLine>
  )

  // Only a REJECTED slot leaves the shared container. An empty one is not an emergency — it
  // is the normal state of a project nobody has finished setting up, and tinting it spent
  // the screen's one alarm on the least surprising fact about it.
  if (!needsAttention(state)) return line
  return (
    <Box border="1px solid" borderColor="danger.subtle" borderRadius="10px"
      overflow="hidden" bg="danger.subtle">
      {line}
    </Box>
  )
}

/** The paste lane. Exported because GitHub's row reaches the SAME form from `Use a token
 *  instead` — paste is a peer of Connect, and a peer that renders a second, nearly-identical
 *  form is how two lanes for one credential drift apart. */
export interface IdentityFormProps {
  def: IdentitySlotDef
  row: Connection | null
  solid: 'connect' | 'save' | null
  busy: boolean
  onSave: (values: Record<string, string>) => void
  onCloseForm: () => void
}

export function IdentityForm({ def, row, solid, busy, onSave, onCloseForm }: IdentityFormProps) {
  const [values, setValues] = useState<Record<string, string>>(() => {
    const seed: Record<string, string> = {}
    for (const f of def.fields) {
      if (f.secret) continue
      const raw = row?.public_config[f.key]
      seed[f.key] = typeof raw === 'string' ? raw : ''
    }
    return seed
  })

  return (
    <Box mt="14px" maxW="420px">
      {def.fields.map(f => {
        const saved = f.secret && row?.secret_keys.includes(f.key)
        return (
          <Box key={f.key} mb="12px">
            {/* Field owns the label/id/aria wiring — a raw <label> is ESLint-banned and
                a hand-rolled htmlFor is the thing that goes stale. */}
            <Field label={f.label}>
              <Input
                type={f.secret ? 'password' : 'text'}
                autoComplete="off"
                spellCheck={false}
                value={values[f.key] ?? ''}
                onChange={e => setValues(v => ({ ...v, [f.key]: e.target.value }))}
                placeholder={saved ? '•••••• saved — leave blank to keep' : (f.placeholder ?? '')}
                disabled={busy}
                w="100%"
              />
            </Field>
            {/* THE SAME GUIDE THE BROWSE FORM SHOWS. This form is where GitHub and Claude are
                actually filled in most of the time — they are the two fixed identity slots, so
                their own row's form is the front door and the catalog card is the side one.
                The guide shipped on `InstallForm` alone and was missing from exactly the two
                integrations D5 wrote guides FOR. */}
            {f.help && <FieldHelp help={f.help} label={f.label} />}
          </Box>
        )
      })}
      <Flex gap="8px" mt="4px" wrap="wrap">
        <Button variant={solid === 'save' ? 'solid' : 'outline'} size="sm"
          loading={busy} disabled={busy} onClick={() => onSave(values)}>
          Save and check
        </Button>
        <Button variant="ghost" size="sm" onClick={onCloseForm} disabled={busy}>Cancel</Button>
      </Flex>
    </Box>
  )
}

/** The confirm. Not ceremony: this destroys a secret nobody has a copy of. Exported for
 *  GitHub's `Disconnect`, which destroys the same row through the same call. */
export function RemoveConfirm({ def, busy, onConfirm, onCancel }: {
  def: IdentitySlotDef
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <Box mt="12px">
      <Text textStyle="caption" color="fg.default" lineHeight="1.5">
        Remove {def.name}? The secret is deleted — you would have to paste it again.
      </Text>
      <Flex gap="8px" mt="10px" wrap="wrap">
        <Button variant="danger" size="sm" loading={busy} disabled={busy} onClick={onConfirm}>
          Remove {def.name}
        </Button>
        <Button variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button>
      </Flex>
    </Box>
  )
}
