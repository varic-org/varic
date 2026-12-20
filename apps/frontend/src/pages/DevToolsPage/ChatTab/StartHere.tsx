// The workspace AI Chat's start page: what kind of workspace this is, the one step that makes
// chat answer, then the two that can wait. Nothing offers a connect until the read says it is needed.
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Skeleton, Span, Text } from '@varic/ui'
import { Folder, Users } from '@varic/ui/icons'
import { devtoolsService } from '../../../services'
import { useNudges } from '../../../components/TeamNudge/store'
import { kindHere } from '../../../components/WorkspaceKind'
import { NEW_CLOUD_WORKSPACE_PATH } from '../../../components/WorkspaceSwitcher'
import { useActiveWorkspace } from '../../../hooks/useActiveWorkspaceId'
import { NEW_PROJECT } from '../../../utils/deepLink'
import { workspaceHref } from '../tabs'

const COPY = {
  local: {
    title: 'Connect an AI to start chatting',
    line: <>This is a <Span color="fg.default" fontWeight={600}>local</Span> workspace. It runs on this computer, and you don’t need an account.</>,
    project: 'Pick a folder with your code. You can chat without one.',
  },
  cloud: {
    title: 'Connect an AI for your team',
    line: <>This is a <Span color="fg.default" fontWeight={600}>cloud</Span> workspace. One shared space for your team and its agents.</>,
    project: 'Pick a GitHub repo. You can chat without one.',
  },
}

function Row({ icon, title, line, action, onAction }: {
  icon: ReactNode; title: string; line: string; action: string; onAction: () => void
}) {
  return (
    <Flex align="center" gap="12px" py="12px" borderTop="1px solid" borderColor="border.subtle">
      <Box as="span" display="inline-flex" color="fg.muted" flexShrink={0} aria-hidden="true">{icon}</Box>
      <Box flex="1" minW="0">
        <Text textStyle="bodySmall" fontWeight={600}>{title}</Text>
        <Text textStyle="caption" color="fg.muted">{line}</Text>
      </Box>
      <Button variant="outline" size="sm" flexShrink={0} onClick={onAction}>{action}</Button>
    </Flex>
  )
}

/** `loading`: what is connected is still being read. */
export function StartHere({ loading, onConnect }: { loading: boolean; onConnect: () => void }) {
  const navigate = useNavigate()
  const workspace = useActiveWorkspace()
  const kind = kindHere()
  const { alone } = useNudges()
  const copy = COPY[kind]
  const mayInvite = workspace?.role === 'owner' || workspace?.role === 'admin'
  return (
    <Flex minH="100%" align="center" justify="center" py="24px">
      {loading ? (
        <Box w="100%" maxW="520px" role="status" aria-label="Loading">
          <Skeleton h="26px" w="70%" mb="10px" /><Skeleton h="16px" w="100%" />
        </Box>
      ) : (
        <Box w="100%" maxW="520px">
          <Text as="h1" textStyle="h1">{copy.title}</Text>
          <Text textStyle="body" color="fg.muted" mt="6px">{copy.line}</Text>
          <Button mt="18px" onClick={onConnect}>Connect an AI provider</Button>
          <Text textStyle="caption" color="fg.muted" mt="8px" mb="22px">
            {kind === 'local' ? 'Use an API key, or the Claude or ChatGPT plan you already pay for.'
              : `One API key. Everyone in ${workspace?.name || 'the workspace'} uses it.`}
          </Text>
          <Row icon={<Folder size={16} />} title="Add a project" line={copy.project} action="Add a project"
            onAction={() => navigate(workspaceHref('projects'), { state: NEW_PROJECT })} />
          {kind === 'local' && alone && (
            <Row icon={<Users size={16} />} title="Bring your team" line="One shared space for your team and its agents."
              action="Bring my team" onAction={() => navigate(NEW_CLOUD_WORKSPACE_PATH)} />
          )}
          {kind === 'cloud' && mayInvite && (
            <Row icon={<Users size={16} />} title="Invite your team" line="They join with their email." action="Invite"
              onAction={() => navigate(workspaceHref('team', 'teams'))} />
          )}
        </Box>
      )}
    </Flex>
  )
}

/** Under "Ask anything", once an AI is connected: what answers, and the way to a project. */
export function ReadyLine() {
  const navigate = useNavigate()
  const [count, setCount] = useState<number | null>(null)
  useEffect(() => {
    let live = true
    devtoolsService.listProjects().then(p => { if (live) setCount(p.length) }).catch(() => {})
    return () => { live = false }
  }, [])
  return (
    <>
      Answered from what you connect and the files you upload.
      {count !== null && <>{' '}
        <Button variant="link" fontSize="inherit" h="auto" minH="0" p="0" verticalAlign="baseline" textDecoration="underline"
          onClick={() => navigate(workspaceHref('projects'), count ? undefined : { state: NEW_PROJECT })}>
          {count ? 'Open a project' : 'Add a project'}
        </Button> to ask about your code.
      </>}
    </>
  )
}
