// Project Settings › AI: the workspace's AI accounts, or keys of this project's own. The
// accounts themselves live in workspace Settings › AI providers. The choice is the project's
// `ai_source`: on the workspace's AI, keys this project still holds are not spent. A local
// project's own key stays on this computer; below the choice, where a run looks for a key.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Flex, Radio, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { extractError } from '../../../utils/apiError'
import AIProviders from '../AIProviders'
import { hasCloudAccount, useCloudAccount } from '../../../auth/useCloudAccount'
import { lookupSteps } from '../../../utils/keyLookup'
import { WorkspaceFallback } from '../../../components/ConnectProvider/WorkspaceFallback'
import { useWorkspaceHolders } from '../../../components/ConnectProvider/holders'
import { useActiveWorkspace } from '../../../hooks/useActiveWorkspaceId'
import { hostWhere } from '../../../hooks/useTeamRows'
import { WORKSPACE_MY_MODEL } from '../navigation'

type Source = 'workspace' | 'own'

function choices(isLocal: boolean, ws: string): { value: Source; label: string; hint: string }[] {
  const team = ws ? `${ws}’s team keys` : 'the team’s keys'
  return [
    { value: 'workspace', label: 'Use workspace AI', hint: isLocal ? `Your keys on this computer first, then ${team}.` : `${team[0].toUpperCase()}${team.slice(1)}.` },
    { value: 'own', label: 'Use different keys for this project', hint: isLocal
      ? 'Stored on this computer only. Only this project uses it. Never sent to the Varic server.'
      : 'Stored on the Varic server. Only this project uses it.' },
  ]
}

export function ProjectAISection({ projectId, isLocal, open }: { projectId: number; isLocal: boolean; open?: string }) {
  const account = useCloudAccount()
  const [projectWs, setProjectWs] = useState('')
  // The team this project's work falls back to: in the app, the signed-in workspace (a local
  // project's own row names the hidden local one); elsewhere, the project's own workspace.
  const ws = hasCloudAccount() ? account?.workspace ?? '' : projectWs
  const [source, setSource] = useState<Source | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()
  const active = useActiveWorkspace()
  const workspace = useWorkspaceHolders(active?.id ?? null, hostWhere() === 'app', active?.name ?? '')

  // Asked for its server (`open=endpoint`: a checklist step, a health chip) while it runs on the
  // workspace's AI: the server it runs on is the workspace's, so that is where it opens.
  useEffect(() => {
    if (open === 'endpoint' && source === 'workspace') navigate(WORKSPACE_MY_MODEL, { replace: true })
  }, [open, source, navigate])

  useEffect(() => {
    let live = true
    devtoolsService.getProject(projectId)
      .then(p => { if (live) { setSource(p.ai_source ?? 'own'); setProjectWs(p.workspace_name ?? '') } })
      .catch(e => { if (live) setError(extractError(e, 'Couldn’t read this project’s AI choice.')) })
    return () => { live = false }
  }, [projectId])

  const choose = (next: Source) => {
    if (next === source || busy) return
    const was = source
    setSource(next)
    setBusy(true)
    setError('')
    devtoolsService.setAISource(projectId, next)
      .then(p => setSource(p.ai_source ?? next))
      .catch(e => { setSource(was); setError(extractError(e, 'That didn’t save. Try again.')) })
      .finally(() => setBusy(false))
  }

  return (
    <Flex direction="column" gap="16px" maxW="1000px">
      <Text fontSize="13.5px" color="fg.muted" maxW="760px">
        This project uses the AI accounts your workspace already has. Use different keys only for a
        client’s account or a separate budget.
      </Text>
      <Box role="radiogroup" aria-label="AI accounts" maxW="760px" borderWidth="1px" borderColor="border.default"
        borderRadius="10px" overflow="hidden" opacity={busy ? 0.7 : 1}>
        {choices(isLocal, ws).map((c, i) => (
          <Flex key={c.value} align="center" gap="12px" px="16px" py="12px" cursor="pointer"
            borderTopWidth={i ? '1px' : 0} borderColor="border.default" onClick={() => choose(c.value)}>
            <Radio name="project-ai" value={c.value} checked={source === c.value}
              onChange={on => { if (on) choose(c.value) }} aria-label={c.label} />
            <Box>
              <Text fontWeight={600} fontSize="14px">{c.label}</Text>
              <Text fontSize="12.5px" color="fg.muted">{c.hint}</Text>
            </Box>
          </Flex>
        ))}
      </Box>
      <WorkspaceFallback isLocal={isLocal} holders={workspace.holders} />
      <Box maxW="760px">
        <Text fontSize="12.5px" color="fg.muted">Where a run looks for a key, first match wins:</Text>
        <Flex as="ol" aria-label="Where a run looks for a key" wrap="wrap" align="center" gap="6px" mt="6px" listStyleType="none" p={0} m={0}>
          {lookupSteps(isLocal, ws).map((step, i) => (
            <Flex as="li" key={step} align="center" gap="6px">
              {i > 0 && <Text as="span" color="fg.muted" aria-hidden="true">→</Text>}
              <Text as="span" fontSize="12.5px" px="8px" py="4px" borderWidth="1px" borderColor="border.default" borderRadius="6px">{step}</Text>
            </Flex>
          ))}
        </Flex>
      </Box>
      {error && <Text role="alert" color="danger.solid" fontSize="13px">{error}</Text>}
      {source === 'own' && <AIProviders projectId={projectId} open={open} />}
    </Flex>
  )
}
