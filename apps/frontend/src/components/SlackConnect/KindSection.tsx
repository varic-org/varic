// One kind in the Slack dialog — Cloud or This computer. Managed here: connect (Add to Slack,
// or your own app), or what is connected — its facts, the /invite line, Advanced › Approvers,
// Reconnect and Disconnect. Not managed here (the other page owns it): its status and the door.
import { useState } from 'react'
import { Box, Button, Field, Flex, Input, Text } from '@varic/ui'
import { ChevronDown, Copy } from '@varic/ui/icons'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { SlackScope } from '../../services/agentsTriggerService'
import type { SlackConnection, SlackKind } from '../../services/agentsTriggerTypes'
import { extractError } from '../../utils/apiError'
import { Spinner } from '../../pages/DevToolsPage/AgentsLocalTab/threadParts'
import { KINDS, OPEN_NOTE, appLabel, errorCopy, handle, readOnlyLine } from './model'
import { Alert, KindIcon, LinkButton, Note, SlackBadge, UI, copyText } from './parts'

export interface KindSectionProps {
  /** Not the panel's first row: draw the line above it. */
  divided?: boolean
  kind: SlackKind
  /** This page's backend holds this kind. Otherwise its page is elsewhere: `onElsewhere`. */
  manage: boolean
  status: SlackConnection | null | 'unread'
  scope: SlackScope
  oauthAvailable: boolean
  oauthWait: boolean
  /** A failed Add to Slack, in words ('' when none). */
  oauthError: string
  onAddToSlack: () => void
  onCancelOAuth: () => void
  onOwn: (reconnect: boolean) => void
  onChanged: (s: SlackConnection) => void
  onElsewhere: () => void
}

function Connected({ kind, s, scope, onOwn, onAddToSlack, onChanged }: {
  kind: SlackKind; s: SlackConnection; scope: SlackScope; onOwn: (reconnect: boolean) => void; onAddToSlack: () => void
  onChanged: (s: SlackConnection) => void
}) {
  const k = KINDS[kind]
  const [adv, setAdv] = useState(s.approvers.length > 0)
  const [approvers, setApprovers] = useState(s.approvers.join(', '))
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const at = handle(s, kind)
  const reconnect = () => (s.via === 'varic' ? onAddToSlack() : onOwn(s.via === 'own'))
  const act = async (call: () => Promise<SlackConnection>, fallback: string) => {
    setBusy(true); setError('')
    try { onChanged(await call()); setConfirm(false) } catch (e) { setError(extractError(e, fallback)) } finally { setBusy(false) }
  }
  const saveApprovers = () => {
    if (approvers.trim() === s.approvers.join(', ')) return
    void act(() => service.slackApprovers(scope, approvers), 'Could not save the approvers.')
  }
  const facts: [string, string][] = [['Slack workspace', s.team], ['Slack app', appLabel(s)], ['Lives', k.lives], ['Serves', k.serves]]
  return <Flex direction="column" gap="12px">
    {s.connecting && !s.listening && <Flex align="center" gap="6px" fontSize="13px" color="fg.muted"><Spinner />{s.reason}</Flex>}
    {!s.listening && !s.connecting && <Alert what={`Not listening — ${s.reason}`}
      fix={kind === 'computer' ? 'Agents on this computer can’t hear Slack until you reconnect.' : 'Cloud agents can’t hear Slack until you reconnect.'}>
      <Button size="sm" onClick={reconnect}>Reconnect</Button></Alert>}
    <Box as="dl" display="grid" gridTemplateColumns="130px 1fr" rowGap="4px" m="0" fontSize="13px">
      {facts.map(([t, d]) => <Box key={t} display="contents"><Text as="dt" color="fg.muted">{t}</Text><Text as="dd" m="0">{d || '—'}</Text></Box>)}
    </Box>
    {s.shared_from && <Text fontSize="12px" color="fg.muted">Shared from {s.shared_from}.</Text>}
    {s.listening && <Box>
      <Text textStyle="label" color="fg.muted" mb="6px">Invite @{at} to a channel</Text>
      <Flex align="center" gap="8px" px="10px" py="6px" borderRadius="6px" bg="bg.subtle" w="fit-content">
        <Text as="code" fontFamily="mono" fontSize="13px">/invite @{at}</Text>
        <Button size="sm" variant="ghost" aria-label={`Copy /invite @${at}`} onClick={() => void copyText(`/invite @${at}`, `Copied /invite @${at}`)}><Copy size={13} />Copy</Button>
      </Flex>
      <Text fontSize="12px" color="fg.muted" mt="6px">Send it in a channel, then mention @{at} there.</Text>
      {!!s.missing_channels?.length && <Text fontSize="12px" color="warning.solid" mt="4px">
        Not in {s.missing_channels.map(c => `#${c.name || c.id}`).join(', ')} yet — a trigger names it.</Text>}
    </Box>}
    {!s.shared_from && <Box>
      <Button variant="ghost" size="sm" aria-expanded={adv} aria-controls={`slack-adv-${kind}`} onClick={() => setAdv(v => !v)}>
        Advanced<ChevronDown size={14} /></Button>
      {adv && <Box id={`slack-adv-${kind}`} pt="8px">
        <Field label="Approvers" helperText="Slack user IDs who may approve paid runs. Empty = anyone in the channel. Find an ID in Slack: profile › ⋯ › Copy member ID.">
          <Input fontFamily="mono" autoComplete="off" placeholder="U02AB3CD4, U07XY9ZQ1" value={approvers} disabled={busy}
            onChange={e => setApprovers(e.target.value)} onBlur={saveApprovers} /></Field>
      </Box>}
    </Box>}
    {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    {!s.shared_from && (confirm
      ? <Box role="group" aria-labelledby={`slack-dq-${kind}`} p="12px" borderRadius="8px" bg="danger.subtle">
        <Text id={`slack-dq-${kind}`} fontSize="13px"><UI>Disconnect {k.name}?</UI> {k.serves} stop answering in Slack until you connect again.
          {s.via === 'own' ? ' Your Slack app stays in Slack.' : ''}</Text>
        <Flex gap="8px" mt="8px">
          <Button size="sm" variant="danger" disabled={busy}
            onClick={() => void act(() => service.connectSlack(scope, '', ''), 'Could not disconnect Slack.')}>Disconnect</Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirm(false)}>Cancel</Button></Flex>
      </Box>
      : <Flex gap="8px">{s.listening && <Button size="sm" variant="ghost" onClick={reconnect}>Reconnect</Button>}
        <Button size="sm" variant="ghost" color="danger.solid" onClick={() => setConfirm(true)}>Disconnect</Button></Flex>)}
  </Flex>
}

export function KindSection(p: KindSectionProps) {
  const k = KINDS[p.kind]
  const s = p.status === 'unread' ? null : p.status
  const head = <Box>
    <Flex align="center" gap="8px"><KindIcon kind={p.kind} />
      <Text as="h3" id={`slack-k-${p.kind}`} tabIndex={-1} fontWeight={600} fontSize="15px" flex="1">{k.name}</Text>
      {p.oauthWait && p.kind === 'cloud'
        ? <Flex align="center" gap="6px" fontSize="12px" color="fg.muted"><Spinner />Waiting for Slack</Flex>
        : p.status !== 'unread' && <SlackBadge status={s} />}</Flex>
    <Text fontSize="12.5px" color="fg.muted" pl="24px">{k.forLine}</Text>
  </Box>
  let body
  if (!p.manage) {
    body = <Flex direction="column" gap="8px">
      {p.status === 'unread' ? p.kind === 'cloud' && <Text fontSize="13px" color="fg.muted">Couldn’t read it from here.</Text>
        : s && <Text fontSize="13px" color="fg.muted">{readOnlyLine(p.kind, s)}{s.connected && !s.listening ? ` — ${s.reason}` : ''}</Text>}
      <Box><Button size="sm" variant="outline" onClick={p.onElsewhere}>
        {p.kind !== 'computer' ? 'Manage Cloud' : p.status === 'unread' ? 'Open in this app' : s?.connected ? 'Manage in this app' : 'Set up in this app'}</Button></Box>
    </Flex>
  } else if (p.oauthWait && p.kind === 'cloud') {
    body = <Flex direction="column" gap="8px">
      <Text fontSize="13px" color="fg.muted">Finish in your browser: pick your workspace, then <UI>Allow</UI>. If apps need approval, Slack asks your admin.</Text>
      <Box><Button size="sm" variant="ghost" onClick={p.onCancelOAuth}>Cancel</Button></Box></Flex>
  } else if (s?.connected) {
    body = <Connected kind={p.kind} s={s} scope={p.scope} onOwn={p.onOwn} onAddToSlack={p.onAddToSlack} onChanged={p.onChanged} />
  } else if (p.kind === 'cloud') {
    const taken = p.oauthError.includes('already connected')
    body = <Flex direction="column" gap="8px">
      {p.oauthError && (taken ? <Alert {...errorCopy('taken')} slack="team_already_bound">
        <Button size="sm" variant="outline" onClick={p.onAddToSlack}>Try again</Button></Alert>
        : <Text role="alert" fontSize="13px" color="danger.solid">{p.oauthError}</Text>)}
      {p.oauthAvailable ? <>
        <Flex gap="10px" align="center" wrap="wrap"><Button size="lg" onClick={p.onAddToSlack}>Add to Slack</Button>
          <Text fontSize="12px" color="fg.muted">or</Text><LinkButton onClick={() => p.onOwn(false)}>{k.ownButton}</LinkButton></Flex>
        <Text fontSize="12px" color="fg.muted">Add to Slack opens Slack in your browser. Pick your workspace, then Allow.</Text></>
        : <><Box><Button size="lg" onClick={() => p.onOwn(false)}>{k.ownButton}</Button></Box>
          <Text fontSize="12px" color="fg.muted">Add to Slack isn’t set up on this server, so connect your own Slack app — about 3 minutes.</Text></>}
    </Flex>
  } else {
    body = <Flex direction="column" gap="8px">
      <Box><Button onClick={() => p.onOwn(false)}>{k.ownButton}</Button></Box>
      <Text fontSize="12px" color="fg.muted">This computer uses your own Slack app — about 3 minutes.</Text></Flex>
  }
  // A row of the dialog's one Slack panel: the panel draws the frame, a row only its divider.
  return <Box as="section" aria-labelledby={`slack-k-${p.kind}`} p="14px 16px" borderTopWidth={p.divided ? '1px' : '0'} borderColor="border.subtle">
    {head}
    <Flex direction="column" gap="10px" mt="10px" pl="24px">{p.kind === 'computer' && <Note>{OPEN_NOTE}</Note>}{body}</Flex>
  </Box>
}
