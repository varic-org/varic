// The argument shapes for the view half of the shell (shell.tsx and panes.tsx).
//
// They live in their own leaf — importing types only, and nothing else from the family
// — two view modules share them, so a
// home in either one would make the pair circular. Keeping them here also keeps
// shell.tsx's 418-line element tree byte-identical to the single-file version rather
// than pushing it back over the ceiling with 70 lines of parameter type.

import type { Dispatch, MutableRefObject, ReactNode, RefObject, SetStateAction } from 'react'
import type { ChatScope, ConversationSummary, Stream, TicketRow } from '../../services/devtoolsService'
import type { MicProps, StreamBuffer } from './ChatTab/types'
import type { CreateCaveat } from '../../utils/routeCaveat'
import type { Tab } from './tabs'
import type { ModelGate } from './Onboarding/onboardingState'

// The open plan, and the per-conversation Build claim carrying the approved revision.
type OpenPlan = { planId: string; title: string; conversationId: string }
type PlanClaim = { id: string; revision?: number; content?: string }
// react-router's setter, in the two shapes the page calls it with.
type SetSearchParams = (
  next: (prev: URLSearchParams) => URLSearchParams,
  opts?: { replace?: boolean },
) => void

interface ChangesPaneArgs {
  changesMaximized: boolean
  sview: 'chat' | 'board'
  changesOpen: boolean
  selectedStreamObj: Stream | undefined
  projectId: number | null
  isLocal: boolean
  setChangesMaximized: Dispatch<SetStateAction<boolean>>
  closeChanges: () => void
  changesEpoch: number
}

interface PlanPaneArgs {
  openPlan: OpenPlan | null
  projectId: number | null
  projectName: string
  plansBuilt: Map<string, string[]>
  chatBuffersRef: MutableRefObject<Map<string, StreamBuffer>>
  startExtract: MicProps['startExtract']
  selectedStream: 'general' | number | null
  setOpenPlan: Dispatch<SetStateAction<OpenPlan | null>>
}

interface ChatTabArgs {
  openPlanPane: (p: OpenPlan) => void
  plansBuilt: Map<string, string[]>
  reviewsBuilt: Map<string, string[]>
  activeConvKey: string | null
  buildingPlan: ReadonlyMap<string, PlanClaim>
  setPlansBuilt: Dispatch<SetStateAction<Map<string, string[]>>>
  setBuildingPlan: Dispatch<SetStateAction<ReadonlyMap<string, PlanClaim>>>
  buildingReview: ReadonlyMap<string, string>
  setReviewsBuilt: Dispatch<SetStateAction<Map<string, string[]>>>
  setBuildingReview: Dispatch<SetStateAction<ReadonlyMap<string, string>>>
  projectId: number | null
  // The project's chats, else the workspace's (a chat with no project); null until known.
  chatScope: ChatScope | null
  workspaceId: number | null
  selectedStream: 'general' | number | null
  streamReadOnly: boolean
  conversations: ConversationSummary[]
  conversationsFor: ChatScope | null
  conversationsLoading: boolean
  setConversations: Dispatch<SetStateAction<ConversationSummary[]>>
  refreshConversations: () => Promise<ConversationSummary[] | null>
  handlePinConversation: (id: string) => void
  railHandover: boolean
  pendingOpenConv: string | null
  setPendingOpenConv: Dispatch<SetStateAction<string | null>>
  pendingFreshChat: boolean
  setPendingFreshChat: Dispatch<SetStateAction<boolean>>
  newChatToken: number
  requestNewChat: () => void
  lastRekey: { from: string; to: string } | null
  isLocal: boolean
  isRecording: boolean
  micError: string | null
  setMicError: Dispatch<SetStateAction<string | null>>
  isTranscribing: boolean
  committedTextRef: MutableRefObject<string>
  handleToggleRecording: (currentInput: string) => void
  chatSetInputRef: MutableRefObject<((text: string) => void) | null>
  selectStream: (id: number) => void
  pendingSeed: { streamId: number; convId: string } | null
  setActiveConvKey: Dispatch<SetStateAction<string | null>>
  getBuffer: MicProps['getBuffer']
  findActiveBufferKey: MicProps['findActiveBufferKey']
  bumpBuffer: MicProps['bumpBuffer']
  dismissBuffer: MicProps['dismissBuffer']
  startChatStream: MicProps['startChatStream']
  startExtract: MicProps['startExtract']
  stopChatStream: MicProps['stopChatStream']
  /** The Integrations page — `selectCapability('integrations')`. The chat pane's Sources
   *  picker offers it when the project has connected nothing. */
  onOpenIntegrations: () => void
  boxOffline: { onChangeBox: () => void } | null
}

interface ShellArgs {
  loadError: string | null
  inRoom: boolean
  inCapability: boolean
  capabilityTab: Tab
  /** The workspace address names nothing yet: no tab is lit and no panel drawn until the
   *  landing is decided (useWorkspaceLanding). */
  atLanding: boolean
  /** "‹ Workspace" on the project rail: back to the workspace's project list. */
  leaveProject: () => void
  goHome: () => void
  selectCapability: (t: Tab, section?: string) => void
  shipToast: string | null
  actionError: string | null
  setActionError: Dispatch<SetStateAction<string | null>>
  contentRef: RefObject<HTMLDivElement | null>
  projectId: number | null
  // Carried in on the navigation that created the project (utils/routeCaveat.ts).
  credentialCaveat: CreateCaveat | null
  dismissCredentialCaveat: () => void
  visibleStreams: Stream[]
  openRoomConversation: (streamKey: 'general' | number, convId?: string) => void
  setPendingFreshChat: Dispatch<SetStateAction<boolean>>
  fetchStreams: () => void
  tickets: TicketRow[]
  refreshBoard: () => void
  isLocal: boolean
  searchParams: URLSearchParams
  /** `?run=<id>`, parsed in navigation.ts — the workflow run a deep link asked for. */
  runParam: number | null
  setSearchParams: SetSearchParams
  isGeneral: boolean
  selectedStream: 'general' | number | null
  selectedStreamObj: Stream | undefined
  projectRepo: string
  streamReadOnly: boolean
  sview: 'chat' | 'board'
  setSview: (v: 'chat' | 'board') => void
  selectGeneral: () => void
  selectStream: (id: number) => void
  dismissShipped: (id: number) => void
  setInfoStream: Dispatch<SetStateAction<Stream | null>>
  infoStream: Stream | null
  railHandover: boolean
  conversations: ConversationSummary[]
  activeConvKey: string | null
  setPendingOpenConv: Dispatch<SetStateAction<string | null>>
  requestNewChat: () => void
  handlePinConversation: (id: string) => void
  toggleChanges: () => void
  changesOpen: boolean
  changesMaximized: boolean
  streamBusy: boolean
  streamAction: (fn: Promise<Stream>) => void
  changesPaneEl: ReactNode
  planPaneEl: ReactNode
  chatTabEl: ReactNode
  onboardingRail: ReactNode
  onboardingPanel: ReactNode
  boxDot: { color: string; description: string } | undefined
  /** A local project whose AI is not ready: How to run offers no run and links to the fix. */
  needsModel: ModelGate | null
  chatPanelId: string
  railSplit: boolean
  splitW: number
  contentW: number
  setSplitW: (px: number) => void
  commitSplitW: () => void
  resetSplitW: () => void
}

export type { ChangesPaneArgs, ChatTabArgs, OpenPlan, PlanClaim, PlanPaneArgs, ShellArgs }
