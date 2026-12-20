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
//
// A PRESET THAT TAKES NO CREDENTIAL (`auth_modes: ['none']` — the customer's own server, CubeAPM)
// arrives with an empty address and no token field, and Save first asks the backend to reach
// it (`onReach`): such a server usually sits on a private network, and a row saved for one
// Varic cannot reach would read "Saved" and fail on the first step that asks it.
import { useState } from 'react'
import { Box, Button, Field, Flex, Input, PasswordInput, Text, Textarea, VendorMark } from '@varic/ui'
import { ChevronLeft } from '@varic/ui/icons'
import type { CatalogPreset } from '../../../services/integrationsCatalogTypes'
import { addressProblem, addressWarning, probesBeforeSave } from './byAddress'
import { presetHeaders, reachProblem, takesToken, tokenHelp, tokenProblem } from './browse'

export interface ByAddressFormProps {
  /** A personal workspace (`isAppBackendHost()`) — whether this project's RUNS happen on this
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
  /** Inside a sign-in pane's "Use a token instead": no heading of its own, and Save is not
   *  the screen's primary — Connect is. */
  embedded?: boolean
  /** Asked before a blank form saves with no headers: does this server want a sign-in? */
  onProbe?: (url: string) => Promise<boolean>
  /** Connect with sign-in, offered in place of the headers box when the probe said so. */
  onConnect?: (name: string, url: string) => void
  /** Asked before a no-credential preset saves: does the server answer, and with how many
   *  tools? Not reached keeps the form open with the reason. */
  onReach?: (url: string) => Promise<{ reached: boolean, tools: number, reason: string }>
}

function hostOf(url: string): string {
  try { return new URL(url.trim()).host } catch { return 'This server' }
}

export function ByAddressForm({
  runsOnThisMachine, busy, error, preset = null, onStartBlank, onBack, onCancel, onSubmit,
  embedded = false, onProbe, onConnect, onReach,
}: ByAddressFormProps) {
  const tokenField = Boolean(preset && takesToken(preset))
  const [name, setName] = useState(preset?.name ?? '')
  const [url, setUrl] = useState(preset?.url ?? '')
  const [headers, setHeaders] = useState('')
  const [token, setToken] = useState('')
  const [nameError, setNameError] = useState('')
  const [urlError, setUrlError] = useState('')
  const [tokenMissing, setTokenMissing] = useState('')
  // The server answered with a sign-in challenge: Connect replaces the headers box until the
  // address changes or the person asks for headers after all.
  const [signIn, setSignIn] = useState(false)
  const [probing, setProbing] = useState(false)
  const changeUrl = (v: string) => { setUrl(v); setSignIn(false) }

  const warning = addressWarning(url, runsOnThisMachine)

  const submit = async () => {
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
    const badToken = tokenField ? tokenProblem(preset!, token) : ''
    setTokenMissing(badToken)
    if (!cleanName || badUrl || badToken) return
    if (preset && !tokenField && onReach) {
      setProbing(true)
      const got = await onReach(cleanUrl)
        .catch(() => ({ reached: false, tools: 0, reason: 'the check itself failed — try again' }))
      setProbing(false)
      if (!got.reached) { setUrlError(reachProblem(hostOf(cleanUrl), got.reason)); return }
    }
    if (signIn && onConnect) { onConnect(cleanName, cleanUrl); return }
    if (onProbe && probesBeforeSave(Boolean(preset), headers, Boolean(onConnect))) {
      setProbing(true)
      const asks = await onProbe(cleanUrl).catch(() => false)
      setProbing(false)
      if (asks) { setSignIn(true); return }
    }
    onSubmit(cleanName, cleanUrl, tokenField ? presetHeaders(preset!, token) : preset ? '' : headers, preset?.id ?? '')
  }

  return (
    <Box>
      {!embedded && onBack && (
        <Button variant="plain" onClick={onBack} disabled={busy}
          display="inline-flex" alignItems="center" gap="6px"
          textStyle="caption" color="fg.muted" mb="14px" _hover={{ color: 'fg.default' }}>
          <ChevronLeft size={14} /> Browse connections
        </Button>
      )}
      {!embedded && (
        <>
          <Text textStyle="h2" color="fg.default" mb="4px">Add MCP server</Text>
          <Text textStyle="bodySmall" color="fg.muted" mb="20px" lineHeight="1.5">
            The address of a running MCP server. varic saves it, with any headers, and a step can
            ask it while it runs.
          </Text>
        </>
      )}

      {preset && !embedded && (
        <Flex align="center" gap="8px" mb="18px" mt="-6px">
          <VendorMark id={preset.id} size={20} tone="brand" />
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
          <Input value={url} onChange={e => changeUrl(e.target.value)} disabled={busy}
            placeholder={preset?.address_placeholder || 'https://logs.acme.com/mcp'} autoComplete="off" spellCheck={false}
            w="100%" />
        </Field>
        {warning && (
          <Text textStyle="caption" color="warning.solid" lineHeight="1.5" mt="-8px">
            {warning}
          </Text>
        )}
        {preset && !tokenField ? null : preset ? (
          // ONE field, where the headers box was. The preset knows which header the token
          // travels in and what precedes it; the person only has to have the token.
          <Field label={preset.token_label} errorText={tokenMissing} invalid={Boolean(tokenMissing)}
            required helperText={tokenHelp(preset)}>
            <PasswordInput value={token} onChange={e => setToken(e.target.value)} disabled={busy}
              toggleLabel="token" w="100%" />
          </Field>
        ) : signIn ? (
          <Box mt="-8px">
            <Text textStyle="caption" color="fg.muted" lineHeight="1.5">
              {hostOf(url)} asks you to sign in on its own page.
            </Text>
            <Button variant="plain" size="sm" onClick={() => setSignIn(false)} disabled={busy}
              textStyle="caption" color="accent.solid" fontWeight="500" px="0" h="auto" minH="0" mt="6px">
              Use headers instead
            </Button>
          </Box>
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
        <Button variant={embedded ? 'outline' : 'solid'} size="sm" loading={busy || probing}
          disabled={busy || probing} onClick={() => { void submit() }}
          aria-label={signIn ? `Connect ${name.trim() || hostOf(url)} (opens your browser)` : undefined}>
          {signIn ? 'Connect' : 'Save'}
        </Button>
        {!embedded && <Button variant="ghost" size="sm" disabled={busy} onClick={onCancel}>Cancel</Button>}
        {embedded && onStartBlank && (
          <Button variant="plain" size="sm" onClick={onStartBlank} disabled={busy}
            textStyle="caption" color="accent.solid" fontWeight="500" px="0" h="auto" minH="0" alignSelf="center">
            Start blank instead
          </Button>
        )}
      </Flex>
    </Box>
  )
}
