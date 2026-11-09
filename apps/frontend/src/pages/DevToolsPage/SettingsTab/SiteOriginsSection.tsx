import { useState, useEffect, useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Flex, Text, Button, Input, Field, Code, Link } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { SiteOrigin } from '../../../services/devtoolsService'
import { extractError } from '../../../utils/apiError'

// THE CROSS-WORKSPACE 409 IS GONE (migration 0109): a site origin is a workspace boundary, so
// another workspace holding the name no longer refuses this claim at all.
interface SiteOriginsSectionProps {
  projectId: number
}

/** Claim the deployed origins this project answers Chrome-extension builds for.
 *  Nothing else in the product can create this mapping, and without it every build
 *  submitted from the extension is rejected — so this pane is the extension's setup
 *  step, not a preference. */
export default function SiteOriginsSection({ projectId }: SiteOriginsSectionProps) {
  const [rows, setRows] = useState<SiteOrigin[]>([])
  // The extension's Connect sends the page it was on; the router hands it back decoded.
  // A prefill and nothing more — no claim fires until the human presses Claim.
  const [searchParams] = useSearchParams()
  const seed = searchParams.get('origin') ?? ''
  const [origin, setOrigin] = useState(seed)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState(false)
  const [confirmingId, setConfirmingId] = useState<number | null>(null)

  const load = useCallback(() => {
    devtoolsService.getSiteOrigins(projectId)
      .then(r => { setRows(r); setLoadError(false) })
      .catch(() => setLoadError(true))
  }, [projectId])
  useEffect(() => { load() }, [load])

  const claim = () => {
    const value = origin.trim()
    if (!value || busy) return
    setBusy(true)
    setError('')
    devtoolsService.claimSiteOrigin(projectId, value)
      .then(() => { setOrigin(''); load() })
      .catch(e => setError(extractError(e)))
      .finally(() => setBusy(false))
  }

  const release = (id: number) => {
    setBusy(true)
    setError('')
    devtoolsService.releaseSiteOrigin(id)
      .then(() => { setConfirmingId(null); load() })
      .catch(e => setError(extractError(e)))
      .finally(() => setBusy(false))
  }

  return (
    <Box maxW="720px">
      <Text textStyle="bodySmall" color="fg.muted" mb="10px">
        The Chrome extension identifies you, not a project — the page’s origin is what picks
        which project a build lands in. Claim every deployed URL you mark up here; anything
        not listed is rejected. One claim can cover a whole family of preview hosts — see
        wildcards below.
      </Text>

      {/* This pane is the extension's setup step, and until now it was the only one that
          never said where to GET the extension — there is no Web Store listing, so someone
          arriving here with nothing installed had no way to find out. */}
      <Text textStyle="bodySmall" color="fg.muted" mb="16px">
        Don’t have it yet?{' '}
        <Link href="/desktop/extension.html" target="_blank" rel="noopener" color="accent.solid" fontWeight={600}>
          Install the Chrome extension
        </Link>{' '}
        — it installs unpacked, so the page walks through the steps.
      </Text>

      <Flex gap="8px" align="flex-end" mb="6px" wrap="wrap">
        <Field label="Origin" flex="1" minW="280px">
          <Input
            value={origin}
            placeholder="https://app.example.com or https://*.example.com"
            disabled={busy}
            onChange={e => setOrigin(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') claim() }}
          />
        </Field>
        <Button variant="solid" loading={busy} disabled={busy || !origin.trim()} onClick={claim}>
          Claim
        </Button>
      </Flex>
      {seed && origin === seed && (
        <Text textStyle="caption" color="fg.muted" mb="6px">
          Filled in from the link you followed — check it's the site you were marking up.
        </Text>
      )}
      {/* TWO SENTENCES HERE WERE STALE and both said the opposite of what the server does.
          "Localhost and other private names can't be claimed" stopped being true when private
          origins became per-workspace (D-A3 phase 2), and nothing said a claim could cover
          more than one host. The wildcard line exists because a preview host is a family
          (`uf-1234`, `uf-1236`, one per branch) that nobody can enumerate at setup
          time, and claiming them one at a time is a chore that never ends. */}
      <Text textStyle="caption" color="fg.muted" mb="14px">
        Scheme and host only — a path, a trailing slash, or <Code textStyle="codeSmall">:443</Code> is
        trimmed to the same claim. Use <Code textStyle="codeSmall">*</Code> for every subdomain:{' '}
        <Code textStyle="codeSmall">https://*.example.com</Code> covers{' '}
        <Code textStyle="codeSmall">uf-1234.example.com</Code> and every other host one level
        under it — not the bare domain, and not <Code textStyle="codeSmall">a.b.example.com</Code>.
        An exact claim always wins over a wildcard. Localhost and other private names are fine
        too; every claim, wildcard or not, belongs to this workspace alone.
      </Text>

      {error && (
        <Box
          border="1px solid"
          borderColor="danger.solid"
          borderRadius="8px"
          p="10px 12px"
          mb="14px"
        >
          <Text textStyle="bodySmall" color="danger.solid">{error}</Text>
        </Box>
      )}

      {loadError ? (
        <Text textStyle="bodySmall" color="danger.solid">Couldn’t load this project’s origins.</Text>
      ) : rows.length === 0 ? (
        <Box border="1px dashed" borderColor="border.default" borderRadius="12px" p="24px" textAlign="center">
          <Text textStyle="bodySmall" color="fg.muted">
            No origins claimed yet. Extension builds for this project will be rejected until one is.
          </Text>
        </Box>
      ) : (
        <Box border="1px solid" borderColor="border.default" borderRadius="12px" overflow="hidden">
          {rows.map((row, i) => (
            <Flex
              key={row.id}
              align="center"
              justify="space-between"
              gap="12px"
              px="16px"
              py="12px"
              borderTop={i ? '1px solid' : undefined}
              borderTopColor="border.subtle"
            >
              <Box minW="0">
                <Code textStyle="codeSmall" color="fg.default">{row.origin}</Code>
                <Text textStyle="caption" color="fg.muted" mt="2px">
                  {/* "Claimed", never "verified": verified_at is only set once ownership was
                      actually proven, and v1 proves nothing. */}
                  Claimed · builds default to branch {row.default_branch}
                </Text>
              </Box>
              {confirmingId === row.id ? (
                <Flex align="center" gap="6px" flexShrink="0">
                  <Text textStyle="caption" color="fg.muted">Release it?</Text>
                  <Button variant="danger" size="sm" disabled={busy} onClick={() => release(row.id)}>Confirm</Button>
                  <Button variant="outline" size="sm" onClick={() => setConfirmingId(null)}>Cancel</Button>
                </Flex>
              ) : (
                <Button variant="outline" size="sm" flexShrink="0" onClick={() => setConfirmingId(row.id)}>
                  Release
                </Button>
              )}
            </Flex>
          ))}
        </Box>
      )}
    </Box>
  )
}
