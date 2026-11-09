// The hand-rolled combobox for the join step: debounced search, roving
// aria-activedescendant, and the two-stage Escape.
import { useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Search } from '@varic/ui/icons'
import { Badge, Box, Button, Flex, Input, Label, Text } from '@varic/ui'
import { devtoolsService } from '../../services'
import { SEARCH_DEBOUNCE_MS, SEARCH_MIN_CHARS } from './helpers'
import type { WorkspaceHit } from './helpers'
import { Ring } from './chrome'
import { WorkspaceIdentity } from './tiles'

interface TypeaheadProps {
  busyId: number | null
  onRequest: (row: WorkspaceHit) => void
  onCreateInstead: () => void
}

/**
 * Hand-rolled combobox — @varic/ui has no Combobox, and a plain filtered list without
 * aria-activedescendant leaves keyboard users with a text field whose results they can see
 * but never reach.
 */
function WorkspaceTypeahead({ busyId, onRequest, onCreateInstead }: TypeaheadProps) {
  const baseId = useId()
  const inputId = `${baseId}-input`
  const listboxId = `${baseId}-listbox`

  const [query, setQuery] = useState('')
  // null until a search has actually settled — that is what separates "no matches" from "we
  // have not asked yet", and the two need different copy.
  const [hits, setHits] = useState<WorkspaceHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [failed, setFailed] = useState(false)
  const [dismissed, setDismissed] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const seq = useRef(0)

  const term = query.trim()
  const tooShort = term.length < SEARCH_MIN_CHARS
  const rows = hits ?? []
  const showListbox = !tooShort && !dismissed && !searching && rows.length > 0

  useEffect(() => {
    // Bump on entry AND in cleanup: a keystroke invalidates the flight in progress, so a slow
    // answer to an older term can never repaint a newer term's results, and an in-flight
    // answer can never land after unmount.
    seq.current += 1
    const mine = seq.current
    setActiveIndex(-1)
    if (term.length < SEARCH_MIN_CHARS) {
      setHits(null); setSearching(false); setFailed(false)
      return
    }
    setSearching(true); setFailed(false)
    const timer = setTimeout(() => {
      devtoolsService.searchWorkspaces(term)
        .then(rows => { if (seq.current === mine) { setHits(rows); setSearching(false) } })
        .catch(() => { if (seq.current === mine) { setHits([]); setFailed(true); setSearching(false) } })
    }, SEARCH_DEBOUNCE_MS)
    return () => { clearTimeout(timer); seq.current += 1 }
  }, [term])

  useEffect(() => {
    if (activeIndex < 0) return
    document.getElementById(`${baseId}-option-${activeIndex}`)?.scrollIntoView({ block: 'nearest' })
  }, [activeIndex, baseId])

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      // First Escape retracts the panel, a second clears the field — the combobox convention,
      // and the only way to abandon a query without reaching for the mouse.
      if (!tooShort && !dismissed) { setDismissed(true); setActiveIndex(-1) } else { setQuery('') }
      return
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (tooShort) return
      if (dismissed) { setDismissed(false); return }
      if (rows.length === 0) return
      const delta = event.key === 'ArrowDown' ? 1 : -1
      setActiveIndex(previous => {
        const next = previous + delta
        if (next < 0) return rows.length - 1
        return next >= rows.length ? 0 : next
      })
      return
    }
    if (event.key === 'Enter') {
      event.preventDefault()
      const row = activeIndex >= 0 ? rows[activeIndex] : undefined
      if (row && row.join_policy === 'request' && busyId == null) onRequest(row)
    }
  }

  return (
    <Box>
      <Text textStyle="h3" mb="4px">Join a workspace</Text>
      <Text textStyle="bodySmall" color="fg.muted" mb="16px">
        Search by name. Only workspaces that chose to be findable show up here.
      </Text>

      <Label htmlFor={inputId} display="block" mb="6px">Workspace name</Label>
      <Box position="relative">
        <Box
          position="absolute" left="10px" top="50%" transform="translateY(-50%)"
          display="flex" color="fg.muted" pointerEvents="none"
        >
          <Search size={14} aria-hidden="true" />
        </Box>
        <Input
          id={inputId} pl="30px" value={query} onKeyDown={handleKeyDown}
          onChange={event => { setQuery(event.target.value); setDismissed(false) }}
          placeholder="Acme, acme-design…" autoFocus autoComplete="off" spellCheck={false}
          role="combobox" aria-expanded={showListbox} aria-controls={listboxId} aria-autocomplete="list"
          aria-activedescendant={showListbox && activeIndex >= 0 ? `${baseId}-option-${activeIndex}` : undefined}
        />
      </Box>

      {/* Status line, deliberately outside the listbox: a live region wrapped around the
          options would re-read all eight rows on every keystroke. */}
      <Box role="status" aria-live="polite" mt="8px" minH="18px">
        {tooShort ? (
          <Text textStyle="caption" color="fg.muted">Type at least {SEARCH_MIN_CHARS} characters.</Text>
        ) : dismissed ? (
          // Escape hid the panel. Saying so beats a count that describes a list nobody can
          // see, and it names the key that brings the list back.
          <Text textStyle="caption" color="fg.muted">Results hidden. Press the down arrow to show them again.</Text>
        ) : searching ? (
          <Flex align="center" gap="8px">
            <Ring size={12} />
            <Text textStyle="caption" color="fg.muted">Searching…</Text>
          </Flex>
        ) : failed ? (
          <Text textStyle="caption" color="danger.solid">
            Search is unavailable right now. Change the name to try again.
          </Text>
        ) : rows.length > 0 ? (
          <Text textStyle="caption" color="fg.muted">
            {rows.length === 1 ? '1 workspace' : `${rows.length} workspaces`} found. Use the arrow keys to choose one.
          </Text>
        ) : hits !== null ? (
          <Text textStyle="caption" color="fg.muted">No workspaces found.</Text>
        ) : null}
      </Box>

      {/* Kept mounted so the input's aria-controls always resolves; hidden rather than
          unmounted when there is nothing to show. */}
      <Box
        id={listboxId} role="listbox" aria-label="Matching workspaces"
        display={showListbox ? 'block' : 'none'} mt="6px" maxH="260px" overflowY="auto"
        border="1px solid" borderColor="border.default" borderRadius="6px" bg="bg.surface"
      >
        {rows.map((row, index) => {
          // The server 404s a request against an invite-only workspace, so the row says so
          // rather than offering a button that cannot work.
          const requestable = row.join_policy === 'request'
          const active = index === activeIndex
          return (
            <Flex
              key={row.id} id={`${baseId}-option-${index}`} role="option" aria-selected={active}
              aria-disabled={!requestable || undefined}
              align="center" justify="space-between" gap="10px" px="10px" py="8px"
              cursor={requestable ? 'pointer' : 'default'} bg={active ? 'bg.hover' : 'transparent'}
              borderBottom="1px solid" borderColor="border.subtle" _last={{ borderBottomWidth: '0' }}
              onMouseEnter={() => setActiveIndex(index)}
              onClick={() => { if (requestable && busyId == null) onRequest(row) }}
            >
              <WorkspaceIdentity name={row.name} slug={row.slug} bucket={row.member_bucket} />
              {requestable ? (
                // tabIndex -1: an option must not hold a tab stop — the input owns focus for
                // the whole widget. The row handles click and Enter; this is the affordance.
                <Button
                  size="sm" variant="outline" tabIndex={-1} flexShrink={0}
                  loading={busyId === row.id} disabled={busyId != null}
                  onClick={event => { event.stopPropagation(); onRequest(row) }}
                >
                  Request
                </Button>
              ) : (
                <Badge tone="neutral" flexShrink={0}>Invite only</Badge>
              )}
            </Flex>
          )
        })}
      </Box>

      {!tooShort && !dismissed && !searching && !failed && hits !== null && rows.length === 0 && (
        <Box border="1px solid" borderColor="border.default" borderRadius="10px" px="14px" py="14px" mt="6px">
          <Text textStyle="bodySmall" fontWeight={600} mb="4px">Nothing matched “{term}”</Text>
          <Text textStyle="bodySmall" color="fg.muted" mb="12px">
            Plenty of workspaces are invite-only and never appear in search. If your team already has one, ask them for
            an invite — otherwise start your own.
          </Text>
          <Button variant="outline" size="sm" onClick={onCreateInstead}>Create it instead</Button>
        </Box>
      )}
    </Box>
  )
}

export { WorkspaceTypeahead }
