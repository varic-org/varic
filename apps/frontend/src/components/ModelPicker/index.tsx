// The one model picker, used by chat, project settings and the harness editor.
// Two-pane redesign approved 2026-08-10 (designer spec, scratchpad modelpicker-spec.md):
//   closed  →  ● Opus 4.8 (high, thinking) ▾   one line, model name carries it
//   open    →  search + grouped model list | detail pane for the HIGHLIGHTED model
//              (the ReasoningDial + one readout, a Thinking row, blocked/no-
//              controls prose) in a FIXED 400px shell
// Rules that are NOT cosmetic:
//   - the shell height is fixed. It used to grow with the ladder, which re-ran
//     the popover's flip on every state change and moved it under the cursor.
//   - effort is never unset: a laddered model is always
//     armed at value.effort or its own catalog default, so there is no "Not set"
//     copy, no Clear, and the send always carries a level. armedEffort() is the
//     one derivation, shared with the chat send-gate.
//   - the left list groups by PROVIDER, never runtimes. Which CLI executes a
//     model is derived and never shown — it is our plumbing, not the user's.
//   - the dial renders only when the model declares reasoning_levels —
//     the ladder its runtime flag actually accepts (FB-19). A model without one
//     gets one line of prose in the right pane, not a dead control; a surface
//     with no way to deliver effort at all passes hideThinking.
//   - the Thinking toggle renders only when the SURFACE opts in (thinkingToggle,
//     chat's Agent-SDK seam) AND the model carries the 'thinking-toggle'
//     capability — both halves of the honest contract.
//   - an unconnected provider stays VISIBLE and disabled with the reason in the
//     right pane, so people discover GPT exists; hiding it would be the easy
//     wrong answer.
// Built on the @varic/ui Popover (NOT Menu): the menu machine owns the keyboard
// inside role="menu", so it cannot host the search input.
// Split 2026-08-22: the catalog derivations, the prop shapes, the two row leaves and
// the two panes are siblings in this directory; what stays here is the state, the
// handlers and the popover shell that composes them.
import { useId, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Button, Flex, Popover, PopoverContent, PopoverTrigger, Text } from '@varic/ui'
import type { CatalogModel } from './../modelCatalog'
import { sourceKey } from '../../utils/keyLookup'
import {
  INHERIT_KEY, PROVIDER_DOTS, armedEffort, blockedBy, connectionsLoading, contextLabel,
  defaultModel, effortLabel, hasThinkingToggle, ladderFor, modelKey, neutralOrder, nothingConnected, presetKey,
  pickedEffort, providerLabel, rowFor, sendBlock, shadowed, OTHER_SERVER_RUNS,
} from './catalog'
import type { Effort } from './catalog'
import type { ModelPickerProps, PickerPreset } from './types'
import { ProviderDot } from './rows'
import { renderLeftPane } from './list'
import { renderRightPane } from './detail'
import type { PickerView } from './viewArgs'
import { withShortNames } from './shortName'
import { TYPED_KEY, isStale, splitTyped, staleLabel, typedLabel, typedProviders } from './typedId'

const NO_PRESETS: PickerPreset[] = []

export function ModelPicker({
  models: given, searchModels: searchGiven, value, onChange, connectedProviders, connect, disabled, size = 'md',
  runnableRuntimes, effortRuntimes, inherit, presets = NO_PRESETS, ariaLabel, hideThinking, thinkingToggle,
  providerSources,
}: ModelPickerProps) {
  // A server's ids read short ("Qwen3.6-35B"); the full id stays in the detail and the tooltip.
  const models = useMemo(() => withShortNames(given), [given])
  const searchModels = useMemo(() => searchGiven && withShortNames(searchGiven), [searchGiven])
  const baseId = useId()
  const listboxId = `${baseId}-listbox`
  const rowDomId = (key: string) => `${baseId}-row-${key}`
  const searchRef = useRef<HTMLInputElement>(null)
  const typedRef = useRef<HTMLInputElement>(null)

  const inherited = !!inherit && value.model === inherit.value
  const selectedPreset = inherited ? undefined : presets.find(p => p.value === value.model)
  // A model both servers list is two rows: the one that runs it is the one that passed Test
  // server (mine first when both did, as runs on this computer are -- `credresolve.server_for`).
  const selected = inherited || selectedPreset ? undefined : rowFor(models, value.model)
  // An id no row holds, once the rows are in: one the person typed ("Use a model ID…").
  const unheld = !inherited && !selectedPreset && !selected && !!value.model && models.length > 0
    && !(searchModels ?? []).some(m => m.id === value.model)
  // ...unless it was saved from a row since gone: then it is no longer available, not typed.
  const stale = unheld && isStale(value.model, value.provider)
  const typedSelected = unheld && !stale
  // Whose it is and the vendor's own id: from the stored `<provider>/<id>`, or a caller's pair.
  const typed = typedSelected ? (splitTyped(value.model) ?? { provider: value.provider ?? '', id: value.model }) : null
  // What the inherit row resolves to, IF the caller named it and the catalog has
  // the row. A resolved id missing from the catalog (retired row, catalog still
  // loading) leaves this undefined on purpose — every surface then falls back to
  // the plain label, because a raw model id in the composer is worse than the
  // generic word it replaced.
  const inheritModel = inherit?.resolvedModelId
    ? models.find(m => m.id === inherit.resolvedModelId)
    : undefined
  const inheritName = inheritModel?.name
  // `Haiku 4.5 · Anthropic · 200k context`, or the bare id when the catalog has
  // no row for it, or nothing at all when the caller named nothing.
  const inheritDetailMeta = inheritModel
    ? [inheritModel.name, providerLabel(inheritModel.provider), contextLabel(inheritModel.context_window)]
        .filter(Boolean).join(' · ')
    : inherit?.resolvedModelId
  // The armed model may not be in the catalog (a static fallback list, a BYO id,
  // or a row retired since it was stored). Show the id rather than "Choose a
  // model" — claiming nothing is selected while a model is being SENT is a lie.
  const selectedLabel = inherited
    ? (inheritName ?? inherit!.label)
    : typed ? typedLabel(typed.id)
    : stale ? staleLabel(value.model)
    : (selectedPreset?.label ?? selected?.name ?? value.model)

  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [highlightKey, setHighlightKey] = useState<string | null>(null)
  // Where to land on the reopen. Set only by the connect round trip, and consumed
  // by the open handler in place of its usual "reopen on the selected row" rule.
  const reopenOn = useRef<string | null>(null)

  // Why a model can't be picked, and the ladder it may be armed on here — both answered in
  // the catalog leaf, where a test can run them.
  const isConnected = (p: string) =>
    p === 'endpoint' || !connectedProviders || connectedProviders.includes(p)
  // Whose key or server pays for a row: per server for My model (the team's or mine), else per provider.
  const sourceOf = (m: CatalogModel) => providerSources?.[sourceKey(m)] ?? providerSources?.[m.provider]
  const blockedReason = (m: CatalogModel): string | null =>
    sourceOf(m)?.blocked ?? blockedBy(m, { connectedProviders, runnableRuntimes })
    ?? (shadowed(models, m) ? OTHER_SERVER_RUNS : null)
  const ladderOf = (m: CatalogModel | undefined) => ladderFor(m, { hideThinking, effortRuntimes })
  // Asked, not answered yet: the list waits rather than flash rows it may have to disable.
  const loading = models.length === 0 || connectionsLoading(connectedProviders)
  const unconnected = nothingConnected(models, connectedProviders)
  // Nothing armed: a placeholder, never an empty pill. With nothing connected, its click connects one.
  const placeholder = !inherited && !selectedLabel ? (unconnected ? 'Connect an AI provider' : 'Choose a model') : null
  const connectFirst = !!placeholder && unconnected && !!connect
  // The vendors a typed id may name: usable here, never the user's own server (D2).
  const typedChoices = useMemo(() => (loading ? [] : typedProviders(searchModels ?? models,
    p => isConnected(p) && !providerSources?.[p]?.blocked)), [loading, models, searchModels, connectedProviders, providerSources])
  // Why the inherit row cannot be sent on (nothing connected, or what it resolves to cannot
  // answer here) — the same answer the composer gates its Send on.
  const inheritBlock = inherit ? sendBlock(
    { model: '', defaultModel: inherit.resolvedModelId, noAI: inherit.noAI }, models, { connectedProviders, runnableRuntimes },
  ) : null
  // The level each model was last armed at in this picker, by id — see `pickedEffort`.
  const remembered = useRef<Record<string, Effort | undefined>>({})

  // Search: plain case-insensitive substring over name + provider label, no fuzz.
  const q = query.trim().toLowerCase()
  // With key groups, the person's own keys come before the team's (a stable sort).
  const teamLast = (m: CatalogModel) => (sourceOf(m)?.label.endsWith('(through Varic)') ? 1 : 0)
  const visibleModels = useMemo(() => neutralOrder(
    q ? (searchModels ?? models).filter(m =>
      m.name.toLowerCase().includes(q) || providerLabel(m.provider).toLowerCase().includes(q))
      : models,
    connectedProviders,
  ).slice().sort((a, b) => teamLast(a) - teamLast(b)), [models, searchModels, q, connectedProviders, providerSources])
  const inheritVisible = !!inherit && (!q || inherit.label.toLowerCase().includes(q))
  const visiblePresets = useMemo(() => (
    q ? presets.filter(p => p.label.toLowerCase().includes(q)) : presets
  ), [presets, q])
  const groups = useMemo(() => {
    // One group per provider -- and per server for My model, so the team's and mine each say whose.
    const out: { provider: string; key: string; label?: string; rows: CatalogModel[] }[] = []
    for (const m of visibleModels) {
      const last = out[out.length - 1]
      const key = sourceKey(m) ?? m.provider
      if (last && last.key === key) last.rows.push(m)
      else out.push({ provider: m.provider, key, label: sourceOf(m)?.label, rows: [m] })
    }
    return out
  }, [visibleModels])
  const rowKeys = useMemo(() => [
    ...(inheritVisible ? [INHERIT_KEY] : []),
    ...visiblePresets.map(p => presetKey(p.value)),
    ...visibleModels.map(m => modelKey(m)),
    ...(typedChoices.length ? [TYPED_KEY] : []),
  ], [inheritVisible, visiblePresets, visibleModels, typedChoices])

  // The right pane previews the HIGHLIGHTED row (hover/keyboard), falling back
  // to the selected row, then the first visible row.
  const effectiveHighlight =
    highlightKey && rowKeys.includes(highlightKey) ? highlightKey
      : inherited && inheritVisible ? INHERIT_KEY
        : selectedPreset && rowKeys.includes(presetKey(selectedPreset.value)) ? presetKey(selectedPreset.value)
        : selected && rowKeys.includes(modelKey(selected)) ? modelKey(selected)
          : typedSelected && rowKeys.includes(TYPED_KEY) ? TYPED_KEY
          : rowKeys[0] ?? null
  const detailModel = effectiveHighlight && effectiveHighlight !== INHERIT_KEY
    ? visibleModels.find(m => modelKey(m) === effectiveHighlight)
    : undefined
  const detailPreset = visiblePresets.find(p => presetKey(p.value) === effectiveHighlight)

  // The SELECTED model's OWN ladder decides chips + trigger suffix. A laddered
  // model is ALWAYS armed: value.effort when it is on the ladder, else the model's
  // catalog default. Only a ladder-less model — or a surface that can deliver no
  // effort at all — reads as unarmed.
  const levels = ladderOf(selected)
  const effort: Effort | undefined = armedEffort(selected, levels, value.effort)
  if (selected) remembered.current[selected.id] = effort
  // What picking `m` would arm it at: its own remembered level, else its own default.
  const effortFor = (m: CatalogModel) => pickedEffort(m, ladderOf(m), remembered.current)
  // Thinking armed = surface opted in AND the selected model has the seam AND on.
  const thinkingOn = !!thinkingToggle && !hideThinking && !!value.thinking && hasThinkingToggle(selected)

  const scrollRowIntoView = (key: string) => {
    // The content is portaled; wait one frame so the row exists before scrolling.
    requestAnimationFrame(() => {
      document.getElementById(rowDomId(key))?.scrollIntoView({ block: 'nearest' })
    })
  }

  // A pick arms the model at ITS level (`effortFor`), never the previous model's. Thinking
  // carries only where the surface + new model both support it.
  const pick = (m: CatalogModel) => {
    const armed = effortFor(m)
    const carriedThinking = !!thinkingToggle && !hideThinking && !!value.thinking && hasThinkingToggle(m)
    onChange({
      model: m.id,
      ...(armed ? { effort: armed } : {}),
      ...(carriedThinking ? { thinking: true } : {}),
    })
  }

  // A dial notch: on a non-selected model selects it AND arms the level in one
  // onChange. There is no un-arm — re-arming the armed level is a no-op the dial
  // never even fires.
  const armEffort = (m: CatalogModel, level: string) => {
    const keepThinking = !!thinkingToggle && !hideThinking && !!value.thinking && hasThinkingToggle(m)
    remembered.current[m.id] = level
    onChange({
      model: m.id,
      effort: level,
      ...(keepThinking ? { thinking: true } : {}),
    })
  }

  // Thinking card: toggles, selecting the model first if it wasn't (carrying
  // effort by the same rule as pick()).
  const toggleThinking = (m: CatalogModel) => {
    const isSel = m === selected
    const keptEffort = isSel ? effort : effortFor(m)
    const nowOn = isSel ? !thinkingOn : true
    onChange({
      model: m.id,
      ...(keptEffort ? { effort: keptEffort } : {}),
      ...(nowOn ? { thinking: true } : {}),
    })
  }

  const activateRow = (key: string | null) => {
    if (!key) return
    if (key === TYPED_KEY) {
      setHighlightKey(TYPED_KEY)
      requestAnimationFrame(() => typedRef.current?.focus())
      return
    }
    if (key === INHERIT_KEY) {
      if (!inheritBlock) onChange({ model: inherit!.value })
      return
    }
    const p = visiblePresets.find(x => presetKey(x.value) === key)
    if (p) { onChange({ model: p.value }); return }
    const m = visibleModels.find(x => modelKey(x) === key)
    if (m && !blockedReason(m)) pick(m)
  }

  const onSearchKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (!rowKeys.length) return
      const idx = effectiveHighlight ? rowKeys.indexOf(effectiveHighlight) : -1
      const next = e.key === 'ArrowDown'
        ? Math.min(idx + 1, rowKeys.length - 1)
        : Math.max(idx - 1, 0)
      setHighlightKey(rowKeys[next])
      scrollRowIntoView(rowKeys[next])
    } else if (e.key === 'Enter') {
      e.preventDefault()
      activateRow(effectiveHighlight)
    }
  }

  // Why the detail provider can't be connected from here, or null when it can.
  // No flow wired at all is itself a reason — never a reason to draw a button.
  const connectBlockedFor = (provider: string) =>
    connect ? connect.canConnect(provider) : 'Add it in Settings → AI providers.'

  const runConnect = (provider: string) => {
    if (!connect) return
    setOpen(false)
    // ONE TICK LATER, not in this one. The connect dialog opened while this popover was
    // still closing was dismissed by that same close (its `onOpenChange(false)` fired at
    // once), so Connect closed the menu and showed nothing.
    window.setTimeout(() => connect.connect(provider).then(ok => {
      // Only on a CONFIRMED connection — the flow re-reads credential status before
      // it answers, so reopening here can't land on a still-unconnected provider.
      if (!ok) return
      reopenOn.current = provider
      setOpen(true)
    }), 0)
  }
  // Nothing connected: every AI in one dialog. The picker stays closed after it — the
  // default it was blocked on is the thing that now answers.
  const runConnectAny = () => {
    if (!connect) return
    setOpen(false)
    window.setTimeout(() => { void connect.connectAny() }, 0)
  }

  // Composed detail title: name + armed effort label + "Thinking" — armed
  // things only, so a previewed (non-selected) model shows its name alone.
  const detailTitle = effectiveHighlight === INHERIT_KEY
    ? inherit!.label
    : detailPreset ? detailPreset.label
    : detailModel
      ? [
          detailModel.name,
          ...(detailModel === selected && effort ? [effortLabel(effort)] : []),
          ...(detailModel === selected && thinkingOn ? ['Thinking'] : []),
        ].join(' ')
      : ''

  // The trigger reads `● Haiku 4.5 (Project default) ▾`: the MODEL NAME carries
  // the line and the mode rides the same muted parenthetical that already holds
  // `(high, thinking)`. No new markup, and truncation degrades the right way —
  // the parenthetical clips first, the name survives (which takes an explicit
  // shrink weight below; `truncate` alone shrinks both halves together).
  // Unresolved ⇒ empty, which is today's inherit trigger exactly.
  const suffixBits = inherited
    ? (inheritName ? [inherit!.label] : [])
    : [...(effort ? [effort] : []), ...(thinkingOn ? ['thinking'] : [])]

  // Whose dot the trigger paints. An unresolved inherit row has no vendor, so it
  // falls through to fg.muted — the same neutral dot it draws today.
  const triggerProvider = inherited ? (inheritModel?.provider ?? '')
    : (selected?.provider ?? typed?.provider ?? '')

  // One bag for both panes: they read the same highlighted row, and threading two
  // near-identical argument lists is how the two would start disagreeing about it.
  const view: PickerView = {
    models, value, onChange, inherit, ariaLabel, hideThinking, thinkingToggle, providerSources,
    baseId, listboxId, rowDomId, searchRef, open, query, setQuery, setHighlightKey,
    onSearchKeyDown, inherited, inheritModel, inheritName, inheritDetailMeta,
    inheritVisible, visiblePresets, presets, selectedPreset, selected, detailPreset, groups, rowKeys, effectiveHighlight, detailModel, detailTitle,
    effort, thinkingOn, blockedReason, isConnected, connectBlockedFor, runConnect,
    pick, armEffort, toggleThinking, ladderOf, effortFor, loading, unconnected,
    inheritBlock, runConnectAny, canConnect: !!connect, typedChoices, typedSelected, typedRef, activateRow,
    stale: stale && !highlightKey,
  }

  return (
    <Popover
      open={open}
      positioning={{ placement: 'bottom-start', flip: true, gutter: 6 }}
      initialFocusEl={() => searchRef.current}
      onOpenChange={(d: { open: boolean }) => {
        if (d.open && connectFirst) { runConnectAny(); return }
        setOpen(d.open)
        if (d.open) {
          setQuery('')
          // Land on the row you are actually using — unless you just connected
          // a provider, in which case its default model is the thing you chose.
          const landing = reopenOn.current
            ? modelKey(defaultModel(models, [reopenOn.current]) ?? '')
            : inherited ? INHERIT_KEY : selectedPreset ? presetKey(selectedPreset.value)
              : selected ? modelKey(selected) : typedSelected ? TYPED_KEY : null
          reopenOn.current = null
          setHighlightKey(landing)
          if (landing) scrollRowIntoView(landing)
        }
      }}
    >
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size={size}
          bg="bg.subtle"
          maxW="100%"
          disabled={disabled}
          aria-label={
            `${ariaLabel ?? 'Model'}: ${placeholder ?? selectedLabel}` +
            (selected ? ` from ${providerLabel(selected.provider)}` : '') +
            (typed?.provider ? ` from ${providerLabel(typed.provider)}` : '') +
            (inherited && inheritModel
              ? ` from ${providerLabel(inheritModel.provider)}, ${inherit!.label.toLowerCase()}`
              : '') +
            (effort ? `, thinking ${effort}` : '') +
            (thinkingOn ? ', thinking on' : '')
          }
        >
          <Flex align="center" gap="7px" minW="0">
            {!placeholder && <ProviderDot color={stale ? 'warning.solid' : PROVIDER_DOTS[triggerProvider] ?? 'fg.muted'} size="6px" radius="2px" />}
            <Text as="span" textStyle="bodySmall" fontWeight={placeholder ? '500' : '600'} color={stale || placeholder ? 'fg.muted' : undefined} truncate>
              {placeholder ?? selectedLabel}
            </Text>
            {suffixBits.length > 0 && (
              // flexShrink is what makes "the parenthetical clips first" TRUE, and
              // it is not decoration. `truncate` sets overflow:hidden, which gives
              // BOTH siblings an automatic min-size of 0; with the default
              // flex-shrink:1 on each they then shrink in proportion and the model
              // NAME truncates too — the opposite of the intent. A large shrink
              // weight makes this half absorb effectively all the deficit until it
              // is fully clipped, and only then does the name give ground (it keeps
              // shrink:1 rather than 0 on purpose — 0 would push this and the ▾ out
              // of a button whose recipe sets no overflow:hidden).
              <Text as="span" textStyle="caption" color="fg.muted" truncate flexShrink={100}>
                ({suffixBits.join(', ')})
              </Text>
            )}
            <Text as="span" textStyle="caption" color="fg.muted">▾</Text>
          </Flex>
        </Button>
      </PopoverTrigger>

      {/* The shell height is FIXED, and that is the whole fix for "it jumps".
          flip/shift is computed once at open against the content box; with a
          content-driven height, arming a level or switching models re-measured
          the box, re-ran flip, and moved the popover under the cursor. 400px is
          the height already shipped — the complaint was the VARIANCE, not the
          number. The dial makes it cheap: its height does not grow with the
          ladder, so Sonnet (4 levels) and GPT-5.6 (6) draw identically.
          Nothing here may re-trigger positioning on state change. */}
      <PopoverContent
        w="560px"
        maxW="94vw"
        h="400px"
        maxH="calc(100dvh - 96px)"
        p="0"
        overflow="hidden"
        css={{ '@media (max-width: 503px)': { height: 'auto' } }}
      >
        <Flex
          align="stretch"
          h="100%"
          css={{ '@media (max-width: 503px)': { flexDirection: 'column' } }}
        >
          {/* left pane: search + grouped rows */}
          {renderLeftPane(view)}

          {/* right pane: configure the highlighted row. Top-aligned plain block
              flow — no centring, no height:100% child, no margin-top:auto on the
              Thinking row. It sits at the same y for every laddered model because
              the dial is height-invariant; leftover space at the bottom is bare
              surface, and the left pane's full-height border-right is what makes
              it read as room rather than as a truncated panel. overflowY is a
              safety valve; the designed content never scrolls. 272px = 6 notches
              x 32 + 32 padding + breathing room, below which they would touch. */}
          {renderRightPane(view)}
        </Flex>
      </PopoverContent>
    </Popover>
  )
}

// The module's public surface is unchanged: every call site's `from './ModelPicker'`
// now resolves to this directory, and the derivations it also imports come back out
// of the leaf they moved to.
export {
  EFFORT_COPY, armedEffort, connectedProvidersFrom, defaultEffort, defaultModel,
  NO_AI, ladderFor, pickFor, providerLabel, rowFor, sendBlock, supportsThinking, thinkingLevels, validPick,
} from './catalog'
export type { Connected, Effort, SendBlock } from './catalog'
export type { ModelPickerProps, ModelSelection, PickerPreset } from './types'
