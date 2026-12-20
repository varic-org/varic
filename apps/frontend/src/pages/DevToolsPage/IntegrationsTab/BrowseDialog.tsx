// BROWSE CONNECTIONS — the Sources group's second door: the servers a step can ask, ready
// to connect, one card each, and the same form behind every card.
//
// THE LIST IS THE ENGINE'S, NOT THIS FILE'S. Every card is a preset the plane's registry
// serves — one fact-sheet file per preset under `services/integrations/`, read through
// `GET …/integrations/catalog/` — so a card exists exactly when a fact sheet does, never a
// vendor nobody has proven. Only what can be used belongs on this page. This file holds no
// catalogue of its own and names no vendor.
//
// TWO PANES, ONE DIALOG. Picking a card swaps this dialog to the form with a way back;
// never a second dialog over the first. The form is `ByAddressForm` — the exact form the
// other door opens — started from the preset, so what a person saves from here is an
// ordinary by-address row with `public_config.preset` beside its url.
//
// A LIST OF SERVERS, AND NOTHING ELSE. This dialog held a "Connect by address" row until
// that was cut: an address is what the DOOR is for, and offering it again inside the list
// made two ways to do one thing on one screen. So when the search
// finds nothing, and when the catalog itself fails to answer, this dialog says so and
// sends the person back to the door rather than growing a second entrance.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, Grid, Input, Modal, ModalBody, Text, VendorMark } from '@varic/ui'
import { Search } from '@varic/ui/icons'
import type { Connection } from '../../../services/connectionTypes'
import { connectionService, type ConnectionScope } from '../../../services/connectionService'
import { fetchIntegrationsCatalog } from '../../../services/integrationsCatalog'
import type { CatalogPreset } from '../../../services/integrationsCatalogTypes'
import { ByAddressForm } from './ByAddressForm'
import { connectedPresetIds, filterPresets, searchPlaceholder, trackerPresets } from './browse'
import { GROUP_COPY } from './groups'
import { SignInPane } from './SignInPane'
import { offersSignIn } from './signIn'

type Pane = { kind: 'browse' } | { kind: 'form'; preset: CatalogPreset | null; tokenOpen?: boolean }

/** What the catalog has said so far. `loading` draws no cards and no empty state — a list
 *  that has not answered is not an empty list. */
type Catalog =
  | { state: 'loading' }
  | { state: 'failed' }
  | { state: 'ready'; presets: CatalogPreset[] }

export interface BrowseDialogProps {
  open: boolean
  /** Whose catalog: a cloud project's comes from the cloud, a local one's from this machine. */
  scope: ConnectionScope
  /** This project's rows — a preset one of them was saved from says Connected. */
  rows: Connection[]
  busy: boolean
  error: string
  /** A personal workspace (`isAppBackendHost()`); see `addressWarning`. */
  runsOnThisMachine: boolean
  onClose: () => void
  /** The same write the other door makes, plus the preset id (or '') for the row. */
  onInstallByAddress: (name: string, url: string, headers: string, preset: string) => void
  /** Connect with sign-in, for a preset that offers it. */
  onConnect: (preset: CatalogPreset) => void
  /** Open straight on this preset's token form ("Use a token" on a refused row). */
  startAt?: string | null
  /** Only the issue trackers, opening on the one these words name; undefined: every server. */
  tracker?: string
}

export function BrowseDialog({
  open, scope, rows, busy, error, runsOnThisMachine, onClose, onInstallByAddress, onConnect, startAt = null, tracker,
}: BrowseDialogProps) {
  const [pane, setPane] = useState<Pane>({ kind: 'browse' })
  const [query, setQuery] = useState('')
  const [catalog, setCatalog] = useState<Catalog>({ state: 'loading' })

  // A reopened dialog opens on the list with an empty search, never on whatever form was
  // half-typed last time. The catalog is asked on every open: the client caches one answer
  // per project, so this dials nothing the second time and forgets a failure.
  useEffect(() => {
    if (!open) return
    setPane({ kind: 'browse' }); setQuery('')
    let live = true
    setCatalog(c => (c.state === 'ready' ? c : { state: 'loading' }))
    fetchIntegrationsCatalog(scope)
      .then(c => {
        if (!live) return
        const named = tracker === undefined ? [] : trackerPresets(c, tracker)
        setCatalog({ state: 'ready', presets: tracker === undefined ? c.presets : trackerPresets(c, '') })
        if (named.length === 1) setPane({ kind: 'form', preset: named[0] })
        const at = c.presets.find(p => p.id === startAt)
        if (at) setPane({ kind: 'form', preset: at, tokenOpen: true })
      })
      .catch(() => { if (live) setCatalog({ state: 'failed' }) })
    return () => { live = false }
  }, [open, scope, startAt, tracker])

  const presets = catalog.state === 'ready' ? catalog.presets : null
  const hits = filterPresets(presets ?? [], query)
  const connected = connectedPresetIds(rows)

  return (
    <Modal
      open={open}
      onOpenChange={o => { if (!o) onClose() }}
      size="lg"
      aria-label={pane.kind === 'browse' ? GROUP_COPY.sources.browse : GROUP_COPY.sources.door}
      initialFocusEl={() => document.getElementById('browse-search')}
    >
      <ModalBody>
        {pane.kind === 'form' && offersSignIn(pane.preset) ? (
          <SignInPane
            key={pane.preset!.id}
            preset={pane.preset!}
            another={connected.has(pane.preset!.id)}
            tokenOpen={pane.tokenOpen}
            runsOnThisMachine={runsOnThisMachine}
            busy={busy}
            error={error}
            onBack={() => setPane({ kind: 'browse' })}
            onCancel={onClose}
            onConnect={() => onConnect(pane.preset!)}
            onStartBlank={() => setPane({ kind: 'form', preset: null })}
            onSubmit={onInstallByAddress}
          />
        ) : pane.kind === 'form' ? (
          <ByAddressForm
            // Keyed on the preset: Start blank and a different card are each a fresh form.
            key={pane.preset?.id ?? 'blank'}
            preset={pane.preset}
            runsOnThisMachine={runsOnThisMachine}
            busy={busy}
            error={error}
            onBack={() => setPane({ kind: 'browse' })}
            onStartBlank={() => setPane({ kind: 'form', preset: null })}
            onCancel={onClose}
            onSubmit={onInstallByAddress}
            onReach={connectionService.reach}
          />
        ) : (
          <Box>
            <Text textStyle="h2" color="fg.default" mb="4px">{tracker === undefined ? GROUP_COPY.sources.browse : 'Connect a tracker'}</Text>
            <Text textStyle="bodySmall" color="fg.muted" mb="16px" lineHeight="1.5">
              {tracker === undefined ? 'Servers a step can ask, ready to connect. More appear here as they are proven to work.'
                : 'Pick where its tickets go, then sign in.'}
            </Text>

            <Box position="relative">
              <Box position="absolute" left="12px" top="50%" transform="translateY(-50%)"
                color="fg.muted" pointerEvents="none" aria-hidden="true" lineHeight="0">
                <Search size={15} />
              </Box>
              <Input
                id="browse-search"
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder={searchPlaceholder(presets ? presets.length : null)}
                aria-label="Search integrations"
                autoComplete="off"
                spellCheck={false}
                w="100%"
                pl="36px"
              />
            </Box>

            {/* The cards say nothing until the catalog has answered — an empty grid would be
                the dialog pretending the catalogue is empty — and a failure says so plainly
                and points back at the door, which needs nothing from the catalog. */}
            <Box mt="14px">
            {catalog.state === 'failed' && (
              <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.5">
                Couldn&rsquo;t load the list just now. Close this and add the server by its address.
              </Text>
            )}
            {presets && (hits.length === 0 ? (
              <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.5">
                Nothing by that name yet. Close this and add the server by its address.
              </Text>
            ) : (
              <Grid gap="8px" gridTemplateColumns="repeat(auto-fill, minmax(220px, 1fr))">
                {hits.map(p => (
                  <Button
                    key={p.id}
                    variant="plain"
                    onClick={() => setPane({ kind: 'form', preset: p })}
                    disabled={busy}
                    display="flex" alignItems="center" gap="12px" w="100%" textAlign="left"
                    px="12px" py="10px"
                    border="1px solid" borderColor="border.default" borderRadius="8px" bg="bg.surface"
                    _hover={{ bg: 'bg.hover' }}
                  >
                    {/* Brand: a vendor's logo looks the same here as on its row. */}
                    <VendorMark id={p.id} tone="brand" />
                    <Box flex="1" minW="0">
                      <Text textStyle="h4" color="fg.default" truncate>{p.name}</Text>
                      <Text textStyle="caption" color="fg.muted" mt="1px" truncate>{p.blurb}</Text>
                    </Box>
                    {/* Still pickable: a second row for the same preset is a second org. */}
                    {connected.has(p.id) && (
                      <Text as="span" textStyle="caption" color="success.solid" fontWeight="500"
                        flexShrink="0">
                        Connected
                      </Text>
                    )}
                  </Button>
                ))}
              </Grid>
            ))}
            </Box>

            <Flex mt="22px">
              <Button variant="ghost" size="sm" onClick={onClose}>Close</Button>
            </Flex>
          </Box>
        )}
      </ModalBody>
    </Modal>
  )
}
