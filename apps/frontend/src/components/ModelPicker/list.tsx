// The popover's LEFT pane: search + the provider-grouped listbox.
//
// A plain FUNCTION returning the very tree the single-file version built inline —
// NOT a component — so React reconciles it exactly as before and no new boundary
// appears between the picker and its rows. The body below is the pre-split code,
// unchanged, indentation included.

import { Fragment } from 'react'
import { Badge, Box, Flex, Input, Text, VStack } from '@varic/ui'
import { Search } from '@varic/ui/icons'
import { CONNECT_AN_AI, INHERIT_KEY, PROVIDER_DOTS, effortLabel, modelKey, presetKey, providerLabel } from './catalog'
import { ModelRow, ProviderDot } from './rows'
import type { PickerView } from './viewArgs'
import { TYPED_KEY, TYPED_ROW, splitTyped, typedLabel } from './typedId'
import { serverId } from './shortName'

function renderLeftPane({
  searchRef, query, setQuery, models, inherit, onSearchKeyDown, open, listboxId,
  effectiveHighlight, rowDomId, ariaLabel, inheritVisible, inherited, setHighlightKey,
  onChange, inheritName, inheritProvider, groups, value, blockedReason, effort, thinkingOn,
  pick, rowKeys, loading, unconnected, inheritBlock, presets, visiblePresets, selectedPreset, selected,
  typedChoices, typedSelected, activateRow, gateway,
}: PickerView) {
  return (
          <Flex
            // FIXED width: hovering a model with a long detail must never move this column.
            direction="column" flex="0 0 260px" w="260px" minW="0" minH="0" p="6px"
            borderRightWidth="1px" borderColor="border.default"
            css={{
              '@media (max-width: 503px)': {
                flexBasis: 'auto',
                width: '100%',
                maxHeight: '200px',
                borderRightWidth: 0,
                borderBottomWidth: '1px',
              },
            }}
          >
            <Box position="relative" m="2px 2px 6px">
              <Box
                position="absolute" left="8px" top="50%" transform="translateY(-50%)"
                color="fg.muted" pointerEvents="none" display="inline-flex"
              >
                <Search size={14} />
              </Box>
              <Input
                ref={searchRef}
                size="sm"
                pl="28px"
                placeholder="Search models"
                value={query}
                onChange={e => {
                  const nq = e.target.value
                  setQuery(nq)
                  // Filtering resets the highlight to the FIRST visible row —
                  // computed against the NEW query, not the state one renders by.
                  const nql = nq.trim().toLowerCase()
                  const inhVis = !!inherit && (!nql || inherit.label.toLowerCase().includes(nql))
                  const firstModel = models.find(m =>
                    !nql || m.name.toLowerCase().includes(nql) ||
                    providerLabel(m.provider).toLowerCase().includes(nql))
                  const firstPreset = presets.find(p => !nql || p.label.toLowerCase().includes(nql))
                  setHighlightKey(inhVis ? INHERIT_KEY : firstPreset ? presetKey(firstPreset.value)
                    : firstModel ? modelKey(firstModel.id) : null)
                }}
                onKeyDown={onSearchKeyDown}
                role="combobox"
                aria-expanded={open}
                aria-controls={listboxId}
                aria-activedescendant={effectiveHighlight ? rowDomId(effectiveHighlight) : undefined}
                aria-label="Search models"
              />
            </Box>
            <Box
              id={listboxId}
              role="listbox"
              aria-label={ariaLabel ?? 'Models'}
              overflowY="auto"
              flex="1"
              minH="0"
              // Without a stable gutter, filtering the list from scrolling to
              // non-scrolling adds/removes a ~15px classic scrollbar on
              // Windows/Linux and shoves the right pane sideways — the same
              // class of bug as the vertical jump.
              scrollbarGutter="stable"
            >
              {loading ? (
                <Text textStyle="caption" color="fg.muted" px="10px" py="12px">Loading models…</Text>
              ) : (
                <VStack align="stretch" gap="2px">
                  {unconnected && (
                    <Text textStyle="caption" color="fg.default" px="10px" pt="8px" pb="4px" lineHeight="1.5">
                      {CONNECT_AN_AI}
                    </Text>
                  )}
                  {inheritVisible && (
                    <ModelRow
                      id={rowDomId(INHERIT_KEY)}
                      selected={inherited}
                      highlighted={effectiveHighlight === INHERIT_KEY}
                      // Nothing connected, or what it resolves to cannot answer here: the
                      // send would be refused, so the row is not offered.
                      disabled={!!inheritBlock}
                      title={inheritBlock?.reason}
                      onHover={() => setHighlightKey(INHERIT_KEY)}
                      onPick={() => { if (!inheritBlock) onChange({ model: inherit!.value }) }}
                    >
                      <Flex align="center" gap="10px" w="100%">
                        <Text textStyle="bodySmall" fontWeight="600" truncate>{inherit!.label}</Text>
                        {inherited && (
                          <Text as="span" textStyle="caption" color="accent.solid" ml="auto">✓</Text>
                        )}
                      </Flex>
                      {/* Line 2 names what the row resolves to. The 6px dot + 10px
                          gap are not decoration: they land this model name at the
                          same x as every model name in the groups below. Line 1
                          gets NO dot — a mode is not a vendor. Omitted entirely
                          when unresolved: no "Unknown", no skeleton. */}
                      {inheritName && (
                        <Flex align="center" gap="10px" mt="3px">
                          <ProviderDot
                            color={PROVIDER_DOTS[inheritProvider ?? ''] ?? 'fg.muted'}
                            size="6px"
                            radius="2px"
                          />
                          <Text textStyle="caption" color="fg.muted" truncate>{inheritName}</Text>
                        </Flex>
                      )}
                    </ModelRow>
                  )}
                  {visiblePresets.map(p => {
                    const key = presetKey(p.value)
                    const isSel = selectedPreset?.value === p.value
                    return (
                      <ModelRow
                        key={key}
                        id={rowDomId(key)}
                        selected={isSel}
                        highlighted={effectiveHighlight === key}
                        onHover={() => setHighlightKey(key)}
                        onPick={() => onChange({ model: p.value })}
                      >
                        <Flex align="center" gap="10px" w="100%">
                          <Text textStyle="bodySmall" fontWeight="600" truncate>{p.label}</Text>
                          {isSel && (
                            <Text as="span" textStyle="caption" color="accent.solid" ml="auto">✓</Text>
                          )}
                        </Flex>
                      </ModelRow>
                    )
                  })}
                  {/* What is connected first -- a usable gateway's row with it -- then the rest. */}
                  {[true, false].map(on => (
                    <Fragment key={String(on)}>
                  {groups.filter(g => g.connected === on).map(g => (
                    <Box key={g.key}>
                      <Text textStyle="label" color="fg.muted" px="10px" pt="10px" pb="4px">
                        {providerLabel(g.provider)}{g.label ? ` · ${g.label}` : ''}
                      </Text>
                      <VStack align="stretch" gap="2px">
                        {g.rows.map(m => {
                          const key = modelKey(m)
                          const isSel = !inherited && !selectedPreset && m === selected
                          const blocked = blockedReason(m)
                          const chips = isSel
                            ? [...(effort ? [effortLabel(effort)] : []), ...(thinkingOn ? ['Thinking'] : [])]
                            : []
                          return (
                            <ModelRow
                              key={key}
                              id={rowDomId(key)}
                              selected={isSel}
                              highlighted={effectiveHighlight === key}
                              disabled={!!blocked}
                              title={blocked ?? undefined}
                              onHover={() => setHighlightKey(key)}
                              onPick={() => { if (!blocked) pick(m) }}
                            >
                              <Flex align="center" gap="10px" w="100%" minW="0">
                                <ProviderDot color={PROVIDER_DOTS[m.provider] ?? 'fg.muted'} size="6px" radius="2px" />
                                <Text textStyle="bodySmall" fontWeight="600" truncate title={serverId(m.id) ?? m.name}>{m.name}</Text>
                                {isSel && (
                                  <Text as="span" textStyle="caption" color="accent.solid" ml="auto">✓</Text>
                                )}
                              </Flex>
                              {chips.length > 0 && (
                                <Flex gap="4px" mt="3px" ml="16px" wrap="wrap">
                                  {chips.map(c => (
                                    <Badge
                                      key={c}
                                      tone="neutral"
                                      variant="outline"
                                      shape="pill"
                                      size="sm"
                                      borderColor="border.default"
                                    >
                                      {c}
                                    </Badge>
                                  ))}
                                </Flex>
                              )}
                            </ModelRow>
                          )
                        })}
                      </VStack>
                    </Box>
                  ))}
                  {gateway.rows.filter(r => (r.state === 'ok') === on).map(r => {
                    // One row a gateway, never a list: its pane takes the model. A second line
                    // names the model held on it; a gateway that cannot run says why, quietly.
                    const ok = r.state === 'ok'
                    return (
                      <ModelRow
                        key={r.key}
                        id={rowDomId(r.key)}
                        selected={r.selected}
                        highlighted={effectiveHighlight === r.key}
                        onHover={() => setHighlightKey(r.key)}
                        onPick={() => activateRow(r.key)}
                      >
                        <Flex align="center" gap="10px" w="100%" minW="0">
                          <Box opacity={ok ? 1 : 0.5} display="inline-flex">
                            <ProviderDot color={PROVIDER_DOTS[r.provider] ?? 'fg.muted'} size="6px" radius="2px" />
                          </Box>
                          <Text textStyle="bodySmall" fontWeight="600" truncate
                            color={r.state === 'bad' ? 'danger.solid' : ok ? undefined : 'fg.muted'}>
                            {r.reason ? `${r.text} · ${r.reason}` : r.text}
                          </Text>
                          <Text as="span" textStyle="caption" color={r.selected ? 'accent.solid' : 'fg.muted'} ml="auto" aria-hidden={!r.selected}>
                            {r.selected ? '✓' : '›'}
                          </Text>
                        </Flex>
                        {r.selected && (
                          <Text textStyle="caption" color="fg.muted" fontFamily="mono" mt="3px" ml="16px" truncate title={gateway.selectedId}>
                            {gateway.selectedId}
                          </Text>
                        )}
                      </ModelRow>
                    )
                  })}
                    </Fragment>
                  ))}
                  {typedChoices.length > 0 && (
                    <ModelRow
                      id={rowDomId(TYPED_KEY)}
                      selected={typedSelected}
                      highlighted={effectiveHighlight === TYPED_KEY}
                      onHover={() => setHighlightKey(TYPED_KEY)}
                      onPick={() => activateRow(TYPED_KEY)}
                    >
                      <Flex align="center" gap="10px" w="100%">
                        <Text textStyle="bodySmall" fontWeight="600" color="fg.muted" truncate>{TYPED_ROW}</Text>
                        {typedSelected && (
                          <Text as="span" textStyle="caption" color="accent.solid" ml="auto">✓</Text>
                        )}
                      </Flex>
                      {typedSelected && (
                        <Text textStyle="caption" color="fg.muted" fontFamily="mono" mt="3px" truncate>{typedLabel(splitTyped(value.model)?.id ?? value.model)}</Text>
                      )}
                    </ModelRow>
                  )}
                  {rowKeys.filter(k => k !== TYPED_KEY).length === 0 && (
                    <Text textStyle="caption" color="fg.muted" px="10px" py="12px">
                      No models match &quot;{query}&quot;.
                    </Text>
                  )}
                </VStack>
              )}
            </Box>
          </Flex>
  )
}

export { renderLeftPane }
