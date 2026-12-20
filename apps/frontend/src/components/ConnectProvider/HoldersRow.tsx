// One provider's card on Settings › AI providers, its lines keyed by WHO holds the credential —
// "Everyone in <workspace>" (the team's, on the Varic server) and "Only me" (this computer's) —
// all visible with no click. Connect / Add / Replace / Change open ONE dialog (`ConnectDialog`);
// Remove / Sign out / Disconnect ask in a centered dialog (`ConfirmDialog`). My model opens in
// place on each holder's models and their Test, which runs on the card.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, SegmentedControl, Text } from '@varic/ui'
import { ChevronDown, ChevronRight, RefreshCw } from '@varic/ui/icons'
import type { MethodKind, ProviderDef, ProviderId } from '../../providers/types'
import { extractError } from '../../utils/apiError'
import { isAppBackendHost } from '../../utils/runnerStatus'
import { ConnectedServer } from './server/ConnectedServer'
import { keyHome, statusToView } from './server/endpointState'
import { endpointService } from '../../services/endpointService'
import { ConfirmDialog } from '../ConfirmDialog'
import { ConnectDialog } from './ConnectDialog'
import { forgetProviders } from '../ModelPicker/gatewayReads'
import type { ConnectStep } from './ConnectDialog'
import { MarkTile } from './rowParts'
import { HolderBadge, holderText } from './HolderBadge'

/** The order a run looks for a credential (`utils/keyLookup` lookupSteps). */
const LOOKUP: Who[] = ['project', 'mine', 'team']
import { isHeld } from './target'
import { HOLDER_LINE, HeldLine, LINE_BUTTON, holderMethods, removeAsk, serverCounts } from './holderParts'
import type { Holder, Removing, Who } from './holderParts'


export interface HoldersRowProps {
  def: ProviderDef
  /** How it may connect in the scope the list reads (this computer's in the app, the team's on the web). */
  methods: MethodKind[]
  holders: Holder[]
  /** The workspace's name, for the team's sentences. */
  workspace: string
  /** Open on its models (My model, asked for by `?open=endpoint`). */
  open?: boolean
  /** What spends it ("Claude Code harness · 2 agents · AI Chat"). */
  usedBy?: string
  /** A word under its name ("Needed by the AI you chose"). */
  note?: string
  onChange: (id: ProviderId) => void
}

export function HoldersRow({ def, methods, holders, workspace, open: openAsked, usedBy, note, onChange }: HoldersRowProps) {
  const [form, setForm] = useState<ConnectStep | null>(null)
  const [removing, setRemoving] = useState<{ who: Who; what: Removing } | null>(null)
  const [open, setOpen] = useState(!!openAsked)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const card = useRef<HTMLDivElement>(null)
  useEffect(() => { if (openAsked) card.current?.scrollIntoView({ block: 'start' }) }, [openAsked])
  const lines = holders.map(h => ({ h, held: h.target.held(def.id), ways: holderMethods(def, methods, h) }))
  const any = lines.some(l => isHeld(l.held))
  const held = lines.filter(l => isHeld(l.held))
  const server = methods.includes('server')
  // More than one held: the first a run looks in that can serve is the one spent -- the
  // project's own, then mine on this computer (R590), then the team's -- leaving out a line
  // this scope never spends (`spent: false`). A server none of whose models passed Test server
  // serves nothing.
  const serves = (l: typeof lines[number]) => l.held.key || l.held.plan || (!!l.held.server && serverCounts(l.h.target).pass > 0)
  const spent = held.filter(l => l.h.spent !== false)
  const inUse: Who | undefined = spent.length < 2 ? undefined
    : LOOKUP.map(who => spent.find(l => l.h.who === who && serves(l))).find(Boolean)?.h.who
  const of = (who: Who) => lines.find(l => l.h.who === who)!
  const editable = (h: Holder) => !h.locked && !h.target.error && h.target.canEdit

  // A key changed or was checked: what a picker read of it is out of date -- and so is what one
  // read while the vendor was still being asked.
  const check = (h: Holder) => { forgetProviders(); return h.target.check!(def.id).finally(forgetProviders) }
  // A key just saved is checked with its vendor at once, so its line says what the vendor said.
  const settled = useCallback((keyOf?: Who) => {
    setForm(null)
    forgetProviders()
    const saved = holders.find(h => h.who === keyOf)
    void Promise.all(holders.map(h => h.target.reload())).then(() => {
      onChange(def.id)
      if (saved?.target.check) void check(saved).catch(() => {})
    })
  }, [holders, onChange, def.id])
  // Each line knows whose it is: the dialog starts there, with no "who" to ask.
  const ask = (who: Who, replace = false) => {
    setRemoving(null); setError('')
    const ways = of(who).ways
    const how = server ? 'server' : replace || !ways.some(m => m !== 'api_key') ? 'api_key' : null
    setForm({ who, how, replace })
  }
  const remove = () => {
    if (!removing) return
    const { h } = of(removing.who)
    setBusy(true); setError('')
    // The wizard's line holds nothing stored yet: its own removeKey drops what it holds.
    const act = removing.what === 'plan' ? h.target.signOut(def.id) : h.target.draft ? h.target.removeKey(def.id) : removing.what === 'server'
      ? endpointService.disconnect(h.server).then(() => h.target.reload()) : h.target.removeKey(def.id)
    act.then(() => { forgetProviders(); setRemoving(null); onChange(def.id) })
      .catch(e => setError(extractError(e, 'That didn’t change. Try again.'))).finally(() => setBusy(false))
  }

  const how = [server ? def.methods[0]?.blurb : def.methods.filter(m => methods.includes(m.kind)).map(m => m.label).join(' or '), any && usedBy && `Used by ${usedBy}`, note]
    .filter(Boolean).join(' · ')
  const why = (h: Holder) => h.locked || (h.target.canEdit ? '' : h.who === 'team'
    ? `Only active members of ${workspace} can change team keys.`
    : h.who === 'project' ? 'Only the project’s owner can change its keys.' : 'These can’t be changed here.')

  const actions = (h: Holder, x: typeof lines[number]['held']) => {
    // One style per kind of act, one size: connect is outline, change ghost, take-away ghost in danger.
    if (h.target.error) return <Button variant="ghost" {...LINE_BUTTON} onClick={() => void h.target.reload()}>Try again</Button>
    const off = !editable(h)
    const title = why(h) || undefined
    const drop = { variant: 'ghost', ...LINE_BUTTON, color: 'danger.solid', disabled: off || busy, title } as const
    if (!isHeld(x) || x.inherited) return <Button variant="outline" {...LINE_BUTTON} disabled={off} title={title} onClick={() => ask(h.who)}>{server ? 'Connect' : 'Add'}</Button>
    return <>
      {h.target.check && x.key && <Button variant="ghost" {...LINE_BUTTON} disabled={busy} title="Ask the vendor whether the key works"
        onClick={() => { setBusy(true); setError(''); check(h).catch(() => setError('Couldn’t run the check — try again.')).finally(() => setBusy(false)) }}>
        <RefreshCw size={12} />Check</Button>}
      {(x.key || x.server) && <Button variant="ghost" {...LINE_BUTTON} disabled={off} title={title} onClick={() => ask(h.who, true)}>{server ? 'Change' : 'Replace'}</Button>}
      {(x.key || x.server) && <Button {...drop} onClick={() => { setForm(null); setRemoving({ who: h.who, what: x.server ? 'server' : 'key' }) }}>
        {server ? 'Disconnect' : 'Remove'}</Button>}
      {x.plan && <Button {...drop} onClick={() => { setForm(null); setRemoving({ who: h.who, what: 'plan' }) }}>Sign out</Button>}
    </>
  }

  const dialog = form && <ConnectDialog def={def} workspace={workspace} start={form} onClose={() => setForm(null)} onDone={settled}
    lines={lines.map(l => ({ h: l.h, ways: l.ways, server: l.held.server.replace(/^(?!https?:\/\/).*$/, '') }))} />

  const confirm = removing && (() => {
    const { title, then, act } = removeAsk(def, of(removing.who).h, removing.what, workspace, held.some(l => l.h.who === 'team'))
    return <ConfirmDialog title={title} badge={<HolderBadge who={removing.who} workspace={workspace} />} consequence={then} action={act} busy={busy} error={error}
      onConfirm={remove} onCancel={() => { setRemoving(null); setError('') }} />
  })()

  // A project holding both a Claude plan and a key says which its runs spend (R585).
  const access = lines.find(l => l.h.target.modelAccess && l.held.plan && l.held.key)
  const runsUse = def.id === 'anthropic' && access && <Flex align="center" gap="12px" wrap="wrap" px="16px" pl={{ base: '16px', md: '62px' }}
    pb="12px" fontSize="13px">
    <Text fontWeight={600}>Runs use</Text>
    <SegmentedControl size="sm" value={access.h.target.modelAccess!.value} aria-label="Which Claude connection runs use"
      items={[{ value: 'subscription', label: 'Subscription' }, { value: 'api_key', label: 'API key' }]}
      onChange={v => { setError(''); access.h.target.modelAccess!.set(v as 'subscription' | 'api_key').catch(e => setError(extractError(e, 'Couldn’t change it — try again.'))) }} />
  </Flex>

  const models = server && open && held.length > 0 && <Flex direction="column" gap="16px" px="16px" pl={{ base: '16px', md: '62px' }} pb="14px">
    {held.map(({ h, held: x }) => {
      const view = statusToView(h.target.serverStatus ?? null)
      return view.kind === 'connected' && <ConnectedServer key={h.who} view={view} checks={h.target.serverStatus!.checks} scope={h.server}
        keyNote={keyHome(h.server, isAppBackendHost())} onChanged={() => void h.target.reload()}
        bare={{ label: `${holderText(h.shown ?? h.who, workspace)} · ${x.server.replace(/^https?:\/\//, '')}` }} />
    })}
    <Text fontSize="12.5px" color="fg.muted">Only models that pass can be picked in AI Chat, agents and workflows.</Text>
  </Flex>

  return <Box as="section" ref={card} aria-label={def.label} borderWidth="1px" borderRadius="14px" overflow="hidden"
    borderColor="border.default" bg={any ? 'bg.canvas' : 'bg.subtle'}>
    <Flex align="center" gap="12px" px="16px" py="12px">
      <MarkTile id={def.id} muted={lines.some(l => l.held.check?.ok === false)} />
      <Box flex="1" minW="0"><Text fontWeight={600} fontSize="15px">{def.label}</Text>
        <Text fontSize="12.5px" color="fg.muted" truncate>{how}</Text></Box>
      {server && held.length > 0 && <Button variant="ghost" size="sm" px="6px" aria-expanded={open}
        aria-label={open ? `Hide ${def.label} models` : `Show ${def.label} models`} onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}</Button>}
    </Flex>
    {/* No status on the card itself: each line says its own (one holder connected is not both). */}
    <Box role="list" pl={{ base: '16px', md: '62px' }} pr="16px" pb="6px">
      {lines.map(({ h, held: x }, i) => <Flex key={h.who} role="listitem" {...HOLDER_LINE} borderTopWidth={i ? '1px' : 0}>
        <HolderBadge who={h.shown ?? h.who} workspace={workspace} />
        <Box flex="1" minW="0"><HeldLine def={def} holder={h} held={x} inUse={inUse === h.who} /></Box>
        <Flex flexShrink={0} gap="2px" justify="flex-end" align="center">{!h.unknown && h.target.ready && actions(h, x)}</Flex>
      </Flex>)}
    </Box>
    {runsUse}
    {dialog}
    {confirm}
    {models}
    {error && !removing && <Text role="alert" px="16px" pl={{ base: '16px', md: '62px' }} pb="10px" fontSize="12.5px" color="danger.solid">{error}</Text>}
  </Box>
}
