// The parameter shape for the two view modules, list.tsx and detail.tsx.
//
// A types-only leaf: it imports types and nothing else from the family, so the pair
// that shares it cannot become circular. One bag rather than two argument lists,
// because the panes overlap heavily — the highlighted row drives both.

import type { KeyboardEvent, RefObject } from 'react'
import type { CatalogModel } from '../modelCatalog'
import type { Effort } from './catalog'
import type { ModelSelection, PickerPreset } from './types'
import type { GatewayData, GatewayRow } from './useGateway'

interface PickerView {
  models: CatalogModel[]
  value: ModelSelection
  onChange: (value: ModelSelection) => void
  ariaLabel?: string
  hideThinking?: boolean
  thinkingToggle?: boolean
  /** useId's prefix — the listbox id, every row's DOM id and the dial hang off it. */
  baseId: string
  listboxId: string
  rowDomId: (key: string) => string
  searchRef: RefObject<HTMLInputElement>
  open: boolean
  query: string
  setQuery: (q: string) => void
  setHighlightKey: (key: string | null) => void
  onSearchKeyDown: (e: KeyboardEvent) => void
  /** The preset rows the search leaves visible, the selected one, and the highlighted one. */
  visiblePresets: PickerPreset[]
  presets: PickerPreset[]
  selectedPreset: PickerPreset | undefined
  /** The model row that runs the value (of two a model both servers list, the one that passed). */
  selected: CatalogModel | undefined
  detailPreset: PickerPreset | undefined
  groups: { provider: string; key: string; label?: string; connected: boolean; rows: CatalogModel[] }[]
  providerSources?: Record<string, { label: string; blocked?: string }>
  rowKeys: string[]
  effectiveHighlight: string | null
  detailModel: CatalogModel | undefined
  detailTitle: string
  effort: Effort | undefined
  thinkingOn: boolean
  blockedReason: (m: CatalogModel) => string | null
  isConnected: (p: string) => boolean
  connectBlockedFor: (provider: string) => string | null
  runConnect: (provider: string) => void
  pick: (m: CatalogModel) => void
  armEffort: (m: CatalogModel, level: string) => void
  toggleThinking: (m: CatalogModel) => void
  /** The ladder a row may be armed on here ([] = no dial), and what picking it arms. */
  ladderOf: (m: CatalogModel | undefined) => string[]
  effortFor: (m: CatalogModel) => Effort | undefined
  /** The catalog or the project's connections have not answered yet. */
  loading: boolean
  /** The connections answered and no row's provider is connected. */
  unconnected: boolean
  /** The vendors a typed id may name here ([] = no "Use a model ID…" row). */
  typedChoices: string[]
  /** The value is a typed id: one no row holds. */
  typedSelected: boolean
  /** The value is a saved id no provider offers anymore, and no row is highlighted yet. */
  stale: boolean
  typedRef: RefObject<HTMLInputElement>
  /** Picks the highlighted row, or opens the typed-id field. */
  activateRow: (key: string | null) => void
  /** The gateways' rows (one each), what each pane reads, and its pick. */
  gateway: {
    rows: GatewayRow[]
    data: (provider: string) => GatewayData
    load: (provider: string) => void
    text: string
    setText: (text: string) => void
    inputRef: RefObject<HTMLInputElement>
    /** The gateway's own id of the model held now, '' when the value is on none. */
    selectedId: string
    pick: (provider: string, id: string) => void
  }
}

export type { PickerView }
