// The parameter shapes for the two view modules, transcript.tsx and shell.tsx. A
// types-only leaf, so the pair that shares it cannot become circular.

import type { ReactNode } from 'react'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import type { AiState } from './aiState'
import type { AttachPolicy } from './attachments'
import type { ChatSource } from './chatSources'
import type { ChatState } from './chatState'
import type { Message, MicProps, PendingAttachment, StreamBuffer } from './types'

interface TranscriptArgs {
  displayMessages: Message[]
  activeConvKey: string | null
  loading: boolean
  buffer: StreamBuffer | undefined
  retryText: string | null
  handleRetry: () => void
}

interface ChatShellArgs {
  conversations: MicProps['conversations']
  conversationsLoading: boolean
  conversationId: string | null
  scope: MicProps['scope']
  workspaceId: number | null
  readOnly: boolean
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
  /** The transcript has no messages yet — see composerArgs. */
  chatEmpty: boolean
  onOpenIntegrations: MicProps['onOpenIntegrations']
  boxOffline: MicProps['boxOffline']
  /** The project's connected sources, and which of them this conversation consults. */
  chatSources: ChatSource[] | null
  selectedSources: string[]
  setSelectedSources: (ids: string[]) => void
  renderedMessages: ReactNode
  scrollRef: ChatState['scrollRef']
  shouldAutoScroll: boolean
  rePin: () => void
  scrollToBottom: () => void
  loading: boolean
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
  aiState: AiState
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
      less than everything. Derived once, in useAttachments. */
  attachPolicy: AttachPolicy
  dropActive: boolean
  setDropActive: ChatState['setDropActive']
  renameError: string | null
  deleteError: string | null
  setDeleteError: ChatState['setDeleteError']
}

export type { ChatShellArgs, TranscriptArgs }
