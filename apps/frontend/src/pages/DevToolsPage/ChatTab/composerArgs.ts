import type React from 'react'
import type { CatalogModel } from '../../../components/modelCatalog'
import type { ChatContext, ChatScope } from '../../../services/devtoolsService/chatTypes'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import type { AttachPolicy } from './attachments'
import type { ChatSource } from './chatSources'
import type { PendingAttachment } from './types'

// ─── The composer's parameter shapes ──────────────────────────────────────────
// The types-only leaf of the Composer family — `viewArgs.ts` for the composer. It
// imports nothing from its own siblings, so the three view modules that share it cannot
// form a cycle, and Composer.tsx keeps its element tree instead of carrying ninety lines
// of parameter type.
//
// The three view modules are called as PLAIN FUNCTIONS from Composer's render, not
// mounted as components, so `isLocal` arrives already defaulted — hence the resolved
// (non-optional) type below rather than a `Pick` that would re-open it to undefined.

interface ComposerProps {
  micError: string | null
  setMicError: (err: string | null) => void
  selectedModel: string
  setSelectedModel: (model: string) => void
  /** Session thinking level (FB-19 round 2): armed only while on the selected
      model's own reasoning_levels; undefined = unarmed = no field on the send. */
  selectedEffort: string | undefined
  setSelectedEffort: (effort: string | undefined) => void
  /** Session extended-thinking toggle (2026-08-10): armed only while the
      selected model carries the 'thinking-toggle' capability; false = no field
      on the send. Local-only seam (Agent SDK). */
  selectedThinking: boolean
  setSelectedThinking: (on: boolean) => void
  /** The workspace's AI Chat (no project): its default row is the workspace's. */
  onWorkspace?: boolean
  /** Where the chat is, for the model picker: whose key pays and what the workspace used before. */
  pickerScope?: { projectId: number } | { workspaceId: number }
  /** Live model catalog (GET /harnesses/). Empty until it loads — the picker then
      shows only the default row and lists no vendor of its own. */
  catalog?: CatalogModel[]
  /** FB-24: the concrete model a "Project default" send runs on, as resolved by
      the server (GET /harnesses/ chat_default_model). undefined = the
      server didn't say (older server) — the picker then shows the
      plain label and claims no name, which is still true. */
  chatDefaultModel?: string
  /** The project chose no AI: "Project default" is refused with NO_AI and a Choose AI. */
  noAI?: boolean
  /** The start page is up and offers the connect itself: no second one here. */
  startPage?: boolean
  /** Providers with credentials. Others render disabled with a reason — every one of them
      when the list is empty. null = not answered yet (the picker waits). */
  connectedProviders?: string[] | null
  /** Connect-a-provider, so the picker's Connect button actually connects. */
  connect?: ProviderConnect
  /** Runtimes this project's chat can execute, as its server states them
      (`chat_runtimes` on GET /harnesses/). A model outside the list renders disabled
      with the reason — the picker must never offer something the send will 400. */
  runnableRuntimes?: string[]
  /** Runtimes whose chat turn applies the armed effort (`chat_effort_runtimes`). A row
      outside the list draws no dial — a control that changes nothing must not render. */
  effortRuntimes?: string[]
  /** The picker's key groups (keyLookup.sourceLabels). */
  providerSources?: Record<string, { label: string; blocked?: string }>
  /** Local surface (gates the local-only seams). '' selectedModel = the default row on both
      planes, resolved server-side. */
  isLocal?: boolean
  loading: boolean
  conversationId: string | null
  /** `unpriced`: the model turns in view the server put no price on (`messages.unpricedTurns`). */
  convStats: { tokens: number; input: number; output: number; cost: number | null; unpriced?: number; context?: ChatContext | null }
  /** Where this chat's conversations live, for the context estimate and Compress now. */
  scope: ChatScope
  /** Reload the transcript (Compress now's divider). */
  onCompressed: (conversationId: string) => void
  isFocused: boolean
  setIsFocused: (v: boolean) => void
  input: string
  setInput: (v: string) => void
  isRecording: boolean
  isTranscribing: boolean
  committedTextRef: React.MutableRefObject<string>
  handleSend: () => void
  handleToggleRecording: (currentInput: string) => void
  micHovered: boolean
  setMicHovered: (v: boolean) => void
  stopReady: boolean
  handleStop: (e: { detail: number }) => void
  sendHovered: boolean
  setSendHovered: (v: boolean) => void
  sendActive: boolean
  setSendActive: (v: boolean) => void
  /** The SURFACE condition: cloud has no attachment serve route at all
      (web_chat.get_attachment is local-only), so there is nothing to offer there. */
  showAttach: boolean
  /** The MODEL condition, orthogonal to the surface: what the row this chat sends on
      may be handed, plus the one-line reason when that is less than everything. */
  attachPolicy: AttachPolicy
  attachments: PendingAttachment[]
  onAddFiles: (files: File[]) => void
  onRemoveAttachment: (id: string) => void
  attachError: string | null
  setAttachError: (err: string | null) => void
  dropActive: boolean
  setDropActive: (v: boolean) => void
  // A non-desktop size is mid-draw ⇒ serialize: disable send (one size at a time).
  /** The project's connected sources this chat may consult. Empty = this project has
      connected none, and the button says so and offers the door to Integrations. */
  chatSources: ChatSource[] | null
  /** The ticked ids — every source until someone unticks one. */
  selectedSources: string[]
  setSelectedSources: (ids: string[]) => void
  /** The transcript has no messages yet. The typing hints run ONLY then: once a chat is
   *  under way the person knows what this box is for, and a question typing itself beside
   *  their own conversation is decoration competing with the thing they came back to read.
   *  A plain placeholder takes over. */
  chatEmpty: boolean
  /** The Integrations page, from DevToolsPage's selectCapability — the Sources popover's
      door when the project has connected nothing. */
  onOpenIntegrations: () => void
}

export interface ModeRowArgs extends Pick<ComposerProps,
  'selectedModel' | 'setSelectedModel' | 'selectedEffort' | 'setSelectedEffort' |
  'selectedThinking' | 'setSelectedThinking' | 'connectedProviders' | 'connect' |
  'runnableRuntimes' | 'effortRuntimes' | 'providerSources' | 'pickerScope' | 'loading' | 'convStats'> {
  isLocal: boolean
  onWorkspace: boolean
  catalogModels: CatalogModel[]
  resolvedDefaultModelId: string | undefined
  resolvedRow: CatalogModel | undefined
  noAI: boolean
  openHarness: () => void
  showCost: boolean
  contextRing: React.ReactNode
}

export type AttachStripArgs = Pick<ComposerProps,
  'showAttach' | 'attachPolicy' | 'attachments' | 'onRemoveAttachment' | 'attachError' |
  'setAttachError'>

export interface ComposerCardArgs extends Pick<ComposerProps,
  'loading' | 'isFocused' | 'setIsFocused' | 'input' | 'setInput' |
  'isRecording' | 'isTranscribing' | 'committedTextRef' | 'handleSend' | 'stopReady' |
  'handleStop' | 'sendHovered' | 'setSendHovered' | 'sendActive' | 'setSendActive' |
  'showAttach' | 'attachPolicy' | 'onAddFiles' | 'dropActive' | 'setDropActive' | 'micError' |
  'handleToggleRecording' | 'micHovered' | 'setMicHovered' | 'chatSources' |
  'selectedSources' | 'setSelectedSources' | 'chatEmpty' | 'onOpenIntegrations' |
  'onWorkspace'> {
  canSend: boolean
  micIdleOffline: boolean
}

export type { ComposerProps }
