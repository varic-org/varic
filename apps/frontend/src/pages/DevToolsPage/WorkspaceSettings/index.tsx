// Workspace Settings. AI providers first: one card per provider, each saying who holds it — the
// team and, on the desktop app's own page, just me. Then the harness (the team's and, in the app,
// mine), This computer, Naming (how every project's branches and pull requests are named), and
// About (this app, its server, the servers used here). On the web, About is for workspace
// admins: this server, its public IPs and private network allowlist.
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Flex, Heading, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { useActiveWorkspace } from '../../../hooks/useActiveWorkspaceId'
import { groupsFor, MINE_PATH } from '../../../utils/teamRows'
import { hostWhere } from '../../../hooks/useTeamRows'
import { MineLink } from '../../../components/TeamGroups'
import HarnessSection from '../Harness/HarnessSection'
import { SectionNav } from '../SettingsTab/SectionNav'
import { ThisComputerStatus } from '../WorkspaceBoxes'
import { MyGitHub } from './MyGitHub'
import { HarnessHolders } from './HarnessHolders'
import { useTeamName } from '../../../components/ConnectProvider/holders'
import { WorkspaceProviders } from './WorkspaceProviders'
import { AboutApp } from './AboutApp'
import { useAppVersion } from '../../../hooks/useAppVersion'
import type { NamingTemplates } from '../../../services/devtoolsService'
import { NamingSection } from './NamingSection'
import { namingCaption } from '../SettingsTab/namingState'

type Section = 'providers' | 'intelligence' | 'computer' | 'naming' | 'about'
const TITLES: Record<Section, string> = {
  providers: 'AI providers', intelligence: 'Harness', computer: 'This computer', naming: 'Branches & PRs', about: 'About',
}

function namingNavCaption(n: NamingTemplates | null) {
  const c = namingCaption(n)
  if (!c) return undefined
  return c.warn ? <Text as="span" color="warning.solid">{c.text}</Text> : c.text
}

export default function WorkspaceSettings({ initialSection }: { initialSection?: string }) {
  const where = useMemo(hostWhere, [])
  const groups = groupsFor(where)
  const [search] = useSearchParams()
  const workspace = useActiveWorkspace() ?? null
  const admin = workspace?.status === 'active' && (workspace.role === 'owner' || workspace.role === 'admin')
  const sections: Section[] = groups.mine
    ? ['providers', 'intelligence', 'computer', 'naming', 'about'] : ['providers', 'intelligence', 'naming', ...(admin ? ['about' as const] : [])]
  const [section, setSection] = useState<Section>(sections.find(s => s === initialSection) ?? 'providers')
  // On the web, About appears once the workspace says this person is an admin.
  useEffect(() => { if (admin && initialSection === 'about') setSection('about') }, [admin, initialSection])
  const teamName = useTeamName(workspace?.id ?? null, groups.mine, workspace?.name ?? '')
  // Where Only-me things live is said on the plain web alone: the desktop's cloud window is the app.
  const mineElsewhere = !groups.mine && !groups.mineLink
  const [harnessName, setHarnessName] = useState<string | null>(null)
  // Harness sent here to connect a provider for everyone: the cards show the team's lines alone.
  const [teamOnly, setTeamOnly] = useState(false)
  const appVersion = useAppVersion()
  // Naming's saved values and in-progress edits live here: the nav unmounts the pane on a
  // section change, and a half-written template must survive it.
  const [naming, setNaming] = useState<NamingTemplates | null>(null)
  const [namingDraft, setNamingDraft] = useState<NamingTemplates | null>(null)
  const [namingError, setNamingError] = useState(false)
  const workspaceId = workspace?.id ?? null
  useEffect(() => {
    if (workspaceId === null) return
    let active = true
    setNaming(null)
    setNamingDraft(null)
    setNamingError(false)
    devtoolsService.getNaming(workspaceId)
      .then(n => { if (active) setNaming(n) })
      .catch(() => { if (active) setNamingError(true) })
    return () => { active = false }
  }, [workspaceId])
  const items = sections.map(id => ({
    id, label: TITLES[id],
    caption: id === 'intelligence' && !groups.mine ? harnessName ?? workspace?.harness_name ?? undefined
      : id === 'naming' ? namingNavCaption(naming)
      : id === 'about' && groups.mine && appVersion ? `v${appVersion}` : undefined,
  }))
  const assign = (harnessId: string) => devtoolsService.setDefaultHarness(workspace!.id, harnessId)
  const loading = <Text color="fg.muted">Loading…</Text>

  return (
    <Flex h="100%" overflow="hidden">
      <SectionNav title="Workspace settings" items={items} active={section} onSelect={s => { setTeamOnly(false); setSection(s) }} />
      <Box flex="1" overflowY="auto" px="28px" py="20px">
        <Heading level={2} mb="20px">{TITLES[section]}</Heading>
        {section === 'about' && sections.includes('about') && <AboutApp app={groups.mine} workspaceId={workspace?.id ?? null} />}
        {section === 'naming' && (!workspace ? loading : namingError
          ? <Text textStyle="bodySmall" color="danger.solid">Couldn’t load this workspace’s naming. Refresh to try again.</Text>
          : <NamingSection workspaceId={workspace.id} workspaceName={workspace.name} saved={naming}
              draft={namingDraft} setDraft={setNamingDraft}
              onSaved={n => { setNaming(n); setNamingDraft(n) }} />)}
        {section === 'computer' && <Flex direction="column" gap="16px" maxW="1000px">
          <ThisComputerStatus />
          {workspace && <MyGitHub workspaceId={workspace.id} />}
        </Flex>}
        {section === 'providers' && (!workspace ? loading : <Flex direction="column" gap="16px">
          <WorkspaceProviders key={workspace.id} workspaceId={workspace.id} workspaceName={workspace.name} app={groups.mine}
            open={search.get('open') ?? undefined} teamOnly={teamOnly} onShowAll={() => setTeamOnly(false)} mineElsewhere={mineElsewhere} />
          {groups.mineLink && <MineLink path={MINE_PATH.keys} />}
        </Flex>)}
        {section === 'intelligence' && (!workspace ? loading : groups.mine
          ? <HarnessHolders key={workspace.id} workspaceId={workspace.id} workspace={teamName || 'the workspace'}
            onConnectTeam={() => { setTeamOnly(true); setSection('providers') }} />
          : <Flex direction="column" gap="12px">
          {mineElsewhere && <Text role="note" fontSize="12.5px" color="fg.muted">Your own harness (Only me) lives in the Varic desktop app.</Text>}
          {/* The team's own: a harness made here is a TEAM harness (`workspace_id`). */}
          <HarnessSection
            projectId={null}
            workspaceId={workspace.id}
            team={{ workspace: 'this workspace' }}
            assign={assign}
            savedHarnessId={workspace.harness_id ?? null}
            onAssigned={(_id, name) => setHarnessName(name || null)}
            onOpenProviders={() => setSection('providers')}
          />
        </Flex>)}
      </Box>
    </Flex>
  )
}
