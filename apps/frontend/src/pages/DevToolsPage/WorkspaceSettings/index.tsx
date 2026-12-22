// Workspace Settings. General (a personal workspace: where it runs, its name), AI providers (one
// card per provider), the harness, This computer (a personal workspace), Naming (how every project's branches and pull
// requests are named), and About. On a team workspace About is for its admins: this server, its
// public IPs and private network allowlist.
import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Flex, Heading, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { useActiveWorkspace } from '../../../hooks/useActiveWorkspaceId'
import { groupsFor } from '../../../utils/teamRows'
import { hostWhere } from '../../../hooks/useTeamRows'
import HarnessSection from '../Harness/HarnessSection'
import { SectionNav } from '../SettingsTab/SectionNav'
import { ThisComputerStatus } from '../WorkspaceBoxes'
import { GitHubIdentity } from './GitHubIdentity'
import { GeneralSection } from './GeneralSection'
import { GitHubLinkRow } from './GitHubLinkRow'
import { WorkspaceProviders } from './WorkspaceProviders'
import { AboutApp } from './AboutApp'
import { Place } from '../../../components/WorkspaceKind'
import { useAppVersion } from '../../../hooks/useAppVersion'
import type { NamingTemplates } from '../../../services/devtoolsService'
import { NamingSection } from './NamingSection'
import { loadNaming, sameNaming } from './namingSource'
import type { NamingSource } from './namingSource'
import { namingCaption } from '../SettingsTab/namingState'

type Section = 'general' | 'providers' | 'intelligence' | 'computer' | 'naming' | 'about'
const TITLES: Record<Section, string> = {
  general: 'General', providers: 'AI providers', intelligence: 'Harness', computer: 'This computer', naming: 'Branches & PRs', about: 'About',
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
    ? ['general', 'providers', 'intelligence', 'computer', 'naming', 'about'] : ['providers', 'intelligence', 'naming', ...(admin ? ['about' as const] : [])]
  const [section, setSection] = useState<Section>(sections.find(s => s === initialSection) ?? 'providers')
  // On the web, About appears once the workspace says this person is an admin.
  useEffect(() => { if (admin && initialSection === 'about') setSection('about') }, [admin, initialSection])
  const [harnessName, setHarnessName] = useState<string | null>(null)
  const appVersion = useAppVersion()
  // Naming's saved values and in-progress edits live here: the nav unmounts the pane on a
  // section change, and a half-written template must survive it.
  const [naming, setNaming] = useState<NamingTemplates | null>(null)
  const [namingDraft, setNamingDraft] = useState<NamingTemplates | null>(null)
  const [namingSource, setNamingSource] = useState<NamingSource | null>(null)
  const [namingError, setNamingError] = useState(false)
  const workspaceId = workspace?.id ?? null
  // The source in force, for the load and a save that land after the workspace moved on.
  const namingSourceRef = useRef<NamingSource | null>(null)
  useEffect(() => { namingSourceRef.current = namingSource }, [namingSource])
  // A half-written draft survives a read of the SAME workspace, never one of another.
  useEffect(() => {
    if (workspaceId === null) return
    let active = true
    setNamingError(false)
    loadNaming(workspaceId)
      .then(s => {
        if (!active) return
        if (!sameNaming(namingSourceRef.current, s)) setNamingDraft(null)
        setNamingSource(s)
        setNaming(s.saved)
      })
      .catch(() => {
        if (!active) return
        setNamingSource(null); setNaming(null); setNamingDraft(null); setNamingError(true)
      })
    return () => { active = false }
  }, [workspaceId])
  const items = sections.map(id => ({
    id, label: TITLES[id],
    caption: id === 'intelligence' ? harnessName ?? workspace?.harness_name ?? undefined
      : id === 'naming' ? namingNavCaption(naming)
      : id === 'about' && groups.mine && appVersion ? `v${appVersion}` : undefined,
  }))
  const assign = (harnessId: string) => devtoolsService.setDefaultHarness(workspace!.id, harnessId)
  const loading = <Text color="fg.muted">Loading…</Text>

  return (
    <Flex h="100%" overflow="hidden">
      <SectionNav title="Workspace settings" items={items} active={section} onSelect={setSection} />
      <Box flex="1" overflowY="auto" px="28px" py="20px">
        {/* A workspace on this computer says it under General. */}
        {!groups.mine && section === 'providers' && <Flex gap="8px" mb="16px" fontSize="13px">
          <Text color="fg.muted">Where it runs</Text><Place kind="cloud" host={window.location.host} /></Flex>}
        <Heading level={2} mb="20px">{TITLES[section]}</Heading>
        {section === 'general' && (!workspace ? loading : <GeneralSection key={workspace.id} workspace={workspace} />)}
        {section === 'about' && sections.includes('about') && <AboutApp app={groups.mine} workspaceId={workspace?.id ?? null} />}
        {section === 'naming' && workspace && !groups.mine && <GitHubIdentity key={workspace.id} workspaceId={workspace.id} readOnly={!admin} />}
        {section === 'naming' && (!workspace ? loading : namingError
          ? <Text textStyle="bodySmall" color="danger.solid">Couldn’t load this workspace’s naming. Refresh to try again.</Text>
          : <NamingSection source={namingSource} saved={naming} readOnly={!admin}
              draft={namingDraft} setDraft={setNamingDraft}
              onSaved={(n, from) => { if (sameNaming(namingSourceRef.current, from)) { setNaming(n); setNamingDraft(n) } }} />)}
        {section === 'computer' && <Flex direction="column" gap="16px" maxW="1000px">
          <ThisComputerStatus />
          {workspace && <GitHubLinkRow workspaceId={workspace.id} />}
        </Flex>}
        {section === 'providers' && (!workspace ? loading
          : <WorkspaceProviders key={workspace.id} workspaceId={workspace.id} workspaceName={workspace.name} app={groups.mine}
            open={search.get('open') ?? undefined} />)}
        {section === 'intelligence' && (!workspace ? loading : <Flex direction="column" gap="12px">
          <HarnessSection
            key={workspace.id}
            projectId={null}
            workspaceId={workspace.id}
            team={groups.mine ? undefined : { workspace: 'this workspace' }}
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
