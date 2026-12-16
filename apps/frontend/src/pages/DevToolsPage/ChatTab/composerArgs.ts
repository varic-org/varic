import type React from 'react'
import type { CatalogModel } from '../../../components/modelCatalog'
import type { ChatContext, ChatScope } from '../../../services/devtoolsService/chatTypes'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import type { AttachPolicy } from './attachments'
import type { ChatSource } from './chatSources'
import type { ChatMode, PendingAttachment } from './types'
import { MODE_TONE, type ModeChip } from './modes'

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
  /** "Using Acme's team key through Varic" when the sending model's key is the team's. */
  teamKeyNote?: string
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
  councilLoading: boolean
  handleInvokeDevConsul: () => void
  extracting: boolean
  /** Extract tickets, or open the latest reply's unbuilt plan (ChatTab decides which). */
  handleExtractTickets: () => void
  /** At least one assistant reply has finished — Extract has something to read. */
  hasExchange: boolean
  /** The latest exchange already became a ticket draft or tickets: Extract stops leading. */
  alreadyExtracted: boolean
  /** The latest reply is an unbuilt plan: the button opens its pane instead. */
  opensPlan: boolean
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
  /** The team server's name when its projects could not be listed ('' when they were). */
  sourcesUnreached: string
  /** Ask for the projects list again. */
  retrySources: () => void
  /** The armed chat mode (sticky for the conversation). null = unarmed. */
  mode: ChatMode | null
  setMode: (mode: ChatMode | null) => void
  /** GENERAL chat (`isGeneralChat(streamId)`) — a plain chat about this codebase: no mode
      row, no Ask the consul, no Extract tickets. Derived ONCE in ChatTab, like modeChips. */
  isGeneral: boolean
  /** The transcript has no messages yet. The typing hints run ONLY then: once a chat is
   *  under way the person knows what this box is for, and a question typing itself beside
   *  their own conversation is decoration competing with the thing they came back to read
   *  (Ashwani, 2026-09-24). A plain placeholder takes over. */
  chatEmpty: boolean
  /** The Integrations page, from DevToolsPage's selectCapability — the Sources popover's
      door when the project has connected nothing. */
  onOpenIntegrations: () => void
  /** The mode roster for THIS send — derived ONCE in ChatTab (chatModes) and shared with
      the empty state, which renders the same modes as its blank-screen affordance. Passed
      in rather than derived here: two copies of "can Review run in this context" is how
      the two surfaces would come to say different things about the same send. */
  modeChips: ModeChip[]
}

export interface ModeRowArgs extends Pick<ComposerProps,
  'selectedModel' | 'setSelectedModel' | 'selectedEffort' | 'setSelectedEffort' |
  'selectedThinking' | 'setSelectedThinking' | 'connectedProviders' | 'connect' |
  'runnableRuntimes' | 'effortRuntimes' | 'teamKeyNote' | 'providerSources' | 'pickerScope' | 'loading' | 'convStats' | 'mode' | 'setMode' | 'modeChips'> {
  isLocal: boolean
  onWorkspace: boolean
  catalogModels: CatalogModel[]
  resolvedDefaultModelId: string | undefined
  resolvedRow: CatalogModel | undefined
  noAI: boolean
  openHarness: () => void
  showCost: boolean
  showModeChips: boolean
  contextRing: React.ReactNode
}

export type AttachStripArgs = Pick<ComposerProps,
  'showAttach' | 'attachPolicy' | 'attachments' | 'onRemoveAttachment' | 'attachError' |
  'setAttachError'>

export interface ComposerCardArgs extends Pick<ComposerProps,
  'loading' | 'conversationId' | 'isFocused' | 'setIsFocused' | 'input' | 'setInput' |
  'isRecording' | 'isTranscribing' | 'committedTextRef' | 'handleSend' | 'councilLoading' |
  'handleInvokeDevConsul' | 'extracting' | 'handleExtractTickets' | 'hasExchange' |
  'alreadyExtracted' | 'opensPlan' | 'stopReady' |
  'handleStop' | 'sendHovered' | 'setSendHovered' | 'sendActive' | 'setSendActive' |
  'showAttach' | 'attachPolicy' | 'onAddFiles' | 'dropActive' | 'setDropActive' | 'micError' |
  'handleToggleRecording' | 'micHovered' | 'setMicHovered' | 'chatSources' |
  'selectedSources' | 'setSelectedSources' | 'sourcesUnreached' | 'retrySources' | 'isGeneral' | 'chatEmpty' | 'onOpenIntegrations' |
  'onWorkspace'> {
  canSend: boolean
  armedChip: ModeChip | undefined
  armedTone: (typeof MODE_TONE)[ChatMode] | undefined
  attachWrapRef: React.RefObject<HTMLSpanElement>
  micIdleOffline: boolean
}

// ComposerProps crossed a module boundary; it is exported HERE rather than by adding an
// `export` keyword to the declaration, which would make the moved body indistinguishable
// from an edited one to refactor_guard_ts.
export type { ComposerProps }
