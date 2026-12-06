// The right pane of a gateway's one row (`gateway.ts`): who bills it and on whose key, then a
// field that takes a model name or id. Typing lists matches from the gateway's own list; an
// exact `vendor/model` the list does not know can be used as typed; an empty field lists what
// the workspace used before. Not connected, or its key refused: the reason and the one act that
// lifts it. A combobox over a listbox: arrows move, Enter takes the highlighted row.
import { useEffect, useState } from 'react'
import type { KeyboardEvent, RefObject } from 'react'
import { Badge, Box, Button, Flex, Input, Link, Text, VStack } from '@varic/ui'
import { providerDef, providerDot, providerLabel, providerMethod } from '../../providers/registry'
import { idParts, isExactId, keyTail, keyWords, metaLine, ownId, rankMatches } from './gateway'
import type { GatewayData, GatewayRow } from './useGateway'
import { ProviderDot } from './rows'

const SHOWN = 6
/** How long a read may take before the pane says it is waiting: a quick one never flashes. */
const WAIT_MS = 300

interface Option { id: string; meta: string; lead?: string }

interface GatewayPaneProps {
  row: GatewayRow
  data: GatewayData
  text: string
  setText: (text: string) => void
  /** The model of this gateway the picker holds now, '' when none. */
  selectedId: string
  onPick: (id: string) => void
  /** Why Connect cannot start here (null when it can), and the connect itself. */
  connectBlocked: string | null
  onConnect: () => void
  /** The picker is open: closed, this pane is still mounted (hidden) and asks for nothing. */
  open: boolean
  /** Asks for the gateway's list, when this pane shows: on each open, and `load` reads once. */
  onShow: () => void
  inputRef: RefObject<HTMLInputElement>
  baseId: string
}

function useLate(waiting: boolean): boolean {
  const [late, setLate] = useState(false)
  useEffect(() => {
    if (!waiting) { setLate(false); return }
    const timer = window.setTimeout(() => setLate(true), WAIT_MS)
    return () => window.clearTimeout(timer)
  }, [waiting])
  return waiting && late
}

/** `anthropic/` muted, the model after it, and a Free tag that is never cut. */
function modelId(id: string) {
  const { vendor, model } = idParts(id)
  const free = model.endsWith(':free')
  return <>
    <Text as="span" fontFamily="mono" fontSize="12px" fontWeight="500" truncate title={id}>
      {vendor && <Text as="span" fontFamily="mono" fontSize="inherit" color="fg.muted" fontWeight="400">{vendor}/</Text>}
      {free ? model.slice(0, -':free'.length) : model}
    </Text>
    {free && <Badge tone="neutral" variant="outline" shape="pill" size="sm" flexShrink={0}>Free</Badge>}
  </>
}

export function GatewayPane({ row, data, text, setText, selectedId, onPick, connectBlocked, onConnect, open, onShow, inputRef, baseId }: GatewayPaneProps) {
  const { provider, state } = row
  const name = providerLabel(provider)
  const dot = providerDot(provider)
  const [active, setActive] = useState(0)
  useEffect(() => { if (open && state === 'ok') onShow() }, [provider, state, open])
  const listing = data.listing
  const q = ownId(provider, text, listing?.models)
  const waitingList = state === 'ok' && !!q && !listing
  const waitingUsed = state === 'ok' && !q && data.used === undefined
  const late = useLate(waitingList || waitingUsed || state === 'wait')

  const head = <Flex align="center" gap="8px">
    <Box opacity={state === 'ok' ? 1 : 0.5}><ProviderDot color={dot} size="10px" radius="3px" /></Box>
    <Text textStyle="h4" truncate>{name}</Text>
  </Flex>

  if (state !== 'ok') {
    const key = `${keyWords(data.key, data.workspace)}${keyTail(data.key) ? ` ${keyTail(data.key)}` : ''}`
    return <VStack align="stretch" gap="10px">
      {head}
      {state === 'none' && <>
        <Text textStyle="bodySmall" color="fg.default">{name} isn’t connected.</Text>
        <Text textStyle="caption" color="fg.muted">{providerMethod(provider, 'api_key')?.blurb}</Text>
      </>}
      {state === 'bad' && <>
        <Text textStyle="bodySmall" color="danger.solid" role="alert">{name} refused {key}.</Text>
        <Text textStyle="caption" color="fg.muted">Its models can’t run until the key is replaced.</Text>
      </>}
      {state === 'off' && <Text textStyle="bodySmall" color="fg.default">{row.reason}.</Text>}
      {state === 'wait' && late && <Text textStyle="caption" color="fg.muted" role="status">Loading…</Text>}
      {(state === 'none' || state === 'bad') && (connectBlocked
        ? <Text textStyle="caption" color="fg.muted">{connectBlocked}</Text>
        : <Button variant="outline" size="sm" alignSelf="start" onClick={onConnect}>
          {state === 'bad' ? 'Replace key' : `Connect ${name}`}</Button>)}
    </VStack>
  }

  const byId = new Map((listing?.models ?? []).map(m => [m.id, m]))
  const matches = q && listing ? rankMatches(listing.models, q) : []
  const unavailable = listing?.source === 'unavailable'
  // An exact id the list does not hold: the list leaves some models out, and may not be in yet.
  const asTyped = isExactId(provider, q) && !matches.some(m => m.id === q)
  const options: Option[] = q
    ? [...matches.slice(0, SHOWN).map(m => ({ id: m.id, meta: metaLine(m) })),
      ...(asTyped ? [{ id: q, lead: 'Use as typed:', meta: `A wrong ID fails when it runs, with ${name}’s error.` }] : [])]
    : (data.used ?? []).map(u => ({ id: u.id, meta: byId.has(u.id) ? metaLine(byId.get(u.id)!) : '' }))
  const at = Math.min(active, options.length - 1)
  const optionId = (i: number) => `${baseId}-gw-${i}`
  const listId = `${baseId}-gw-list`

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (options.length) setActive(Math.max(0, Math.min(at + (e.key === 'ArrowDown' ? 1 : -1), options.length - 1)))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (options[at]) onPick(options[at].id)
    }
  }

  const where = data.workspace || 'this workspace'
  const page = providerDef(provider)?.models_page
  const tail = keyTail(data.key)
  return <VStack align="stretch" gap="10px">
    {head}
    <Box borderWidth="1px" borderColor="border.default" borderRadius="8px" px="10px" py="8px" bg="bg.subtle">
      <Text fontSize="12.5px" color="fg.default">
        <Text as="span" fontSize="inherit" fontWeight="600">Billed by {name}</Text>
        {data.key?.whose && <>, on {keyWords(data.key, data.workspace)}{tail && <Text as="span" fontSize="inherit" fontFamily="mono">{` ${tail}`}</Text>}</>}
      </Text>
    </Box>
    <Input ref={inputRef} size="sm" placeholder="Type a model name or ID" value={text} autoComplete="off"
      onChange={e => { setText(e.target.value); setActive(0) }} onKeyDown={onKeyDown}
      role="combobox" aria-haspopup="listbox" aria-label={`${name} model`} aria-autocomplete="list" aria-expanded={options.length > 0}
      aria-controls={listId} aria-activedescendant={options.length ? optionId(at) : undefined} />
    {page && <Text textStyle="caption" color="fg.muted">Not sure of the name?{' '}
      <Link href={page} target="_blank" rel="noreferrer" color="accent.solid" fontWeight={500} textDecoration="underline">Browse {name}’s models</Link>
      {' '}and copy an ID.</Text>}
    {q && matches.length > 0 && <Text textStyle="label" color="fg.muted">On {name}</Text>}
    {!q && options.length > 0 && <Text textStyle="label" color="fg.muted">Used before</Text>}
    {q && unavailable && <Text textStyle="caption" color="fg.muted">
      Couldn’t load {name}’s models, so there are no suggestions. An exact ID still works.</Text>}
    {q && listing && !unavailable && !matches.length && <Text textStyle="caption" color="fg.muted">No {name} model matches “{q}”.</Text>}
    <VStack id={listId} role="listbox" aria-label={q ? `${name} models` : 'Used before'} align="stretch" gap="1px"
      display={options.length ? 'flex' : 'none'}>
      {options.map((o, i) => <Box key={o.id} id={optionId(i)} role="option" aria-selected={o.id === selectedId}
        borderRadius="5px" px="8px" py="6px" minW="0" cursor="pointer" userSelect="none"
        bg={o.id === selectedId ? 'accent.subtle' : i === at ? 'bg.hover' : undefined}
        onMouseEnter={() => setActive(i)} onClick={() => onPick(o.id)}>
        <Flex align="center" gap="8px" minW="0">
          <ProviderDot color={dot} size="6px" radius="2px" />
          {o.lead && <Text as="span" fontSize="12px" color="fg.muted" flexShrink={0}>{o.lead}</Text>}
          {modelId(o.id)}
          {o.id === selectedId && <Text as="span" textStyle="caption" color="accent.solid" ml="auto">✓</Text>}
        </Flex>
        {o.meta && <Text textStyle="caption" color="fg.muted" ml="14px" fontVariantNumeric="tabular-nums">{o.meta}</Text>}
      </Box>)}
    </VStack>
    {q && matches.length > SHOWN && <Text textStyle="caption" color="fg.muted">{matches.length - SHOWN} more. Keep typing to narrow.</Text>}
    {q && listing && !matches.length && !asTyped && <Text textStyle="caption" color="fg.muted">An exact ID looks like vendor/model.</Text>}
    {late && <Text textStyle="caption" color="fg.muted" role="status">{waitingList ? `Looking up ${name}’s models…` : 'Loading…'}</Text>}
    {!q && data.used && (data.used.length > 0
      ? <Text textStyle="caption" color="fg.muted">{data.here ? `Models used on this computer in ${where}.` : `Models anyone in ${where} has used.`}</Text>
      : <Text textStyle="caption" color="fg.muted">{data.here ? `Models used on this computer in ${where} are remembered here, so next time you just pick.`
        : `Models used in ${where} are remembered here, so next time you or a teammate just pick.`}</Text>)}
    {selectedId && <Text textStyle="caption" color="fg.muted">{idParts(selectedId).model} has no reasoning controls.</Text>}
  </VStack>
}
