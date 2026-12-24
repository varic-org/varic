// The picker's public prop shapes. Types only, and it reaches no further into the
// family than catalog.ts's Effort alias.
import type { ProviderConnect } from '../ConnectProvider'
import type { CatalogModel } from '../modelCatalog'
import type { Effort } from './catalog'

export interface ModelSelection {
  model: string
  effort?: Effort
  /** Extended-thinking toggle. Emitted only on surfaces that opted in
      (thinkingToggle); absent = not armed. */
  thinking?: boolean
  /** Whose model a TYPED id is ("Use a model ID…"): set only for an id the list does not hold,
      where the catalog cannot answer it. */
  provider?: string
}

export interface PickerPreset {
  value: string
  label: string
  /** One sentence for the detail pane body. */
  detail?: string
}

export interface ModelPickerProps {
  models: CatalogModel[]
  /** What search looks through when it is wider than the list shown (a curated `models`). */
  searchModels?: CatalogModel[]
  value: ModelSelection
  onChange: (value: ModelSelection) => void
  /** Providers the user has credentials for. Others render disabled, each with its reason
      and its Connect action — all of them when the list is empty. `null` = asked, not
      answered yet: the list waits. Omitted = this surface does not filter. */
  connectedProviders?: string[] | null
  /** Runtimes this surface can actually execute. A model whose runtime is not
      in the list renders disabled with the reason — so the UI never offers
      something the API will reject. Omit to allow every runtime. */
  runnableRuntimes?: string[]
  /** Runtimes whose turn APPLIES an effort on this surface (chat: the server's
      `chat_effort_runtimes`). A laddered model outside the list draws no dial and its
      pick carries no effort. Omit where every runtime applies it. */
  effortRuntimes?: string[]
  /** "Not a model" choices that name a TIER of the project's model rather than a model
      (workflow agent nodes' 'tier:cheap' and kin), listed above the first group. Picking one emits {model: preset.value}; the server resolves it to
      whatever vendor the project selected, so the row claims no vendor and is never gated
      on one here. */
  presets?: PickerPreset[]
  /** What this picker CONTROLS, for the trigger's + listbox's accessible name. */
  ariaLabel?: string
  /** The connect-a-provider flow (useConnectProvider). Two functions, not one
      callback, because the picker asks `canConnect` BEFORE it draws anything: a
      surface that cannot connect gets the reason in place of the button. */
  connect?: ProviderConnect
  disabled?: boolean
  /** Why it cannot be changed right now. The trigger stays focusable (aria-disabled, not
      disabled), never opens, and its tooltip -- on hover and on focus -- says this. */
  disabledReason?: string
  /** 'sm' trims padding for the chat composer (trigger only). */
  size?: 'sm' | 'md'
  /** This surface has NO way to deliver an effort to the model. ALL effort UI
      disappears (Reasoning cards, chips, suffix, Thinking toggle) and onChange
      never carries an effort — a control that persists nowhere must not render
      (FB-19). */
  hideThinking?: boolean
  /** This surface can deliver the extended-thinking toggle (chat's Agent SDK
      seam). Default false. The Options/Thinking card renders only when this AND
      the model's 'thinking-toggle' capability are both true. */
  thinkingToggle?: boolean
  /** Whose key pays for each provider's models (the desktop's "Just me" / "<ws> team (through
      Varic)"), drawn beside the vendor; `blocked` disables that vendor's rows with the reason.
      Rows of a paying group come first. Nothing is preselected by it. */
  providerSources?: Record<string, { label: string; blocked?: string }>
  /** This picker offers ONE provider's models (an agent's "Try another model", on the same
      login): no other provider's gateway row is drawn, and when it is itself a gateway -- which
      lists no models -- the picker is that one row and its pane. */
  onlyProvider?: string
  /** Where this picker is: a gateway's "Used before" is this scope's workspace's, and whose key
      pays is read for it. Without one a gateway still takes a typed model, with neither. */
  scope?: { projectId: number } | { workspaceId: number }
}
