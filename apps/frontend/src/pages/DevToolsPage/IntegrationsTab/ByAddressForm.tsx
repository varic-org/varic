// ADD MCP SERVER — the Sources door's form: a name, an address, optional headers.
//
// One of the two files allowed to say "MCP" (`mcp_word.test.mjs`; the other is `groups.ts`,
// which owns the door and the group's line). Somebody who opened this has read a vendor's
// docs page and is looking for where to put a URL, so the word is here — and in no row
// sentence or status, where we would be introducing it.
//
// THE SAME FORM STARTS FROM A PRESET. Browse hands it one of the fact sheets the engine
// serves (`services/integrations/mcp/<id>.py`): the name and address arrive filled, the
// headers box is replaced by ONE token field, and the preset composes the header the token
// travels in (`presetHeaders`). Every word of that comes from the catalog — this file names
// no vendor. Without a preset it is exactly the form it was.
import { useState } from 'react'
import { Box, Button, Field, Flex, Input, PasswordInput, Text, Textarea, VendorMark } from '@varic/ui'
import { ChevronLeft } from '@varic/ui/icons'
import type { CatalogPreset } from '../../../services/integrationsCatalogTypes'
import { addressProblem, addressWarning } from './byAddress'
import { presetHeaders, tokenHelp, tokenProblem } from './browse'

export interface ByAddressFormProps {
  /** `Project.execution_mode === 'local'` — whether this project's RUNS happen on this
   *  machine. Not the tab's `isLocal`, which also demands the Electron bridge; see
   *  `addressWarning`. On this machine a `localhost` address is the normal case; in the cloud
   *  it is unreachable. */
  runsOnThisMachine: boolean
  busy: boolean
  error: string
  /** The preset this form starts from, or none. The caller keys the form on it, so a swap
   *  between a preset and blank is a fresh form and never a half-typed one. */
  preset?: CatalogPreset | null
  /** "Start blank instead" on a preset form: the same dialog, today's blank form. */
  onStartBlank?: () => void
  /** The Browse pane this form was reached from, when it was. */
  onBack?: () => void
  onCancel: () => void
  /** `preset` is the id the address came from, or '' — it lands beside `url` on the row. */
  onSubmit: (name: string, url: string, headers: string, preset: string) => void
}

export function ByAddressForm({
  runsOnThisMachine, busy, error, preset = null, onStartBlank, onBack, onCancel, onSubmit,
}: ByAddressFormProps) {
  const [name, setName] = useState(preset?.name ?? '')
  const [url, setUrl] = useState(preset?.url ?? '')
  const [headers, setHeaders] = useState('')
  const [token, setToken] = useState('')
  const [nameError, setNameError] = useState('')
  const [urlError, setUrlError] = useState('')
  const [tokenMissing, setTokenMissing] = useState('')

  const warning = addressWarning(url, runsOnThisMachine)

  const submit = () => {
    const cleanName = name.trim()
    const cleanUrl = url.trim()
    setNameError(cleanName ? '' : 'Give the connection a name.')
    // REFUSED ONLY FOR BEING UNUSABLE AS AN ADDRESS, never for where it points. A blank or
    // unparseable URL is not an address at all; `localhost` on a cloud project is a real
    // address that this project's runs cannot reach, which is a warning above.
    let badUrl = ''
    if (!cleanUrl) badUrl = 'Give the server’s address.'
    else {
      try {
        const parsed = new URL(cleanUrl)
        if (!/^https?:$/.test(parsed.protocol)) badUrl = addressProblem(cleanUrl)
      } catch {
        // Not a URL at all — and the likeliest reason is a vendor's install snippet, which
        // is a command to RUN a server rather than an address to call one. Saying that
        // beats "that is not an address varic can read".
        badUrl = addressProblem(cleanUrl) || 'That is not an address varic can read.'
      }
    }
    setUrlError(badUrl)
    // A preset's token is REQUIRED where a pasted header is optional: the preset exists
    // because the server wants one, and a row saved without it reads "Saved" and then fails
    // on the first step that asks it. One with a line break inside it is refused too — it
    // would be cut at the break and fail the same way, one step later.
    const badToken = preset ? tokenProblem(preset, token) : ''
    setTokenMissing(badToken)
    if (!cleanName || badUrl || badToken) return
    onSubmit(cleanName, cleanUrl, preset ? presetHeaders(preset, token) : headers, preset?.id ?? '')
  }

  return (
    <Box>
      {onBack && (
        <Button variant="plain" onClick={onBack} disabled={busy}
          display="inline-flex" alignItems="center" gap="6px"
          textStyle="caption" color="fg.muted" mb="14px" _hover={{ color: 'fg.default' }}>
          <ChevronLeft size={14} /> Browse connections
        </Button>
      )}
      <Text textStyle="h2" color="fg.default" mb="4px">Add MCP server</Text>
      <Text textStyle="bodySmall" color="fg.muted" mb="20px" lineHeight="1.5">
        The address of a running MCP server. varic saves it, with any headers, and a step can
        ask it while it runs.
      </Text>

      {preset && (
        <Flex align="center" gap="8px" mb="18px" mt="-6px">
          <VendorMark id={preset.id} size={20} tone="default" />
          <Text textStyle="caption" color="fg.muted">Starting from {preset.name}</Text>
          <Text textStyle="caption" color="fg.muted" aria-hidden="true">·</Text>
          <Button variant="plain" size="sm" onClick={onStartBlank} disabled={busy}
            textStyle="caption" color="accent.solid" fontWeight="500" px="0" h="auto" minH="0">
            Start blank instead
          </Button>
        </Flex>
      )}

      <Flex direction="column" gap="16px">
        <Field label="Name" errorText={nameError} invalid={Boolean(nameError)} required>
          <Input value={name} onChange={e => setName(e.target.value)} disabled={busy}
            placeholder="acme logs" autoComplete="off" w="100%" />
        </Field>
        <Field label="Address" errorText={urlError} invalid={Boolean(urlError)} required
          helperText={preset?.address_help}>
          <Input value={url} onChange={e => setUrl(e.target.value)} disabled={busy}
            placeholder="https://logs.acme.com/mcp" autoComplete="off" spellCheck={false}
            w="100%" />
        </Field>
        {warning && (
          <Text textStyle="caption" color="warning.solid" lineHeight="1.5" mt="-8px">
            {warning}
          </Text>
        )}
        {preset ? (
          // ONE field, where the headers box was. The preset knows which header the token
          // travels in and what precedes it; the person only has to have the token.
          <Field label={preset.token_label} errorText={tokenMissing} invalid={Boolean(tokenMissing)}
            required helperText={tokenHelp(preset)}>
            <PasswordInput value={token} onChange={e => setToken(e.target.value)} disabled={busy}
              toggleLabel="token" w="100%" />
          </Field>
        ) : (
          <>
            <Field label="Headers (optional) — one per line, Name: value">
              <Textarea value={headers} onChange={e => setHeaders(e.target.value)} disabled={busy}
                placeholder={'Authorization: Bearer …'} rows={3} spellCheck={false} w="100%" />
            </Field>
            {/* Said once, where the decision is made. A header box is where a token goes, and
                a user who does not know it is stored as a secret will not put one there. */}
            <Text textStyle="caption" color="fg.muted" lineHeight="1.5" mt="-8px">
              Headers are stored as a secret and never shown again.
            </Text>
          </>
        )}
      </Flex>

      {error && (
        <Text textStyle="bodySmall" color="danger.solid" mt="16px" lineHeight="1.5">{error}</Text>
      )}

      <Flex gap="8px" mt="24px">
        <Button variant="solid" size="sm" loading={busy} disabled={busy} onClick={submit}>
          Save
        </Button>
        <Button variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button>
      </Flex>
    </Box>
  )
}
