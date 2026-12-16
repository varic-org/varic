// The parameter shapes for the two view modules, transcript.tsx and shell.tsx.
//
// A types-only leaf: it imports types and nothing else from the family, so the pair
// that shares it cannot become circular. Keeping the ninety-odd shell parameters here
// is also what lets shell.tsx carry the 417-line element tree byte-identically instead
// of pushing it back over the ceiling with parameter type.

import type { ReactNode } from 'react'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import type { AttachPolicy } from './attachments'
import type { ChatSource } from './chatSources'
import type { ChatState } from './chatState'
import type { ModeChip } from './modes'
import type { ComposedAnswer } from './QuestionsBlock'
import type { ChatMode, Message, MicProps, PendingAttachment, StreamBuffer } from './types'

interface TranscriptArgs {
  displayMessages: Message[]
  activeConvKey: string | null
  onOpenStream: MicProps['onOpenStream']
  conversationId: string | null
  projectId: number | null
  buildingPlan: MicProps['buildingPlan']
  handleTicketsDraftCreated: (msgIndex: number, ticketIds: string[]) => void
  handleToggleHighlight: (messageId: string) => Promise<void>
  loading: boolean
  buffer: StreamBuffer | undefined
  retryText: string | null
  handleRetry: () => void
  plansBuilt: MicProps['plansBuilt']
  onOpenPlan: MicProps['onOpenPlan']
  reviewsBuilt: MicProps['reviewsBuilt']
  extracting: boolean
  readOnly: boolean
  messagesLoading: boolean
  handleDraftFixTickets: (reviewId: string) => void
  handleSubmitAnswers: (answers: ComposedAnswer[]) => void
}

interface ChatShellArgs {
  panelHidden: boolean
  conversations: MicProps['conversations']
  conversationsLoading: boolean
  conversationId: string | null
  scope: MicProps['scope']
  workspaceId: number | null
  readOnly: boolean
  // The workstream's lock alone: it disables New chat, which a shared chat's lock must not.
  streamReadOnly: boolean
  // Who shared the open chat when it is a teammate's (read-only), else null.
  sharedBy: string | null
  handleCopyShared: () => void
  handleSelectConversation: (id: string) => void
  handleNewChat: () => void
  onNewChat: MicProps['onNewChat']
  onConversationsChange: MicProps['onConversationsChange']
  setRenameError: ChatState['setRenameError']
  handleDeleteConversation: (id: string) => void
  onPinConversation: MicProps['onPinConversation']
  messagesContainerRef: ChatState['messagesContainerRef']
  handleMessagesScroll: () => void
  displayMessages: Message[]
  loadError: string | null
  loadConversation: (id: string) => void
  messagesLoading: boolean
  modeChips: ModeChip[]
  mode: ChatMode | null
  setMode: ChatState['setMode']
  /** `isGeneralChat(streamId)` — General is a plain chat about this codebase: no mode
   *  row, no build affordances. A stream keeps all of them. */
  isGeneral: boolean
  /** The transcript has no messages yet — see composerArgs. */
  chatEmpty: boolean
  onOpenIntegrations: MicProps['onOpenIntegrations']
  boxOffline: MicProps['boxOffline']
  /** The project's connected sources, and which of them this conversation consults. */
  chatSources: ChatSource[] | null
  selectedSources: string[]
  setSelectedSources: (ids: string[]) => void
  sourcesUnreached: string
  retrySources: () => void
  renderedMessages: ReactNode
  scrollRef: ChatState['scrollRef']
  shouldAutoScroll: boolean
  rePin: () => void
  scrollToBottom: () => void
  loading: boolean
  councilLoading: boolean
  extracting: boolean
  toolStatus: string | null
  composerLocked: boolean
  micError: MicProps['micError']
  setMicError: MicProps['setMicError']
  selectedModel: string
  setSelectedModel: ChatState['setSelectedModel']
  selectedEffort: string | undefined
  setSelectedEffort: ChatState['setSelectedEffort']
  selectedThinking: boolean
  setSelectedThinking: ChatState['setSelectedThinking']
  catalog: ChatState['catalog']
  chatDefaultModel: string | undefined
  connectedProviders: string[] | null | undefined
  connectProvider: ProviderConnect & { dialog: ReactNode }
  chatRunnableRuntimes: string[]
  chatEffortRuntimes: string[] | undefined
  noAI: boolean
  teamKeyNote: string
  providerSources: Record<string, { label: string; blocked?: string }>
  isLocal: boolean
  convStats: ChatState['convStats']
  isFocused: boolean
  setIsFocused: ChatState['setIsFocused']
  input: string
  setInput: ChatState['setInput']
  isRecording: boolean
  isTranscribing: boolean
  committedTextRef: MicProps['committedTextRef']
  handleSend: () => void
  handleToggleRecording: MicProps['handleToggleRecording']
  micHovered: boolean
  setMicHovered: ChatState['setMicHovered']
  handleInvokeDevConsul: () => void
  handleExtractTickets: () => void
  hasExchange: boolean
  alreadyExtracted: boolean
  opensPlan: boolean
  stopReady: boolean
  handleStop: (e: { detail: number }) => void
  sendHovered: boolean
  setSendHovered: ChatState['setSendHovered']
  sendActive: boolean
  setSendActive: ChatState['setSendActive']
  pendingAttachments: PendingAttachment[]
  addFiles: (files: File[]) => Promise<void>
  removeAttachment: (id: string) => void
  attachError: string | null
  setAttachError: ChatState['setAttachError']
  /** What the SELECTED model may be handed, and the one-line reason when that is
      less than everything. Derived once, in useAttachments, from the same row the
      mode roster reads. */
  attachPolicy: AttachPolicy
  dropActive: boolean
  setDropActive: ChatState['setDropActive']
  renameError: string | null
  deleteError: string | null
  setDeleteError: ChatState['setDeleteError']
}

export type { ChatShellArgs, TranscriptArgs }
