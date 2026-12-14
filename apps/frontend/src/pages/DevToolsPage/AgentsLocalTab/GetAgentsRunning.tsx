// Home's readiness strip, shown only while agents here can't run yet: an AI login and, on this
// computer, its CLI and the sandbox.
import { onBox } from '../../../services/agentsLocalService'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Check, Circle, X } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentProvider, AgentScope, AgentsHealth, SandboxStatus } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { fresh, peek } from './agentsCache'
import { providersKey, scopeKey } from './agentScope'
import { useConnectProvider } from '../../../components/ConnectProvider'

const HIDDEN = 'agents.getRunning.hidden'
const hidden = () => { try { return localStorage.getItem(HIDDEN) === '1' } catch { return false } }
const hide = () => { try { localStorage.setItem(HIDDEN, '1') } catch { /* private window */ } }

function Step({ done, title, detail, optional, children }: { done: boolean; title: string; detail: ReactNode; optional?: boolean; children?: ReactNode }) {
  return <Flex align="center" gap="12px" py="10px" borderTopWidth="1px" borderColor="border.subtle">
    <Box color={done ? 'accent.solid' : 'fg.subtle'} flexShrink={0}>{done ? <Check size={16} /> : <Circle size={16} />}</Box>
    <Box flex="1" minW="0">
      <Text fontSize="14px" fontWeight={500}>{title}{optional && <Text as="span" ml="8px" fontSize="11px" fontWeight={600}
        letterSpacing="0.06em" textTransform="uppercase" color="fg.subtle">Optional</Text>}</Text>
      <Box fontSize="12.5px" color="fg.muted">{detail}</Box>
    </Box>
    {children}
  </Flex>
}

/** The provider step's title: the default's login, else how many are connected. */
export const providerTitle = (providers: AgentProvider[], shown: AgentProvider | undefined) =>
  shown ? `AI provider · ${shown.label}` : providers.length ? `${providers.length} AIs connected` : 'Connect an AI provider'

export function GetAgentsRunning({ scope, health }: { scope: AgentScope; health: AgentsHealth | null }) {
  const [open, setOpen] = useState(!hidden())
  const [providers, setProviders] = useState(() => peek<AgentProvider[]>(providersKey(scope)) ?? null)
  const [box, setBox] = useState<SandboxStatus | null>(null)
  const [error, setError] = useState('')
  const loadBox = () => service.sandbox().then(b => { setBox(b); setError('') }).catch(e => setError(extractError(e, 'Could not check the sandbox.')))
  const key = scopeKey(scope)
  const loadProviders = () => fresh(providersKey(scope), () => service.providers(scope))
    .then(setProviders).catch(() => setProviders([]))
  // Connecting here is the one connect list, for the accounts this scope's agents spend.
  const connect = useConnectProvider({
    projectId: 'project_id' in scope ? scope.project_id : null,
    workspaceId: 'workspace_id' in scope ? scope.workspace_id : null,
    onProviders: () => void loadProviders(),
  })
  useEffect(() => {
    void loadProviders()
    void loadBox()
  }, [key])
  useEffect(() => {
    if (!box?.building) return
    const timer = window.setInterval(() => void loadBox(), 4000)
    return () => window.clearInterval(timer)
  }, [box?.building])
  if (!open || !providers || !box || !health) return null
  // The default's login, else the only one: never a vendor by list order (R636).
  const provider = providers.find(p => p.default) ?? (providers.length === 1 ? providers[0] : undefined)
  const engine = provider ? health.harnesses?.[provider.harness] : undefined
  const cloud = onBox()
  const sandboxAnswered = cloud || box.image || box.declined
  const ready = provider ? cloud || !!engine?.installed
    : providers.length > 0 && (cloud || providers.some(p => health.harnesses?.[p.harness]?.installed))
  if (ready && sandboxAnswered) return null
  const act = (fn: () => Promise<SandboxStatus>) => fn().then(setBox).catch(e => setError(extractError(e, 'Could not set up the sandbox.')))
  const size = `About ${box.download_mb} MB to download, ${(box.disk_mb / 1000).toFixed(1)} GB on disk.`
  const runtime = box.runtime === 'podman' ? 'Podman' : 'Docker'
  return <Box as="section" aria-label="Get agents running" px="16px" pt="10px" pb="2px" borderWidth="1px" borderColor="border.default" borderRadius="12px" bg="bg.subtle">
    <Flex align="center" gap="8px" pb="8px">
      <Text flex="1" fontSize="14px" fontWeight={600}>Get agents running</Text>
      <Button size="sm" variant="ghost" aria-label="Hide" onClick={() => { hide(); setOpen(false) }}><X size={14} /></Button>
    </Flex>
    <Step done={ready} title={providerTitle(providers, provider)}
      detail={!providers.length ? 'Any one: an API key or a sign-in, so agents have a model to use.'
        : !provider ? 'Each agent runs on the one you pick for it.'
        : cloud ? `Runs on ${'project_id' in scope ? 'the project’s' : 'its'} worker.` : engine?.installed ? `Runs on the ${provider.harness} CLI.` : engine?.message || `The ${provider.harness} CLI isn’t installed.`}>
      {!providers.length && <Button size="sm" onClick={() => void connect.connectAny()}>Connect an AI provider</Button>}
    </Step>
    {connect.dialog}
    {!cloud && <Step done={sandboxAnswered} optional title={box.declined && !box.image ? 'Sandbox · skipped' : 'Sandbox'}
      detail={<>{box.image ? `Agents run in an isolated ${runtime} container.`
        : box.declined ? 'Agents run on this computer. Set it up here any time.'
          : box.building ? `${box.message || 'Setting it up — a few minutes.'} Agents keep working meanwhile.`
            : <>{box.error ? `Setup didn’t finish: ${box.error} ` : ''}{box.ready || box.runtime ? `Agents run in a ${runtime} container: they work in the project folder and can’t reach the rest of this computer. ${size}` : `${box.message} ${size}`}</>}{error && <Text as="span" color="danger.solid"> {error}</Text>}</>}>
      {!box.image && !box.building && !!box.runtime && <Button size="sm" onClick={() => void act(service.setupSandbox)}>
        {box.error ? 'Try again' : box.ready ? 'Set up' : `Start ${runtime} and set up`}</Button>}
      {!box.image && !box.building && !box.runtime && <Button size="sm" variant="outline" onClick={() => void loadBox()}>Check again</Button>}
      {!sandboxAnswered && !box.building && <Button size="sm" variant="ghost" onClick={() => void act(service.declineSandbox)}>Skip</Button>}
    </Step>}
  </Box>
}
