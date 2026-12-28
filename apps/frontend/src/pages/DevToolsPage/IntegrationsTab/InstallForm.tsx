// One vendor's real fields, and nothing else — the body of the add dialog.
//
// Three things were cut from this screen and they are not coming back: no paste-a-blob
// box, no `.env` parsing, no repo scan. A vendor asks for what a vendor asks for, the
// fields say so, and
// that is the entire form.
import { useState } from 'react'
import { Box, Button, Checkbox, Field, Flex, Input, OptionSelect, Text, Textarea, VendorMark } from '@varic/ui'
import { ChevronLeft } from '@varic/ui/icons'
import type { Connection } from '../../../services/connectionTypes'
import type { CatalogEngine } from '../../../services/integrationsCatalogTypes'
import { askedFields, cardForEngine, engineChoices, fieldPlaceholder, isTicked } from './catalog'
import type { CatalogEntry } from './catalog'
import { FieldHelp } from './FieldHelp'

/** A stored non-secret value, as the field round-trips it. A list-shaped one (Slack's `approvers`
 *  from the API or the shell) becomes the comma-separated string the input holds. */
function asText(value: unknown): string {
  if (Array.isArray(value)) return value.join(', ')
  if (value === null || value === undefined || typeof value === 'object') return ''
  return String(value)
}

export interface InstallFormProps {
  /** The dialog's name — the door's, or the row's. Never the card's name alone. */
  title: string
  entry: CatalogEntry
  /** Editing a row this project already has, rather than adding one. Same form: the
   *  vendor's fields do not change because the record exists. */
  existing?: Connection | null
  /** The database engines the executing plane serves — the cloud's for a cloud project,
   *  this machine's for a local one (R383) — null until the catalog answers, when the
   *  Engine select stays disabled on the engine the form opened with. */
  engines: CatalogEngine[] | null
  busy: boolean
  error: string
  /** What a long save is doing (the one-time download of a server Varic runs), or ''. */
  note?: string
  /** Only when there is somewhere to go back TO. The doors open this dialog straight on the
   *  form, so there is no list behind it and no arrow. */
  onBack?: () => void
  onCancel: () => void
  /** `entry` is the card the values are for: the one this form opened on, or — on the
   *  database form — the card of the engine chosen in the select. */
  onSubmit: (name: string, values: Record<string, string>, entry: CatalogEntry) => void
}

export function InstallForm({
  title, entry, existing, engines, busy, error, note, onBack, onCancel, onSubmit,
}: InstallFormProps) {
  // An IDENTITY is one-of-a-kind, so its name is decided for it — a name field on a record
  // with one right answer is a question nobody wants asked. A connection is a list, and
  // `prod-db` vs `analytics-db` is the only thing telling two of them apart.
  const [name, setName] = useState(existing?.name ?? (entry.identity ? entry.name : ''))
  const [values, setValues] = useState<Record<string, string>>(() => {
    const seed: Record<string, string> = {}
    for (const f of entry.fields) {
      if (!f.secret) seed[f.key] = asText(existing?.public_config[f.key])
    }
    return seed
  })
  const [nameError, setNameError] = useState('')
  // A card over the shared `database` manifest opens the database form: an Engine select
  // above the fields, fed by the executing plane's registry. The mark moves off the title
  // with it: beside a title that names the THING ("Add database") a vendor's logo would
  // claim the thing is that vendor.
  const isDatabase = Boolean(entry.preset?.engine)
  const [engineId, setEngineId] = useState(
    asText(existing?.public_config.engine).toLowerCase() || entry.preset?.engine || '',
  )
  const { options, ready } = engineChoices(engineId, engines, Boolean(existing))
  const card = isDatabase ? cardForEngine(entry, engineId, engines) : entry

  const submit = () => {
    if (!entry.identity && !name.trim()) {
      setNameError('Give the connection a name.')
      return
    }
    setNameError('')
    onSubmit(name.trim() || entry.name, values, card)
  }

  return (
    <Box>
      {onBack && (
        <Button variant="plain" onClick={onBack} disabled={busy}
          display="inline-flex" alignItems="center" gap="6px"
          textStyle="caption" color="fg.muted" mb="14px" _hover={{ color: 'fg.default' }}>
          <ChevronLeft size={14} /> All connections
        </Button>
      )}

      <Flex align="center" gap="13px" mb="5px">
        {/* Full ink, not the row's grey: this is the subject of the pane, and nothing here
            has been checked yet so it has not earned its brand colour either. */}
        {!isDatabase && <VendorMark id={entry.id} tone="brand" />}
        <Text textStyle="h3" color="fg.default">{title}</Text>
      </Flex>
      <Text textStyle="bodySmall" color="fg.muted" mb="18px">{entry.blurb}</Text>

      <Box maxW="420px">
        {isDatabase && (
          <Box mb="12px">
            {/* A REAL choice, offering exactly what the registry serves (R385) — and until it
                has answered, the one engine it opened on, disabled: never an empty list.

                `OptionSelect`, NOT the native `Select` — dropdowns come from the design
                system, never the platform. A browser draws
                `<option>` as OS text, which carries none of this system's type, spacing or
                dark palette — the one control on the screen that looked like somebody
                else's. `aria-label` as well as the `Field`: the Field's wiring reaches the
                Root, and the name has to be on the TRIGGER, which is what a reader lands on. */}
            <Field label="Engine">
              <OptionSelect
                items={options.map(o => ({ ...o, media: <VendorMark id={o.value} size={20} tone="brand" /> }))}
                value={engineId}
                onValueChange={setEngineId}
                disabled={busy || !ready}
                size="sm"
                matchWidth
                aria-label="Engine"
              />
            </Field>
          </Box>
        )}
        {!entry.identity && (
          <Box mb="12px">
            <Field label="Name">
              <Input value={name} onChange={e => setName(e.target.value)}
                placeholder="e.g. prod-db" disabled={busy} w="100%" autoComplete="off" />
            </Field>
          </Box>
        )}
        {askedFields(card.fields, values).map(f => {
          if (f.checkbox) {
            return (
              <Box key={f.key} mb="12px">
                <Checkbox checked={isTicked(f, values[f.key])} disabled={busy} label={f.label}
                  onChange={on => setValues(v => ({ ...v, [f.key]: on ? 'true' : 'false' }))} />
                {f.note && <Text textStyle="caption" color="fg.muted" mt="4px" pl="21px">{f.note}</Text>}
              </Box>
            )
          }
          if (f.multiline) {
            return (
              <Box key={f.key} mb="12px">
                <Field label={f.label}>
                  <Textarea rows={4} spellCheck={false} value={values[f.key] ?? ''} disabled={busy}
                    onChange={e => setValues(v => ({ ...v, [f.key]: e.target.value }))}
                    placeholder={f.placeholder} w="100%" />
                </Field>
                {f.note && <Text textStyle="caption" color="fg.muted" mt="4px">{f.note}</Text>}
              </Box>
            )
          }
          const saved = f.secret && existing?.secret_keys.includes(f.key)
          return (
            <Box key={f.key} mb="12px">
              {/* Field owns the label/id/aria wiring — a raw <label> is ESLint-banned and a
                  hand-rolled htmlFor is the thing that goes stale. */}
              <Field label={f.label}>
                <Input
                  type={f.secret ? 'password' : 'text'}
                  autoComplete="off"
                  spellCheck={false}
                  value={values[f.key] ?? ''}
                  disabled={busy}
                  onChange={e => setValues(v => ({ ...v, [f.key]: e.target.value }))}
                  placeholder={saved
                    ? '•••••• saved — leave blank to keep'
                    : fieldPlaceholder(f, engineId, engines)}
                  w="100%"
                />
              </Field>
              {/* Nothing at all where there is no guide — see `FieldHelp`. */}
              {f.help && <FieldHelp help={f.help} label={f.label} />}
            </Box>
          )
        })}
      </Box>

      {(nameError || error) && (
        <Text textStyle="caption" color="danger.solid" mt="4px">{nameError || error}</Text>
      )}
      {note && !error && <Text textStyle="caption" color="fg.muted" mt="4px" aria-live="polite">{note}</Text>}

      <Flex gap="8px" mt="18px" wrap="wrap">
        {/* "Save AND CHECK" — a saved secret nobody asked about is the `unchecked` state
            this whole surface exists to stop being the normal one. */}
        <Button variant="solid" size="sm" loading={busy} disabled={busy} onClick={submit}>
          {entry.noCheck ? 'Save' : 'Save and check'}
        </Button>
        <Button variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button>
      </Flex>
    </Box>
  )
}
