// "Set up your Teams bot": four steps in Azure's and Teams' own words, one open at a time, the
// three values checked while you paste, Save and connect at the foot. A refusal names the field
// to fix; a successful save unlocks step 4, the Teams app download.
import { useState } from 'react'
import { Box, Button, Flex, Link, Text, toaster } from '@varic/ui'
import { ArrowDown, ArrowLeft, Copy, ExternalLink, Users } from '@varic/ui/icons'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { ChatScope } from '../../services/agentsTriggerService'
import type { TeamsConnection, TeamsRefusal } from '../../services/agentsTriggerTypes'
import { extractError } from '../../utils/apiError'
import { TEAMS_DOCS } from '../../utils/docs'
import { Spinner } from '../../pages/DevToolsPage/AgentsLocalTab/threadParts'
import { Alert, KindIcon, LinkButton, Path, UI, copyText, refusalOf } from '../ChatConnect/parts'
import { CheckedField, Step } from '../ChatConnect/Stepper'
import type { StepState } from '../ChatConnect/Stepper'
import { ADMIN_TOAST, AZURE, FOR_LINE, adminSteps, allOk, appIdCheck, errorCopy, saveHint, savedToast, secretCheck, tenantCheck } from './model'
import { downloadTeamsApp } from './useTeams'

export interface TeamsSetupProps {
  scope: ChatScope
  status: TeamsConnection | null
  /** The step to open first: 3 to paste a new secret, 4 to download the app again. */
  start?: 1 | 3 | 4
  onBack: () => void
  onSaved: (s: TeamsConnection) => void
}

const GUID_PH = '00000000-0000-0000-0000-000000000000'

export function TeamsSetup({ scope, status, start = 1, onBack, onSaved }: TeamsSetupProps) {
  const endpoint = status?.endpoint ?? ''
  const [step, setStep] = useState<number>(start)
  const [done, setDone] = useState<number[]>(start > 1 ? [1, 2] : [])
  const [app, setApp] = useState(status?.app_id ?? '')
  const [tenant, setTenant] = useState(status?.tenant_id ?? '')
  const [secret, setSecret] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(start === 4)
  const [refusal, setRefusal] = useState<TeamsRefusal | null>(null)
  const [failed, setFailed] = useState('')

  const next = (n: number) => { setDone(d => d.includes(n) ? d : [...d, n]); setStep(n + 1) }
  const copy = refusal ? errorCopy(refusal) : null
  const save = async () => {
    setSaving(true); setRefusal(null); setFailed('')
    try {
      const s = await service.connectTeams(scope, app.trim(), tenant.trim(), secret.trim())
      onSaved(s); setSaved(true); setDone([1, 2, 3]); setStep(4)
      toaster.create({ description: savedToast(s) })
    } catch (e) {
      const r = refusalOf<TeamsRefusal>(e)
      if (!r) { setFailed(extractError(e, 'Teams didn’t connect. Check the three values and try again.')); return }
      setRefusal(r)
      if (r.code === 'secret') setSecret('')
      if (errorCopy(r).field) setStep(3)
    } finally { setSaving(false) }
  }
  const download = () => downloadTeamsApp(scope).catch(e => toaster.create({ description: extractError(e, 'Couldn’t download the Teams app.') }))
  const copyAdmin = () => void copyText(adminSteps(endpoint), ADMIN_TOAST)
  const field = copy?.field
  const forced = (f: string, value: string) => (field === f && refusal && (f !== 'secret' || !value) ? refusal.detail : '')
  const stateOf = (n: number): StepState => (field && n === 3 ? 'err' : step === n ? 'current' : done.includes(n) ? 'done' : 'future')
  const stepProps = (n: number) => ({ id: 'teams-step', n, state: stateOf(n), open: step === n,
    onToggle: () => setStep(s => s === n ? 0 : n), disabled: saving || (n === 4 && !saved) })
  const hint = saving ? '' : saveHint(app, tenant, secret)
  const clear = (f: string) => { if (field === f) setRefusal(null) }

  return <Flex direction="column" gap="12px">
    <Box><LinkButton onClick={onBack}><ArrowLeft size={14} />Microsoft Teams</LinkButton></Box>
    <Box><Flex align="center" gap="8px"><KindIcon kind="cloud" /><Text as="h3" fontWeight={600} fontSize="15px">Team connection</Text></Flex>
      <Text fontSize="13px" color="fg.muted" mt="2px">{FOR_LINE} · about 5 minutes ·{' '}
        <Link href={TEAMS_DOCS} target="_blank" rel="noreferrer" color="accent.solid">Step-by-step guide</Link></Text></Box>
    <Flex gap="8px" align="flex-start" fontSize="13px" color="fg.muted"><Box mt="2px"><Users size={14} /></Box>
      <Text as="span">You need to be able to create app registrations in Microsoft Entra.{' '}
        <LinkButton onClick={copyAdmin}>Send these steps to your IT admin</LinkButton></Text></Flex>
    {copy && <Alert focus what={copy.what} fix={copy.fix} vendor="Microsoft" said={refusal?.microsoft}>
      {field ? <Button size="sm" variant="outline" onClick={() => setStep(3)}>{field === 'secret' ? 'Paste it again' : 'Check the IDs'}</Button>
        : <Button size="sm" variant="outline" onClick={() => void save()}>Try again</Button>}
    </Alert>}
    {failed && <Alert focus what="Teams didn’t connect." fix={failed} vendor="Microsoft" />}
    <Box as="ol" m="0" p="0">
      <Step {...stepProps(1)} title="Create the bot in Azure" summary="Created">
        <Text fontSize="13px" color="fg.muted">Varic needs a bot registered in your Microsoft tenant. Give Azure this messaging endpoint.</Text>
        <Flex align="center" gap="8px" px="10px" py="6px" borderRadius="6px" bg="bg.subtle" w="fit-content" maxW="100%">
          <Text as="code" fontFamily="mono" fontSize="13px" wordBreak="break-all">{endpoint}</Text>
          <Button size="sm" variant="ghost" aria-label="Copy messaging endpoint" onClick={() => void copyText(endpoint, 'Endpoint copied')}><Copy size={13} />Copy</Button>
        </Flex>
        <Link href={AZURE} target="_blank" rel="noreferrer" fontSize="13px" display="inline-flex" alignItems="center" gap="4px" w="fit-content">
          portal.azure.com<ExternalLink size={12} /></Link>
        <Path items={[<><UI>Create a resource</UI> › search <UI>Azure Bot</UI> › <UI>Create</UI></>,
          <>Bot handle: <Text as="code" fontFamily="mono">varic</Text> · Type of App: <UI>Single Tenant</UI> · <UI>Create new Microsoft App ID</UI></>,
          <><UI>Review + create</UI> › <UI>Create</UI>, then <UI>Go to resource</UI></>,
          <><UI>Configuration</UI> › paste the endpoint into <UI>Messaging endpoint</UI> › <UI>Apply</UI></>]} />
        <Text fontSize="12px" color="fg.muted">Azure asks for a subscription. The free (F0) pricing tier is enough.</Text>
        <Box><Button size="sm" variant="ghost" onClick={() => next(1)}>I’ve created the bot</Button></Box>
      </Step>
      <Step {...stepProps(2)} title="Turn on the Teams channel" summary="On">
        <Path items={[<><UI>Channels</UI> › <UI>Microsoft Teams</UI></>, <>Accept the terms › <UI>Apply</UI></>]} />
        <Box><Button size="sm" variant="ghost" onClick={() => next(2)}>It’s on</Button></Box>
      </Step>
      <Step {...stepProps(3)} title="Paste the bot’s IDs" summary={app ? `App ID ••••${app.trim().slice(-4)}` : ''}>
        <Path items={[<><UI>Configuration</UI> › <UI>Manage Password</UI> opens the app registration</>, <>On <UI>Overview</UI>, copy both IDs</>]} />
        <CheckedField label="App ID" placeholder={GUID_PH} value={app} disabled={saving || saved}
          onChange={v => { setApp(v); clear('app_id') }} check={appIdCheck(app, tenant)} forced={forced('app_id', app)} />
        <CheckedField label="Tenant ID" placeholder={GUID_PH} value={tenant} disabled={saving || saved}
          onChange={v => { setTenant(v); clear('tenant_id') }} check={tenantCheck(tenant, app)} forced={forced('tenant_id', tenant)} />
        <Path items={[<><UI>Certificates & secrets</UI> › <UI>New client secret</UI> › 24 months › <UI>Add</UI></>, <>Copy <UI>Value</UI>. It’s shown only once</>]} />
        <CheckedField secret label="Client secret" placeholder="Value, not Secret ID" value={secret} disabled={saving || saved}
          onChange={v => { setSecret(v); clear('secret') }} check={secretCheck(secret)} forced={forced('secret', secret)} />
      </Step>
      <Step {...stepProps(4)} title="Add Varic to Teams" summary="">
        <Text fontSize="13px" color="fg.muted">Varic built a Teams app for your bot. Upload it to Teams, then add it to a team.</Text>
        <Box><Button size="sm" onClick={() => void download()}><ArrowDown size={13} />Download Teams app</Button></Box>
        <Path items={[<>In Teams: <UI>Apps</UI> › <UI>Manage your apps</UI> › <UI>Upload an app</UI> › <UI>Upload a custom app</UI></>,
          <>Pick <Text as="code" fontFamily="mono">varic-teams.zip</Text> › <UI>Add to a team</UI> › choose a team › <UI>Set up</UI></>]} />
        <Text fontSize="12px" color="fg.muted">Adding Varic to a team lets it read that team’s channels, so it can follow whole threads like in Slack.</Text>
        <Text fontSize="12px" color="fg.muted">If uploads are turned off, send the file to your Teams admin: Teams admin centre › Teams apps › Manage apps › Upload new app.{' '}
          <LinkButton onClick={copyAdmin}>Send these steps to your IT admin</LinkButton></Text>
      </Step>
    </Box>
    <Flex role="status" aria-live="polite" align="center" gap="10px" justify="flex-end" wrap="wrap" pt="6px">
      {saved ? <><Text fontSize="12px" color="success.solid">Saved · Microsoft accepted the bot</Text>
        <Button variant="outline" onClick={onBack}>Done</Button></>
        : <>{hint && <Text fontSize="12px" color="fg.muted">{hint}</Text>}
          <Button variant="ghost" disabled={saving} onClick={onBack}>Cancel</Button>
          <Button disabled={saving || !allOk(app, tenant, secret)} onClick={() => void save()}>
            {saving ? <><Spinner />Checking with Microsoft — up to 30 seconds</> : 'Save and connect'}</Button></>}
    </Flex>
  </Flex>
}
