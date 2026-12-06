// Connect, Add, Replace and Change for one provider card (`HoldersRow`), in ONE dialog: who uses
// it (when the card has more than one holder to ask about), how it connects (a key or this
// computer's sign-in), then the key, the sign-in or the server address. The footer holds the one
// Cancel, Back when a step came before, and the step's own primary action. A refusal (the vendor
// refused the key, the server could not be reached) shows in the dialog, which stays open.
import { useRef, useState } from 'react'
import { Box, Button, ChoiceCards, Field, Flex, Modal, PasswordInput, Text } from '@varic/ui'
import { KeyRound, Server, UserRound } from '@varic/ui/icons'
import type { MethodKind, ProviderDef } from '../../providers/types'
import { SIGN_IN_HELP, providerMethod } from '../../providers/registry'
import { isAppBackendHost } from '../../utils/runnerStatus'
import { ChatGptSignIn } from './ChatGptSignIn'
import { ConnectForm } from './server/ConnectForm'
import { SERVER_PLACEHOLDER } from './server/placeholders'
import { keyHome } from './server/endpointState'
import type { Holder, Who } from './holderParts'
import { HolderBadge } from './HolderBadge'
import { CLEAR_DISABLED, MarkTile } from './rowParts'

const ICON: Record<MethodKind, typeof KeyRound> = { api_key: KeyRound, subscription: UserRound, chatgpt: UserRound, server: Server }
const PLACEHOLDER: Record<Who, string> = { team: SERVER_PLACEHOLDER.cloud, mine: SERVER_PLACEHOLDER.local, project: SERVER_PLACEHOLDER.cloud }

export interface ConnectStep { who: Who | null; how: MethodKind | null; replace: boolean }

export interface ConnectDialogProps {
  def: ProviderDef
  lines: { h: Holder; ways: MethodKind[]; server: string }[]
  workspace: string
  start: ConnectStep
  onClose: () => void
  /** It landed: the card reads again. `keyOf`: whose API key was just saved, when one was. */
  onDone: (keyOf?: Who) => void
}

const howFor = (server: boolean, ways: MethodKind[], replace: boolean): MethodKind | null =>
  server ? 'server' : replace || !ways.some(m => m !== 'api_key' && m !== 'server') ? 'api_key' : null

export function ConnectDialog({ def, lines, workspace, start, onClose, onDone }: ConnectDialogProps) {
  const server = def.methods.some(m => m.kind === 'server')
  const [step, setStep] = useState<ConnectStep>(start)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [waiting, setWaiting] = useState(false)
  // A server save in flight (the embedded form's own): Cancel waits for it.
  const [saving, setSaving] = useState(false)
  // A one-click sign-in this machine cannot do ('unsupported': Windows has no PTY): the token
  // is pasted instead, and the sign-in button is not offered again.
  const [pasteOnly, setPasteOnly] = useState(false)
  const [error, setError] = useState('')
  // Leaving while a sign-in waits abandons it, so the shell is not left capturing (and a second
  // Sign in is not refused as "already connecting").
  const close = () => {
    if (waiting) holder?.target.transport?.('subscription').clear?.(def.id)
    onClose()
  }
  const field = useRef<HTMLInputElement>(null)
  // The footer's right end: where an embedded server form puts Test and Connect.
  const [slot, setSlot] = useState<HTMLDivElement | null>(null)
  const of = (who: Who) => lines.find(l => l.h.who === who)!
  const plan = def.methods.find(m => m.personal)
  const noun = server ? 'server' : 'key'
  const holder = step.who ? of(step.who).h : null
  const asked = { who: start.who === null, how: start.how === null }
  const back = step.how && asked.how ? () => setStep({ ...step, how: null })
    : step.who && asked.who ? () => setStep({ ...step, who: null, how: null }) : null
  const title = step.replace ? (server ? `Change the ${def.label} server` : `Replace the ${def.label} key`) : `Connect ${def.label}`
  // What the holder means, said once, at reading size.
  const whose = (who: Who) => (who === 'team' ? `Teammates and cloud agents use it. Billed to ${workspace}. Kept encrypted on the Varic server.`
    : who === 'project' ? 'Only this project uses it.' : 'Stays on this computer. Teammates never see it.')
  const pick = (patch: Partial<ConnectStep>) => { setError(''); setValue(''); setStep({ ...step, ...patch }) }

  const save = async () => {
    if (!holder || busy || !value.trim()) return
    const method = step.how === 'subscription' ? 'subscription' : 'api_key'
    const lane = holder.target.transport?.(method)
    const refused = lane?.reject?.(def.id, value.trim())
    if (refused) { setError(refused); return }
    setBusy(true); setError('')
    const res = await lane?.save?.(def.id, value.trim()).catch(() => ({ ok: false, error: 'That didn’t save. Try again.' }))
    setBusy(false)
    if (res?.ok) onDone(method === 'api_key' ? holder.who : undefined)
    else setError(res?.error || 'That didn’t save. Try again.')
  }
  const signIn = async () => {
    const lane = holder?.target.transport?.('subscription')
    if (!lane?.start) return
    setWaiting(true); setError('')
    const res = await lane.start(def.id).catch(() => ({ ok: false, error: 'The sign-in didn’t finish. Try again.' }))
    setWaiting(false)
    if (res.ok) onDone()
    else {
      if ((res as { code?: string }).code === 'unsupported') setPasteOnly(true)
      setError(res.error || 'The sign-in didn’t finish. Try again.')
    }
  }

  const whoCards = <ChoiceCards columns={2} gap="12px" aria-label={`Who uses this ${def.label} ${noun}?`} value=""
    onChange={w => pick({ who: w as Who, how: howFor(server, of(w as Who).ways, step.replace) })}
    items={lines.map(({ h }) => ({ value: h.who, title: <HolderBadge who={h.who} workspace={workspace} />, description: whose(h.who) }))} />
  const howCards = holder && <ChoiceCards columns={2} gap="12px" aria-label={`How to connect ${def.label}`} value=""
    onChange={m => pick({ how: m as MethodKind })}
    items={of(holder.who).ways.filter(m => m !== 'server').map(m => {
      const d = def.methods.find(x => x.kind === m)!
      const Icon = ICON[m]
      return { value: m, title: <><Icon size={16} />{d.action ?? 'Paste an API key'}</>,
        description: d.personal ? <>Uses your plan. Only on this computer, never for the team.
          <Text as="span" display="block" fontSize="12px" color="warning.solid">{SIGN_IN_HELP}</Text></> : 'Billed to your own account.' }
    })} />
  const oneClick = step.how === 'subscription' && !pasteOnly && !!holder?.target.transport?.('subscription').start
  const keyField = (step.how === 'api_key' || (step.how === 'subscription' && !oneClick)) && holder && <Field
    label={step.how === 'api_key' ? `${def.label} API key` : `${plan?.label ?? def.label} token`}>
    <PasswordInput ref={field} value={value} toggleLabel="API key" autoFocus disabled={busy}
      placeholder={step.how === 'api_key' ? providerMethod(def.id, 'api_key')?.placeholder ?? '' : 'sk-ant-oat01-…'}
      onChange={e => { setValue(e.target.value); setError('') }}
      onKeyDown={e => { if (e.key === 'Enter') void save() }} />
  </Field>
  const body = !step.who ? <><Text fontWeight={500}>Who uses this {noun}?</Text>{whoCards}</>
    : !step.how ? <>{holder?.who === 'team' && plan && <Text fontSize="12.5px" color="fg.muted">{plan.label} works only on this computer, so the team uses an API key.</Text>}{howCards}</>
      : step.how === 'server' && holder?.target.serverFields ? holder.target.serverFields
      : step.how === 'server' && holder ? <ConnectForm scope={holder.server} keyNote={keyHome(holder.server, isAppBackendHost())}
        urlPlaceholder={holder.placeholder ?? PLACEHOLDER[holder.who]} initialUrl={step.replace ? of(holder.who).server : ''} onConnected={() => onDone()}
        actions={slot} onSaving={setSaving} />
        : step.how === 'chatgpt' && holder ? <ChatGptSignIn {...('projectId' in holder.target.scope ? { projectId: holder.target.scope.projectId }
          : { workspaceId: (holder.target.scope as { workspaceId: number }).workspaceId })} onDone={() => onDone()} />
          : oneClick ? <Text fontSize="13px" color="fg.muted">{waiting ? 'Finish signing in in your browser. This stays open 5 minutes.'
            : `Signs ${plan?.label ?? def.label} in on this computer. Never sent to the Varic server.`}</Text>
            : keyField
  const team = step.who === 'team' && plan && !server && step.how
    ? <Text fontSize="12.5px" color="fg.muted">{plan.label} works only on this computer, so the team uses an API key.</Text> : null

  return (
    <Modal open size="lg" aria-label={title} initialFocusEl={() => field.current}
      onOpenChange={o => { if (!o && !busy && !saving) close() }}>
      <Modal.Header>
        <Flex align="center" gap="10px" wrap="wrap"><MarkTile id={def.id} /><Modal.Title>{title}</Modal.Title>
          {step.who && <HolderBadge who={step.who} workspace={workspace} />}</Flex>
      </Modal.Header>
      <Modal.Body>
        <Box display="flex" flexDirection="column" gap="12px">
          {step.who && step.how !== 'server' && <Text fontSize="14px">{whose(step.who)}</Text>}
          {/* What a key of this provider is, in the registry's one line -- every provider's. */}
          {step.who && step.how === 'api_key' && <Text fontSize="12.5px" color="fg.muted">{providerMethod(def.id, 'api_key')?.blurb}</Text>}
          {team}
          {body}
          {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
        </Box>
      </Modal.Body>
      <Modal.Footer>
        {back && <Button variant="ghost" onClick={() => { setError(''); back() }} disabled={busy || waiting} mr="auto">Back</Button>}
        {/* The wizard's server fields are held as typed: nothing to commit, so the dialog is done. */}
        <Button variant="outline" onClick={close} disabled={busy || saving}>{step.how === 'server' && holder?.target.serverFields ? 'Done' : 'Cancel'}</Button>
        {keyField && <Button onClick={() => void save()} disabled={busy || !value.trim()} {...CLEAR_DISABLED}>{busy ? 'Saving…' : 'Save'}</Button>}
        {oneClick && <Button onClick={() => void signIn()} disabled={waiting} {...CLEAR_DISABLED}>{waiting ? 'Waiting…' : plan?.action ?? 'Sign in'}</Button>}
        {step.how === 'server' && !holder?.target.serverFields && <Flex ref={setSlot} gap="2.5" align="center" />}
      </Modal.Footer>
    </Modal>
  )
}
