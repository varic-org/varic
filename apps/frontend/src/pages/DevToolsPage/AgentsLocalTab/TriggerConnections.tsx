import { onBox } from '../../../services/agentsLocalService'
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Grid, Input, Link, Text } from '@varic/ui'
import { Check, CircleAlert, Copy, ExternalLink, Lock, Plus, RefreshCw, Shield } from '@varic/ui/icons'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import type { SlackScope } from '../../../services/agentsTriggerService'
import type { AgentTrigger, SlackConnection } from '../../../services/agentsTriggerTypes'
import { useNavigate } from 'react-router-dom'
import { extractError } from '../../../utils/apiError'
import { slackError, triggerLabel } from './triggerPresentation'
import { Spinner } from './threadParts'

const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const
const CARD = { borderWidth: '1px', borderColor: 'border.default', borderRadius: '14px', bg: 'bg.canvas', overflow: 'hidden' } as const
const SCOPES = [['app_mentions:read', 'See when someone writes @varic'], ['channels:history', 'Read the thread so the agent has context'],
  ['chat:write', 'Reply in the thread when the run finishes']]

function Logo({ letter }: { letter: string }) {
  return <Flex align="center" justify="center" w="36px" h="36px" flexShrink={0} borderRadius="9px" bg="bg.hover" borderWidth="1px" borderColor="border.default" fontWeight={700}>{letter}</Flex>
}
function Step({ n, done, current, title, children }: { n: number; done?: boolean; current?: boolean; title: string; children: ReactNode }) {
  return <Grid templateColumns="28px minmax(0, 1fr)" gap="14px" px="18px" py="14px" borderTopWidth="1px" borderColor="border.default" bg={current ? 'bg.subtle' : undefined}>
    <Flex align="center" justify="center" w="26px" h="26px" borderRadius="full" fontSize="12.5px" fontWeight={700} borderWidth={done ? 0 : '1.5px'}
      borderColor={current ? 'accent.solid' : 'border.default'} bg={done ? 'accent.solid' : current ? 'accent.subtle' : undefined}
      color={done ? 'accent.fg' : current ? 'accent.solid' : 'fg.muted'}>{done ? <Check size={14} /> : n}</Flex>
    <Flex direction="column" gap="6px" minW="0"><Text fontWeight={600} fontSize="14.5px">{title}</Text>{children}</Flex>
  </Grid>
}
function Token({ label, value, onChange, prefix, hint }: { label: string; value: string; onChange: (v: string) => void; prefix: string; hint: string }) {
  const wrong = value && !value.trim().startsWith(prefix)
  return <Flex direction="column" gap="5px" flex="1" minW="220px">
    <Text fontSize="12.5px" fontWeight={600}>{label}</Text>
    <Input type="password" autoComplete="off" fontFamily="mono" fontSize="13px" placeholder={`${prefix}…`} value={value} aria-invalid={!!wrong}
      borderColor={wrong ? 'danger.solid' : undefined} onChange={e => onChange(e.target.value)} />
    <Text fontSize="12px" color={wrong ? 'danger.solid' : 'fg.muted'}>
      {wrong ? (value.startsWith('xoxp-') ? 'This is a user token (xoxp-). Use the bot token.' : `It should start with ${prefix}`)
        : value ? <Flex as="span" align="center" gap="4px" color="accent.solid"><Check size={12} />Looks right</Flex> : hint}</Text>
  </Flex>
}

export function TriggerConnections({ scope }: { scope: SlackScope }) {
  const [connection, setConnection] = useState<SlackConnection | null>(null)
  const [triggers, setTriggers] = useState<AgentTrigger[]>([])
  const [bot, setBot] = useState('')
  const [app, setApp] = useState('')
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const [notice, setNotice] = useState('')
  const [replace, setReplace] = useState(false)
  const navigate = useNavigate()
  const cloud = onBox()
  const where = 'project_id' in scope ? 'project' : 'workspace'
  const load = useCallback(async () => {
    try { const [c, ts] = await Promise.all([service.slack(scope), service.list()]); setConnection(c); setTriggers(ts); setLoadError('') }
    catch (e) { setLoadError(extractError(e, 'Could not check Slack.')) }
  }, [scope])
  useEffect(() => { void load(); const timer = window.setInterval(() => void load(), 5000); return () => window.clearInterval(timer) }, [load])
  const copyManifest = async () => {
    try { await navigator.clipboard.writeText(JSON.stringify(await service.manifest(), null, 2)); setCopied(true) }
    catch (e) { setError(extractError(e, 'Could not copy the manifest.')) }
  }
  const save = async (disconnect = false) => {
    setBusy(true); setError('')
    try {
      setConnection(await service.connectSlack(scope, disconnect ? '' : bot.trim(), disconnect ? '' : app.trim()))
      setBot(''); setApp(''); setReplace(false)
      setNotice(disconnect ? 'Tokens removed. Slack disconnects shortly.' : 'Tokens saved. Connecting can take up to 30 seconds.')
      await load()
    } catch (e) { setError(extractError(e, 'Could not connect Slack.')) }
    finally { setBusy(false) }
  }
  const slack = triggers.filter(t => t.kind !== 'schedule')
  const kind = connection?.error ? (/scope|permission/i.test(connection.error) ? 'scope' : /socket|disconnect|closed|ENOTFOUND|network|timeout/i.test(connection.error) ? 'socket' : 'token') : ''
  const connected = !!connection?.connected && !connection.error
  const tokensOk = bot.trim().startsWith('xoxb-') && app.trim().startsWith('xapp-')
  const manifestButtons = <Flex gap="8px" align="center" wrap="wrap">
    <Button size="sm" variant="outline" onClick={() => void copyManifest()}><Copy size={13} />{kind === 'scope' ? 'Copy updated manifest' : 'Copy manifest'}</Button>
    <Link href="https://api.slack.com/apps" target="_blank" rel="noreferrer" fontSize="13px" fontWeight={600} display="inline-flex" alignItems="center" gap="4px">
      Open Slack app settings<ExternalLink size={12} /></Link>
    {copied && <Flex align="center" gap="4px" fontSize="12.5px" color="accent.solid"><Check size={12} />Copied</Flex>}
  </Flex>
  const tokens = <Flex gap="12px" wrap="wrap">
    <Token label="Bot token" prefix="xoxb-" value={bot} onChange={setBot} hint="OAuth & Permissions → Bot User OAuth Token" />
    <Token label="App-level token" prefix="xapp-" value={app} onChange={setApp} hint="Basic Information → App-Level Tokens → Generate, with connections:write" />
  </Flex>
  const saveButton = <Button disabled={busy || !tokensOk} onClick={() => void save()}>{busy ? 'Connecting…' : 'Save and connect'}</Button>

  return <Flex direction="column" gap="16px" px="32px" py="20px">
    <Box><Text as="h1" fontSize="24px" fontWeight={600} letterSpacing="-0.01em">Connections</Text>
      <Text fontSize="13.5px" color="fg.muted">Let people start agents from the chat apps they already use. {cloud ? `This ${where} uses varic’s Slack app.` : 'Tokens stay on this computer.'}</Text></Box>
    <Flex gap="20px" align="flex-start" wrap="wrap">
      <Box {...CARD} flex="1" minW="420px" maxW="940px">
        <Flex align="center" gap="14px" px="18px" py="14px">
          <Logo letter="S" />
          <Box flex="1" minW="0"><Text fontSize="16px" fontWeight={600}>Slack{connected && connection?.team ? ` · ${connection.team}` : ''}</Text>
            <Text fontSize="13px" color="fg.muted">{connection?.shared_from ? `Shared from ${connection.shared_from}: one Slack app serves every project in this workspace` : cloud ? `varic’s Slack app, connected for this ${where} in Integrations` : connected ? `Socket Mode · your own app${connection?.bot_user ? ` “${connection.bot_user}”` : ''}` : 'Uses your own Slack app over Socket Mode — no public URL needed.'}</Text></Box>
          {connected ? <Flex align="center" gap="6px" h="24px" px="9px" borderRadius="full" fontSize="12.5px" fontWeight={600} bg="accent.subtle" color="accent.solid" borderWidth="1px" borderColor="accent.solid/30">
            <Box w="8px" h="8px" borderRadius="full" bg="accent.solid" />{connection?.socket === 'connected' ? 'Connected' : 'Reconnecting'}</Flex>
            : connection?.socket === 'disconnected' ? <Flex align="center" gap="6px" fontSize="12.5px" fontWeight={600} color="info.solid"><Spinner />Reconnecting</Flex>
              : <Flex align="center" gap="6px" fontSize="12.5px" fontWeight={600} color="fg.muted"><Box w="8px" h="8px" borderRadius="full" borderWidth="1.5px" borderColor="fg.subtle" />Not connected</Flex>}
        </Flex>

        {kind && <Flex gap="14px" px="18px" py="14px" borderTopWidth="1px" borderColor="border.default" bg={kind === 'socket' ? 'info.subtle' : 'danger.subtle'} role="alert">
          <Flex align="center" justify="center" w="28px" h="28px" flexShrink={0} borderRadius="7px" bg="bg.canvas" color={kind === 'socket' ? 'info.solid' : 'danger.solid'}>
            {kind === 'token' ? <Lock size={14} /> : kind === 'scope' ? <Shield size={14} /> : <CircleAlert size={14} />}</Flex>
          <Flex direction="column" gap="10px" flex="1" minW="0">
            <Box><Text fontWeight={600}>{kind === 'token' ? 'That bot token didn’t work' : kind === 'scope' ? 'Connected, but the app is missing permissions' : 'Lost the connection to Slack'}</Text>
              <Text fontSize="13px" color="fg.muted">{slackError(connection!.error)}</Text></Box>
            {kind === 'scope' && <Box>{SCOPES.map(([scope, why]) => <Grid key={scope} templateColumns="180px 1fr" py="6px" borderTopWidth="1px" borderColor="border.default" fontSize="13px">
              <Text fontFamily="mono">{scope}</Text><Text color="fg.muted">{why}</Text></Grid>)}</Box>}
            <Box as="pre" m="0" p="9px 12px" bg="bg.hover" borderRadius="8px" fontFamily="mono" fontSize="12.5px" whiteSpace="pre-wrap">{connection!.error}</Box>
            {kind === 'token' && <>{tokens}<Box>{saveButton}</Box></>}
            {kind === 'scope' && <Flex justify="space-between" wrap="wrap" gap="8px">{manifestButtons}<Button size="sm" variant="ghost" onClick={() => void load()}>I’ve reinstalled — check again</Button></Flex>}
            {kind === 'socket' && <Box><Button size="sm" variant="outline" onClick={() => void load()}><RefreshCw size={13} />Reconnect now</Button></Box>}
          </Flex>
        </Flex>}

        {connected && <>
          <Grid templateColumns="repeat(3, 1fr)" borderTopWidth="1px" borderColor="border.default">
            {[['Bot', <Text key="b" fontFamily="mono">@{connection?.bot_user || 'varic'}</Text>], ['Channels', connection?.channels.length ?? 0],
              ['Used by', `${slack.length} trigger${slack.length === 1 ? '' : 's'}`]].map(([k, v], i) =>
              <Box key={String(k)} px="18px" py="12px" borderLeftWidth={i ? '1px' : 0} borderColor="border.default">
                <Text fontSize="12.5px" color="fg.muted">{k}</Text><Box fontSize="14.5px" fontWeight={600}>{v}</Box></Box>)}
          </Grid>
          <Flex align="center" px="18px" pt="14px" pb="6px" borderTopWidth="1px" borderColor="border.default">
            <Text {...LABEL} flex="1">Channels @varic is in · {connection?.channels.length}</Text>
            <Button size="sm" variant="ghost" onClick={() => void load()}><RefreshCw size={13} />Refresh</Button>
          </Flex>
          {connection?.channels.map(c => { const used = slack.filter(t => t.config.channel_id === c.id)
            return <Flex key={c.id} align="center" gap="12px" px="18px" py="10px" borderTopWidth="1px" borderColor="border.default" fontSize="13.5px">
              <Text fontFamily="mono" flex="1">#{c.name}</Text>
              <Text color="fg.muted">{used.length ? used.map(t => `${triggerLabel(t).split(' in ')[0]} → ${t.agent_name}`).join(' · ') : 'Not used yet'}</Text>
            </Flex> })}
          <Flex align="center" gap="8px" px="18px" py="10px" borderTopWidth="1px" borderColor="border.default" bg="bg.subtle" fontSize="13px" color="fg.muted">
            <Plus size={13} />{cloud ? <>To add a channel, invite @varic to it, then name it in a trigger or in Allowed channels on the Slack connection in Integrations.</>
              : <>To add a channel, type <Text as="span" fontFamily="mono">/invite @varic</Text> in it, then press Refresh.</>}</Flex>
          {replace && <Flex direction="column" gap="12px" px="18px" py="14px" borderTopWidth="1px" borderColor="border.default">{tokens}<Box>{saveButton}</Box></Flex>}
          {!cloud && <Flex gap="8px" px="18px" py="12px" borderTopWidth="1px" borderColor="border.default" align="center">
            <Button size="sm" variant="outline" onClick={() => setReplace(v => !v)}>Replace tokens</Button>
            <Button size="sm" variant="outline" onClick={() => void copyManifest()}><Copy size={13} />{copied ? 'Copied' : 'Copy manifest'}</Button>
            {!connection?.shared_from && <Button size="sm" variant="ghost" ml="auto" color="danger.solid" disabled={busy} onClick={() => void save(true)}>Disconnect</Button>}
          </Flex>}
        </>}

        {!connected && cloud && <Flex direction="column" gap="10px" px="18px" py="14px" borderTopWidth="1px" borderColor="border.default">
          <Text fontSize="13px" color="fg.muted">Slack for this {where} goes through varic’s Slack app. Connect it in Integrations; mentions in a channel a trigger names then go to that agent, and its answer comes back in the thread.</Text>
          <Box><Button size="sm" onClick={() => navigate('/devtools?tab=integrations')}>Open Integrations</Button></Box>
        </Flex>}

        {!connected && !cloud && kind !== 'token' && <>
          <Step n={1} done={copied} title="Create a Slack app from our manifest">
            <Text fontSize="13px" color="fg.muted">In Slack’s app settings choose Create New App → From a manifest, pick your workspace, and paste this. It turns on Socket Mode and adds the scopes varic needs.</Text>
            {manifestButtons}
          </Step>
          <Step n={2} done={copied && tokensOk} title="Install it to your workspace">
            <Text fontSize="13px" color="fg.muted">On the app’s page, open Install App and choose Install to Workspace. A workspace admin may need to approve it.</Text>
          </Step>
          <Step n={3} current={copied && !tokensOk} done={tokensOk} title="Paste the two tokens">{tokens}</Step>
          <Step n={4} current={tokensOk} title="Save and connect">
            <Flex align="center" gap="12px"><Text flex="1" fontSize="13px" color="fg.muted">varic checks both tokens, then opens the connection.</Text>{saveButton}</Flex>
          </Step>
        </>}
      </Box>
      <Flex {...CARD} bg="bg.subtle" direction="column" gap="10px" p="16px" w="280px">
        <Flex align="center" gap="12px"><Logo letter="T" /><Text fontSize="16px" fontWeight={600} flex="1">Microsoft Teams</Text>
          <Text {...LABEL} px="8px" lineHeight="20px" borderRadius="full" bg="bg.hover" color="fg.muted">Coming soon</Text></Flex>
        <Text fontSize="13px" color="fg.muted">Mentions, message matches and the @varic router, the same as Slack.</Text>
      </Flex>
    </Flex>
    {notice && <Text role="status" fontSize="13px" color="fg.muted">{notice}</Text>}
    {(error || loadError) && <Text role="alert" color="danger.solid">{error || loadError}</Text>}
  </Flex>
}
