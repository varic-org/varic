// Every piece of local state ChatTab owns, in the ORDER THE COMPONENT DECLARED IT.
//
// That order is not cosmetic: React identifies a hook by its call position, and the two
// effects living inside this run (the seed-conversation mirror and the setInput
// registration) run in that position too. The block was contiguous hooks-and-comments in
// the single-file version, so lifting it whole preserves both — which is exactly why it
// is one hook here and not several.

import { useCallback, useEffect, useRef, useState } from 'react'
import { pickFor } from '../../../components/ModelPicker'
import { keptPick, lastUsed, pickScope, readPick, writePick } from './pickStore'
import { PROJECT_DEFAULT_MODEL } from './modes'
import type { CatalogModel } from '../../../components/modelCatalog'
import type { ChatContext, ConversationSummary } from '../../../services/devtoolsService'
import type { ChatMode, Message, MicProps, PendingAttachment } from './types'

interface ChatStateArgs {
  projectId: number | null
  /** The workspace this chat is in: with no project, the pick is kept for the workspace's chat. */
  workspaceId?: number | null
  seedConversationId: MicProps['seedConversationId']
  chatSetInputRef: MicProps['chatSetInputRef']
}

function useChatState({ projectId, workspaceId = null, seedConversationId, chatSetInputRef }: ChatStateArgs) {
  // Server-loaded / non-live messages. When a live buffer exists for the active
  // conversation, the buffer's messages win (reconciliation below); otherwise the
  // server is authoritative and these render.
  const [messages, setMessages]             = useState<Message[]>([])
  const [messagesLoading, setMessagesLoading] = useState(false)
  const [loadError, setLoadError]           = useState<string | null>(null)
  const [conversationId, setConversationId] = useState<string | null>(null)
  const seedConvIdRef = useRef<string | null>(null)
  useEffect(() => { seedConvIdRef.current = seedConversationId ?? null }, [seedConversationId])
  // '' = project default on both planes: the server resolves it per project, pin-aware.
  // THE PICK IS ITS PROJECT'S. This pane outlives a project switch (nothing remounts it), so
  // a bare string carried Haiku from a Claude project onto an OpenAI-only one, selected and
  // disabled. Read through `pickFor`, a pick made elsewhere is this project's default.
  // It is also KEPT (`pickStore`): leaving the tab or the app must not cost the person their
  // model -- with a provider that has no default, that is every send. `scope` names whose it is.
  const scope = pickScope(projectId, workspaceId)
  const [pick, setPick] = useState(() => ({ projectId, scope, model: readPick(scope) || PROJECT_DEFAULT_MODEL, dropped: '' }))
  const selectedModel = pick.scope === scope ? pickFor(pick, projectId) : readPick(scope)
  const setSelectedModel = useCallback((model: string) => setPick({ projectId, scope, model, dropped: '' }), [projectId, scope])
  // A pick the chat drops by itself because it cannot run here now (`modelState`) is set aside:
  // it comes back when it can. Any choice made since -- the person's, a chat opened -- forgets it.
  const dropPick = useCallback((model: string) => setPick({ projectId, scope, model: PROJECT_DEFAULT_MODEL, dropped: model }), [projectId, scope])
  const droppedModel = pick.scope === scope && pick.projectId === projectId ? pick.dropped : ''
  // The person's own pick is what is kept; a pick the chat drops by itself is not forgotten.
  const pickModel = useCallback((model: string) => { writePick(scope, model); setSelectedModel(model) }, [scope, setSelectedModel])
  // A new chat, or a chat with no model of its own, starts on the kept pick.
  const startOnModel = useCallback((model: string) => setSelectedModel(model || readPick(scope)), [scope, setSelectedModel])
  // Thinking level for THIS session's sends (FB-19 round 2): every chat runtime
  // now applies it — local claude via ClaudeAgentOptions(effort), local codex
  // via CodexRunner's constructor (-c model_reasoning_effort), cloud via
  // output_config on the Anthropic call. Honest contract: undefined = unarmed =
  // no field on the wire; a value is sent ONLY while it sits on the selected
  // model's own reasoning_levels (the same rule the picker renders by, so
  // display == sent). Persists for the session; New Chat resets it.
  const [selectedEffort, setSelectedEffort] = useState<string | undefined>(undefined)
  // Extended-thinking toggle for THIS session's sends (2026-08-10). Same honest
  // contract as effort: false = unarmed = no field on the wire; true rides the
  // send ONLY while the sent model carries the 'thinking-toggle' capability
  // (the same rule the picker renders by, so display == sent). Local-only —
  // the seam is the Agent SDK's ThinkingConfigAdaptive; cloud has none.
  const [selectedThinking, setSelectedThinking] = useState<boolean>(false)
  // The armed chat mode. STICKY for the conversation: a plan almost never lands in
  // one send, so re-arming per message would be a tax on the normal path. It rides
  // every send until the pill's ✕ disarms it, and New Chat resets it — exactly the
  // effort/thinking lifecycle. null = unarmed = no field on the wire.
  const [mode, setMode] = useState<ChatMode | null>(null)
  // The live model catalog (provider / runtime / capabilities per row) — the
  // picker groups and gates on it. Empty until loaded; the picker waits on it and
  // offers no vendor of its own meanwhile.
  const [catalog, setCatalog]               = useState<CatalogModel[]>([])
  // FB-24: the model a project-default send actually runs on, named by the
  // orchestrator (never re-derived here — that derivation is pin- and
  // tier-aware and belongs on one side of the wire). undefined = the server
  // didn't say, and the composer then claims no name.
  const [chatDefaultModel, setChatDefaultModel] = useState<string | undefined>(undefined)
  // Providers with a project credential (undefined until loaded → unfiltered).
  // null = asked, not answered yet (the picker waits); undefined = the read failed (don't filter).
  const [connectedProviders, setConnectedProviders] = useState<string[] | null | undefined>(null)
  const [input, setInput]                   = useState('')
  const [councilLoading, setCouncilLoading] = useState(false)
  const [renameError, setRenameError]       = useState<string | null>(null)
  const [deleteError, setDeleteError]       = useState<string | null>(null)
  const [convStats, setConvStats]           = useState<{ tokens: number; input: number; output: number; cost: number | null; context?: ChatContext | null }>({ tokens: 0, input: 0, output: 0, cost: 0 })

  const scrollRef           = useRef<HTMLDivElement>(null)
  const messagesContainerRef = useRef<HTMLDivElement>(null)
  // Provisional buffer key for a brand-new conversation: the server only returns the
  // real conversation_id in the done frame, so a send with no conversationId keys its
  // buffer under this stable id until the parent re-keys it (then we adopt the real id).
  const provisionalKeyRef    = useRef<string | null>(null)
  const stopReadyRef         = useRef<boolean>(false)
  // F12: object URLs for the optimistic just-sent bubble's image thumbnails (blob:).
  // Revoked once a conversation reload/switch replaces those messages with server data
  // (whose attachment urls are serve-routes), so the blobs don't leak until reload.
  const liveBlobUrlsRef      = useRef<Set<string>>(new Set())

  // Register setInput into chatSetInputRef so DevToolsPage's recognition handler
  // can push committed text into this component's input even while the tab is inactive
  useEffect(() => {
    chatSetInputRef.current = setInput
    return () => { chatSetInputRef.current = null }
  }, [chatSetInputRef, setInput])

  const [shouldAutoScroll, setShouldAutoScroll] = useState(true)
  const [, forceRender] = useState(0)
  const [isFocused, setIsFocused] = useState(false)
  const [stopReady, setStopReady] = useState(false)
  const [micHovered, setMicHovered] = useState(false)
  const [sendHovered, setSendHovered] = useState(false)
  const [sendActive, setSendActive] = useState(false)
  const [pendingAttachments, setPendingAttachments] = useState<PendingAttachment[]>([])
  const [attachError, setAttachError] = useState<string | null>(null)
  const [dropActive, setDropActive] = useState(false)

  return {
    messages, setMessages, messagesLoading, setMessagesLoading, loadError, setLoadError,
    conversationId, setConversationId, seedConvIdRef,
    selectedModel, setSelectedModel, dropPick, droppedModel, pickModel, startOnModel, selectedEffort, setSelectedEffort,
    selectedThinking, setSelectedThinking, mode, setMode,
    catalog, setCatalog, chatDefaultModel, setChatDefaultModel,
    connectedProviders, setConnectedProviders, input, setInput,
    councilLoading, setCouncilLoading, renameError, setRenameError,
    deleteError, setDeleteError, convStats, setConvStats,
    scrollRef, messagesContainerRef, provisionalKeyRef, stopReadyRef,
    liveBlobUrlsRef, shouldAutoScroll, setShouldAutoScroll, forceRender,
    isFocused, setIsFocused, stopReady, setStopReady,
    micHovered, setMicHovered, sendHovered, setSendHovered, sendActive, setSendActive,
    pendingAttachments, setPendingAttachments, attachError, setAttachError,
    dropActive, setDropActive,
  }
}

interface StartingPickArgs {
  conversations: ConversationSummary[]
  listedHere: boolean
  projectId: number | null
  workspaceId?: number | null
  selectedModel: string
  conversationId: string | null
  pickModel: (model: string) => void
}

/** Nothing kept for a scope (the desktop app's address changes each launch, which empties
 *  browser storage): it starts on the model the person last used there. Once per scope, and
 *  only from a list that is this scope's (`listedHere`: the pane outlives a scope switch and
 *  holds the last one's list until the new one lands). A conversation already open keeps its
 *  own model: the scope's new chats start on this one. */
function useStartingPick({ conversations, listedHere, projectId, workspaceId = null, selectedModel, conversationId, pickModel }: StartingPickArgs) {
  const started = useRef(new Set<string>())
  useEffect(() => {
    const here = pickScope(projectId, workspaceId)
    if (started.current.has(here) || !listedHere) return
    const last = lastUsed(conversations, projectId)
    if (last === null) return
    started.current.add(here)
    if (!last || keptPick(here) !== null) return
    if (!selectedModel && !conversationId) pickModel(last)
    else writePick(here, last)
  }, [conversations, listedHere, projectId, workspaceId, selectedModel, conversationId, pickModel])
}

type ChatState = ReturnType<typeof useChatState>

export { useChatState, useStartingPick }
export type { ChatState }
