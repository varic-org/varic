// The settings tab, split into siblings (see CODEBASE_RULEBOOK.md). This file is
// the left nav and the pane router only; every section lives next door.

import { useState, useEffect } from 'react'
import { Box, Flex, Text, Heading } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { useCloudSession } from '../../../auth/CloudSessionContext'
import RunnerPanel from '../RunnerTab/RunnerPanel'
import KnowledgeTab from '../KnowledgeTab'
import RulebookTab from '../RulebookTab'
import type { Section } from './options'
import {
  resolveSection,
  navLists,
  REASONINGBANK_LABEL,
  DELIVERY_LABEL,
  REVIEW_IDENTITY_LABEL,
} from './options'
import { ReasoningBankSection } from './ReasoningBankSection'
import { DeliverySection } from './DeliverySection'
import { NamingSection } from './NamingSection'
import { ReviewIdentitySection } from './ReviewIdentitySection'
import { EnvironmentSection } from './EnvironmentSection'
import { RunnerSection } from './RunnerSection'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import { BoxSection } from './BoxSection'
import { WorkersSection } from './WorkersSection'
import SiteOriginsSection from './SiteOriginsSection'
import { ProjectAISection } from './ProjectAISection'
import HarnessSection from '../Harness/HarnessSection'
import { SectionNav } from './SectionNav'
import type { SectionNavItem } from './SectionNav'

interface SettingsTabProps {
  projectId: number
  // A LOCAL desktop project (runnerStatus.isLocalDesktopRunner): EnvironmentSection needs it
  // to say where the values are used, and Box shows this computer's runner for it.
  isLocal: boolean
  // Deep-link target (e.g. ?section=environment).
  initialSection?: string
  /** The AI card opened on its models (`?open=endpoint`: My model). */
  open?: string
}

type NavItem = SectionNavItem<Section>

export default function SettingsTab({
  projectId, isLocal, initialSection, open,
}: SettingsTabProps) {
  const [section, setSection] = useState<Section>(resolveSection(initialSection))
  const [currentMode, setCurrentMode] = useState<string | null>(null)
  const [currentDelivery, setCurrentDelivery] = useState<string | null>(null)
  // '' is a real value here (inherit varic's default), so null alone means "not loaded".
  const [currentBranchTemplate, setCurrentBranchTemplate] = useState<string | null>(null)
  const [currentPrTitleTemplate, setCurrentPrTitleTemplate] = useState<string | null>(null)
  // The naming pane's IN-PROGRESS edits, held here because only this component outlives a
  // section change — the nav renders one section and unmounts the rest, so a draft owned by
  // NamingSection died on a click to Reviews while the pane still read "unsaved changes".
  const [draftBranchTemplate, setDraftBranchTemplate] = useState<string | null>(null)
  const [draftPrTitleTemplate, setDraftPrTitleTemplate] = useState<string | null>(null)
  const [currentReviewIdentity, setCurrentReviewIdentity] = useState<string | null>(null)
  const [currentEnvCount, setCurrentEnvCount] = useState<number | null>(null)
  const [loadError, setLoadError] = useState(false)
  // A box project's box connects itself: its token is the box's, so it never reaches a screen.
  // null until the project loads, so the token pane cannot flash up for a box project.
  const [onBox, setOnBox] = useState<boolean | null>(null)
  const [workspaceId, setWorkspaceId] = useState<number | null>(null)
  // The project's harness (which models run its tickets): null until it loads, '' = none of
  // its own (the workspace default runs it). The wizard promises it can be changed here.
  const [harnessId, setHarnessId] = useState<string | null>(null)
  const [harnessName, setHarnessName] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    setLoadError(false)
    setOnBox(null)
    devtoolsService.getProject(projectId)
      .then(p => {
        if (!active) return
        setCurrentMode(p.reasoningbank_mode ?? 'shadow')
        setCurrentDelivery(p.delivery_mode ?? 'pr')
        setCurrentBranchTemplate(p.branch_template ?? '')
        setCurrentPrTitleTemplate(p.pr_title_template ?? '')
        setCurrentReviewIdentity(p.review_identity ?? 'account')
        setOnBox(p.runs_on === 'box')
        setWorkspaceId(p.workspace_id ?? null)
        setHarnessId(p.harness_id ?? '')
        setHarnessName(p.harness_name ?? null)
      })
      .catch(() => { if (active) setLoadError(true) })
    return () => { active = false }
  }, [projectId])

  // Annotated on the literal, not on the filtered result: `.filter` on a bare literal drops
  // the contextual type and `id` widens to `string`, which fails the NavItem[] assignment.
  // AI providers and the Harness are the WORKSPACE's (workspace Settings); a project chooses
  // here whether it uses the workspace's AI or keys of its own.
  const allNav: NavItem[] = [
    { id: 'box', label: 'Worker', caption: isLocal ? 'This computer' : undefined },
    { id: 'providers', label: 'AI' },
    { id: 'harness', label: 'Harness', caption: harnessName || undefined },
    // The three memories, together: what you told it (Knowledge), how the repo is written
    // (Rulebook), what the agents learned (ReasoningBank). Knowledge and Rulebook were rail
    // capabilities until they moved here; their old `?tab=` addresses redirect (navigation.ts).
    { id: 'knowledge', label: 'Knowledge' },
    { id: 'rulebook', label: 'Rulebook' },
    { id: 'reasoningbank', label: 'ReasoningBank', caption: currentMode ? REASONINGBANK_LABEL[currentMode] ?? currentMode : undefined },
    { id: 'delivery', label: 'Delivery', caption: currentDelivery ? DELIVERY_LABEL[currentDelivery] ?? currentDelivery : undefined },
    // Between Delivery and Reviews on purpose: Delivery decides WHETHER a pull request
    // is opened, Naming what it is called, Reviews who signs it.
    // The saved template, ellipsized. Nothing when it is empty: absence already says it.
    { id: 'naming', label: 'Naming', caption: currentBranchTemplate || undefined },
    { id: 'reviews', label: 'Reviews', caption: currentReviewIdentity ? REVIEW_IDENTITY_LABEL[currentReviewIdentity] ?? currentReviewIdentity : undefined },
    { id: 'environment', label: 'Environment', caption: currentEnvCount ? `${currentEnvCount} set` : undefined },
    { id: 'runner', label: 'Machine token' },
    // DEPLOYMENT scope, not this project's: what decides whether it exists is whether a
    // deployment is connected, NOT whether this project is local. Dropped below when it
    // is not — an absent deployment has no boxes, and that is a real absence.
    { id: 'workers', label: 'All workers' },
    { id: 'siteorigins', label: 'Site origins' },
  ]
  // `undefined` is the unresolved probe, and it must not flash the item in: only a
  // resolved `true` means there is a deployment holding boxes.
  const hasDeployment = useCloudSession() === true
  // The fleet read IS the staff check: a 403 means this person is not varic staff. The
  // desktop app's own backend has one user and it is never staff, so it is not asked.
  const [fleet, setFleet] = useState(false)
  useEffect(() => {
    if (!hasDeployment || isAppBackendHost()) return
    let active = true
    devtoolsService.listWorkers()
      .then(() => { if (active) setFleet(true) })
      .catch(() => { if (active) setFleet(false) })
    return () => { active = false }
  }, [hasDeployment])
  const appRunner = isLocal
  const nav: NavItem[] = allNav.filter(item => navLists(item.id, { hasDeployment, onBox, fleet, appRunner }))

  const paneTitle =
    section === 'providers' ? 'AI'
    : section === 'harness' ? 'Harness'
    : section === 'siteorigins' ? 'Site origins'
    : section === 'reasoningbank' ? 'ReasoningBank'
    : section === 'delivery' ? 'Delivery'
    : section === 'naming' ? 'Branch & PR naming'
    : section === 'reviews' ? 'Reviews'
    : section === 'environment' ? 'Environment variables'
    : section === 'workers' ? 'All workers'
    : section === 'box' ? 'Worker'
    : 'Machine token'

  return (
    <Flex h="100%" overflow="hidden">
      <SectionNav title="Project settings" items={nav} active={section} onSelect={setSection} />

      {/* Right pane. Knowledge and Rulebook bring their own padded, headed pane — they were
          whole tabs — so they render in its place rather than inside it. */}
      {section === 'knowledge' ? (
        <KnowledgeTab
          projectId={projectId}
          onOpenRulebook={() => setSection('rulebook')}
          onOpenMemory={() => setSection('reasoningbank')}
        />
      ) : section === 'rulebook' ? (
        <RulebookTab projectId={projectId} />
      ) : (
      <Box flex="1" overflowY="auto" px="28px" py="20px">
        <Heading level={2} mb="20px">
          {paneTitle}
        </Heading>
        {section === 'providers'
          ? <ProjectAISection projectId={projectId} isLocal={isLocal} open={open} />
          : section === 'harness'
          ? (harnessId === null
              ? <Text color="fg.muted" fontSize="13px">{loadError ? 'Couldn’t read this project’s harness.' : 'Loading…'}</Text>
              : <HarnessSection projectId={projectId} workspaceId={workspaceId} savedHarnessId={harnessId || null}
                  onAssigned={(id, name) => { setHarnessId(id); setHarnessName(name || null) }}
                  onOpenProviders={() => setSection('providers')} />)
          : section === 'reasoningbank'
          ? (loadError
              ? <Text textStyle="bodySmall" color="danger.solid">
                  Couldn't load this project's settings. Refresh to try again.
                </Text>
              : <ReasoningBankSection projectId={projectId} savedMode={currentMode} onSaved={setCurrentMode} />)
          : section === 'delivery'
          ? (loadError
              ? <Text textStyle="bodySmall" color="danger.solid">
                  Couldn't load this project's settings. Refresh to try again.
                </Text>
              : <DeliverySection projectId={projectId} savedMode={currentDelivery} onSaved={setCurrentDelivery} />)
          : section === 'naming'
          ? (loadError
              ? <Text textStyle="bodySmall" color="danger.solid">
                  Couldn't load this project's settings. Refresh to try again.
                </Text>
              : <NamingSection
                  projectId={projectId}
                  savedBranch={currentBranchTemplate}
                  savedPrTitle={currentPrTitleTemplate}
                  branch={draftBranchTemplate}
                  prTitle={draftPrTitleTemplate}
                  setBranch={setDraftBranchTemplate}
                  setPrTitle={setDraftPrTitleTemplate}
                  onSaved={(b, t) => {
                    setCurrentBranchTemplate(b)
                    setCurrentPrTitleTemplate(t)
                    setDraftBranchTemplate(b)
                    setDraftPrTitleTemplate(t)
                  }}
                />)
          : section === 'reviews'
          ? (loadError
              ? <Text textStyle="bodySmall" color="danger.solid">
                  Couldn't load this project's settings. Refresh to try again.
                </Text>
              : <ReviewIdentitySection projectId={projectId} savedIdentity={currentReviewIdentity} onSaved={setCurrentReviewIdentity} />)
          : section === 'environment'
          ? <EnvironmentSection projectId={projectId} isLocal={isLocal} onCount={setCurrentEnvCount} />
          : section === 'box'
          // A local project runs on this computer: its box is this computer's runner.
          ? (isLocal ? <RunnerPanel projectId={projectId} /> : <BoxSection projectId={projectId} workspaceId={workspaceId} />)
          : section === 'workers'
          // A `?section=workers` deep link resolves even with no deployment (resolveSection
          // deliberately does not rewrite it). The pane still renders and `fleetMessage`
          // turns the server's refusal into the sentence, so the absence is stated once.
          ? <WorkersSection />
          : section === 'siteorigins'
          ? (isLocal
              // The extension reaches cloud projects only: one sentence, and no control
              // that could not work.
              ? <Text maxW="720px" textStyle="bodySmall" color="fg.muted" lineHeight="1.6">
                  The browser extension works on cloud projects. This project runs on this
                  computer, so the extension is not available for it yet.
                </Text>
              : <SiteOriginsSection projectId={projectId} />)
          : <RunnerSection projectId={projectId} onBox={onBox} appRunner={appRunner} onOpenYourBox={() => setSection('box')} />}
      </Box>
      )}
    </Flex>
  )
}
