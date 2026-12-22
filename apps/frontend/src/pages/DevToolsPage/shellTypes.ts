// The argument shapes for the view half of the shell (shell.tsx and panes.tsx). A leaf of
// types only, shared by both, so neither has to import the other.

import type { Dispatch, MutableRefObject, ReactNode, SetStateAction } from 'react'
import type { ChatScope, ConversationSummary, Stream } from '../../services/devtoolsService'
import type { MicProps } from './ChatTab/types'
import type { CreateCaveat } from '../../utils/routeCaveat'
import type { Tab } from './tabs'
import type { ModelGate } from './Onboarding/onboardingState'

interface ChatTabArgs {
  projectId: number | null
  // The project's chats, else the workspace's (a chat with no project); null until known.
  chatScope: ChatScope | null
  workspaceId: number | null
  conversations: ConversationSummary[]
  conversationsFor: ChatScope | null
  conversationsLoading: boolean
  setConversations: Dispatch<SetStateAction<ConversationSummary[]>>
  refreshConversations: () => Promise<ConversationSummary[] | null>
  handlePinConversation: (id: string) => void
  pendingOpenConv: string | null
  setPendingOpenConv: Dispatch<SetStateAction<string | null>>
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
  setActiveConvKey: Dispatch<SetStateAction<string | null>>
  getBuffer: MicProps['getBuffer']
  findActiveBufferKey: MicProps['findActiveBufferKey']
  dismissBuffer: MicProps['dismissBuffer']
  startChatStream: MicProps['startChatStream']
  stopChatStream: MicProps['stopChatStream']
  /** The Integrations page — `selectCapability('integrations')`. The chat pane's Sources
   *  picker offers it when the project has connected nothing. */
  onOpenIntegrations: () => void
  boxOffline: { onChangeBox: () => void } | null
}

interface ShellArgs {
  inRoom: boolean
  inCapability: boolean
  capabilityTab: Tab
  /** "‹ Workspace" on the project rail: back to the workspace's project list. */
  leaveProject: () => void
  /** Leave the open workstream for the Workstreams tab. */
  goHome: () => void
  selectCapability: (t: Tab, section?: string) => void
  actionError: string | null
  setActionError: Dispatch<SetStateAction<string | null>>
  projectId: number | null
  // Carried in on the navigation that created the project (utils/routeCaveat.ts).
  credentialCaveat: CreateCaveat | null
  dismissCredentialCaveat: () => void
  streams: Stream[]
  /** The open project's workstreams have been read. */
  streamsReady: boolean
  fetchStreams: () => Promise<void>
  isLocal: boolean
  searchParams: URLSearchParams
  /** `?run=<id>`, parsed in navigation.ts — the workflow run a deep link asked for. */
  runParam: number | null
  selectedStreamObj: Stream | undefined
  selectStream: (id: number) => void
  chatTabEl: ReactNode
  onboardingRail: ReactNode
  onboardingPanel: ReactNode
  boxDot: { color: string; description: string } | undefined
  /** A local project whose AI is not ready: How to run offers no run and links to the fix. */
  needsModel: ModelGate | null
}

export type { ChatTabArgs, ShellArgs }
