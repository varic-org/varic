// "Use your own Slack app": four steps in Slack's own words, one open at a time, the two token
// fields checked while you paste, and Save and connect at the foot. A refusal names the step to
// go back to; the four errors are `model.errorCopy`'s.
import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Field, Flex, Link, PasswordInput, Text } from '@varic/ui'
import { ArrowLeft, Check, Copy, ExternalLink, Users } from '@varic/ui/icons'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { SlackScope } from '../../services/agentsTriggerService'
import type { SlackConnection, SlackKind, SlackRefusal } from '../../services/agentsTriggerTypes'
import { extractError } from '../../utils/apiError'
import { Spinner } from '../../pages/DevToolsPage/AgentsLocalTab/threadParts'
import { KINDS, OPEN_NOTE, SLACK_APPS, adminSteps, appCheck, botCheck, errorCase, errorCopy, forcedHelp, saveHint } from './model'
import type { Check as TokenCheck, ErrorCase } from './model'
import { Alert, KindIcon, LinkButton, Note, Path, UI, copyText, manifestText, refusalOf } from './parts'

export interface OwnAppProps {
  kind: SlackKind
  scope: SlackScope
  /** Opened from Reconnect: the app exists and is installed, so the tokens are what is asked. */
  reconnect?: boolean
  onBack: () => void
  onConnected: (s: SlackConnection) => void
  /** This computer: the cloud connection's Slack app, which this one must not be. */
  cloudAppId?: string
}

function Step({ n, title, summary, state, open, onToggle, disabled, children }: {
  n: number; title: string; summary: string; state: 'done' | 'current' | 'err' | 'future'; open: boolean
  onToggle: () => void; disabled: boolean; children: ReactNode
}) {
  const id = `slack-step-${n}`
  return <Box as="li" listStyleType="none" borderTopWidth="1px" borderColor="border.subtle" py="10px">
    <Flex align="center" gap="10px">
      <Flex aria-hidden="true" align="center" justify="center" w="24px" h="24px" borderRadius="full" fontSize="12px" fontWeight={700} flexShrink={0}
        bg={state === 'err' ? 'danger.solid' : state === 'done' ? 'accent.solid' : state === 'current' ? 'accent.subtle' : 'bg.hover'}
        color={state === 'err' || state === 'done' ? 'accent.fg' : state === 'current' ? 'accent.solid' : 'fg.muted'}>
        {state === 'err' ? '!' : state === 'done' && !open ? <Check size={12} /> : n}</Flex>
      <Button variant="ghost" size="sm" flex="1" justifyContent="flex-start" aria-expanded={open} aria-controls={id} disabled={disabled} onClick={onToggle}>
        <Text as="span" fontWeight={600}>{title}</Text>
        {state === 'done' && !open && summary && <Text as="span" ml="8px" fontSize="12px" color="fg.muted">{summary}</Text>}
        <Text as="span" srOnly>{state === 'err' ? ', needs attention' : state === 'done' ? ', done' : open ? ', current step' : ''}</Text>
      </Button>
    </Flex>
    {open && <Flex id={id} direction="column" gap="10px" pl="34px" pt="8px">{children}</Flex>}
  </Box>
}

function Token({ label, value, onChange, check, forced, disabled }: {
  label: string; value: string; onChange: (v: string) => void; check: TokenCheck; forced: string; disabled: boolean
}) {
  const tone = forced ? 'bad' : check.tone
  return <Field label={label} invalid={tone === 'bad'}
    helperText={<Text as="span" aria-live="polite" color={tone === 'ok' ? 'success.solid' : tone === 'bad' ? 'danger.solid' : 'fg.muted'}>{forced || check.text}</Text>}>
    <PasswordInput toggleLabel={label.toLowerCase()} value={value} disabled={disabled} placeholder={label === 'Bot token' ? 'xoxb-…' : 'xapp-…'}
      onChange={e => onChange(e.target.value)} />
  </Field>
}

export function OwnApp({ kind, scope, reconnect, onBack, onConnected, cloudAppId = '' }: OwnAppProps) {
  const k = KINDS[kind]
  const [step, setStep] = useState(reconnect ? 3 : 1)
  const [done, setDone] = useState<number[]>(reconnect ? [1, 2] : [])
  const [copied, setCopied] = useState(false)
  const [bot, setBot] = useState('')
  const [app, setApp] = useState('')
  const [connecting, setConnecting] = useState(false)
  const [err, setErr] = useState<ErrorCase | null>(null)
  const [refusal, setRefusal] = useState<SlackRefusal | null>(null)
  const [failed, setFailed] = useState('')

  const mark = (n: number, on: boolean) => setDone(d => on ? (d.includes(n) ? d : [...d, n]) : d.filter(x => x !== n))
  const next = (n: number) => { mark(n, true); setStep(n + 1) }
  const copyManifest = async () => {
    await copyText(await manifestText(), err === 'scopes' ? 'Updated manifest copied' : 'Manifest copied')
    setCopied(true)
  }
  const copyAdmin = async () => copyText(adminSteps(kind, await manifestText()), 'Steps copied — paste them to your Slack admin')
  const botOk = botCheck(bot).tone === 'ok', appOk = appCheck(app).tone === 'ok'
  const save = async () => {
    setConnecting(true); setErr(null); setRefusal(null); setFailed('')
    try {
      onConnected(await service.connectSlack(scope, bot.trim(), app.trim(), undefined, cloudAppId))
    } catch (e) {
      const r = refusalOf(e)
      if (!r) { setFailed(extractError(e, 'Slack didn’t connect. Check both tokens and try again.')); return }
      const c = errorCase(r.code)
      setRefusal(r); setErr(c)
      if (c === 'rejected') { setBot(''); mark(3, false); setStep(3) }
      else if (c === 'appscope') { setApp(''); mark(4, false); setStep(4) }
      else setStep(0)
    } finally { setConnecting(false) }
  }
  const onBot = (v: string) => { setBot(v); mark(3, botCheck(v).tone === 'ok'); if (err === 'rejected') setErr(null) }
  const onApp = (v: string) => { setApp(v); mark(4, appCheck(v).tone === 'ok'); if (err === 'appscope') setErr(null) }
  const stateOf = (n: number) => (err === 'rejected' && n === 3) || (err === 'appscope' && n === 4) ? 'err'
    : step === n ? 'current' : done.includes(n) ? 'done' : 'future'
  const stepProps = (n: number) => ({ n, state: stateOf(n) as 'done' | 'current' | 'err' | 'future', open: step === n,
    onToggle: () => setStep(s => s === n ? 0 : n), disabled: connecting })
  const copy = err ? { ...errorCopy(err), ...(err === 'apptaken' && refusal ? { what: refusal.detail } : {}) } : null
  const hint = connecting ? '' : saveHint(bot, app)
  const slackOpen = <Link href={SLACK_APPS} target="_blank" rel="noreferrer" fontSize="13px" display="inline-flex" alignItems="center" gap="4px">
    api.slack.com/apps<ExternalLink size={12} /></Link>

  return <Flex direction="column" gap="12px">
    <Box><LinkButton onClick={onBack}><ArrowLeft size={14} />Slack</LinkButton></Box>
    <Flex align="center" gap="8px"><KindIcon kind={kind} /><Text as="h3" fontWeight={600} fontSize="15px">{k.name} connection</Text>
      {connecting && <Flex align="center" gap="6px" fontSize="12px" color="fg.muted"><Spinner />Connecting</Flex>}</Flex>
    <Text fontSize="13px" color="fg.muted">{k.forLine} · about 3 minutes</Text>
    {kind === 'computer' && <Note>{OPEN_NOTE}</Note>}
    <Flex gap="8px" align="flex-start" fontSize="13px" color="fg.muted"><Box mt="2px"><Users size={14} /></Box>
      <Text as="span">You need to be able to create apps in your Slack workspace.{' '}
        <LinkButton onClick={() => void copyAdmin()}>Send these steps to your Slack admin</LinkButton></Text></Flex>
    {copy && <Alert what={copy.what} fix={copy.fix} slack={refusal?.slack || refusal?.missing.join(', ')}>
      {err === 'rejected' && <Button size="sm" variant="outline" onClick={() => { setErr(null); setStep(3) }}>Paste it again</Button>}
      {err === 'appscope' && <Button size="sm" variant="outline" onClick={() => { setErr(null); setStep(4) }}>Paste a new one</Button>}
      {err === 'scopes' && <><Button size="sm" variant="outline" onClick={() => void copyManifest()}><Copy size={13} />Copy updated manifest</Button>
        {slackOpen}<Button size="sm" variant="ghost" onClick={() => void save()}>Check again</Button></>}
      {(err === 'taken' || err === 'apptaken' || err === 'other') && <Button size="sm" variant="outline" onClick={() => void save()}>Try again</Button>}
    </Alert>}
    {failed && <Alert what="Slack didn’t connect." fix={failed} />}
    <Box as="ol" m="0" p="0">
      <Step {...stepProps(1)} title="Create the app from Varic’s manifest" summary="Created">
        <Text fontSize="13px" color="fg.muted">The manifest sets up the @{k.handle} bot, its permissions and Socket Mode — nothing to pick by hand.</Text>
        <Flex gap="8px" align="center" wrap="wrap">
          <Button size="sm" variant="outline" onClick={() => void copyManifest()}>{copied ? <Check size={13} /> : <Copy size={13} />}{copied ? 'Manifest copied' : 'Copy manifest'}</Button>
          {slackOpen}</Flex>
        <Path items={[<><UI>Create New App</UI> › <UI>Paste a manifest</UI></>, 'Pick your Slack workspace', <>Paste the manifest, then <UI>Next</UI> › <UI>Create</UI></>]} />
        <Box><Button size="sm" variant="ghost" onClick={() => next(1)}>I’ve created the app</Button></Box>
      </Step>
      <Step {...stepProps(2)} title="Install it to your workspace" summary="Installed">
        <Path items={[<>On your app’s page: <UI>Install App</UI> › <UI>Install to Workspace</UI></>, <>Review, then <UI>Allow</UI></>]} />
        <Text fontSize="12px" color="fg.muted">A Slack admin may need to approve the app. Slack sends them the request; carry on once it’s approved.</Text>
        <Box><Button size="sm" variant="ghost" onClick={() => next(2)}>It’s installed</Button></Box>
      </Step>
      <Step {...stepProps(3)} title="Paste the bot token" summary={bot ? `xoxb-•••${bot.slice(-4)}` : ''}>
        <Path items={[<>Still on <UI>Install App</UI>, find <UI>Bot User OAuth Token</UI></>, <><UI>Copy</UI>, then paste it here</>]} />
        <Token label="Bot token" value={bot} onChange={onBot} check={botCheck(bot)} forced={bot ? '' : forcedHelp(err, 'bot')} disabled={connecting} />
      </Step>
      <Step {...stepProps(4)} title="Paste the app-level token" summary={app ? `xapp-•••${app.slice(-4)}` : ''}>
        <Text fontSize="13px" color="fg.muted">Lets Varic hear mentions without a public web address.</Text>
        <Path items={[<><UI>Basic Information</UI> › <UI>App-Level Tokens</UI> › <UI>Generate Token and Scopes</UI></>,
          <>Name it “varic”, <UI>Add Scope</UI> › <Text as="code" fontFamily="mono">connections:write</Text></>, <><UI>Generate</UI>, copy, paste it here</>]} />
        <Token label="App-level token" value={app} onChange={onApp} check={appCheck(app)} forced={app ? '' : forcedHelp(err, 'app')} disabled={connecting} />
      </Step>
    </Box>
    <Flex role="status" aria-live="polite" align="center" gap="10px" justify="flex-end" wrap="wrap" pt="6px">
      {hint && <Text fontSize="12px" color="fg.muted">{hint}</Text>}
      <Button variant="ghost" disabled={connecting} onClick={onBack}>Cancel</Button>
      <Button disabled={connecting || !botOk || !appOk} onClick={() => void save()}>
        {connecting ? <><Spinner />Connecting — up to 30 seconds</> : 'Save and connect'}</Button>
    </Flex>
  </Flex>
}
