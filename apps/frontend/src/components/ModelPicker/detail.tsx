// The popover's RIGHT pane: what the HIGHLIGHTED row offers — the ReasoningDial and
// its one readout, the Thinking row, or the prose that stands in for a control the
// row cannot honestly draw.
//
// Two plain FUNCTIONS, not components, so React reconciles the tree exactly as the
// single-file version did. The bodies below are the pre-split code, unchanged,
// indentation included.

import type { ReactNode } from 'react'
import { Box, Button, Flex, Switch, Text, VStack } from '@varic/ui'
import { ReasoningDial } from '../ReasoningDial'
import {
  EFFORT_COPY, PROVIDER_DOTS, contextLabel, effortDesc,
  effortLabel, hasThinkingAlways, hasThinkingToggle, providerLabel, shortEffortLabel,
  thinkingLevels,
} from './catalog'
import { ProviderDot } from './rows'
import type { PickerView } from './viewArgs'
import { STALE_DETAIL, TYPED_KEY, typedModelId } from './typedId'
import { TypedIdPane } from './TypedIdPane'
import { GatewayPane } from './GatewayPane'
import { serverId } from './shortName'

  // ── Right pane content for the highlighted row ─────────────────────────────
function renderDetailBody({
  hideThinking, detailModel, blockedReason,
  thinkingToggle, isConnected, connectBlockedFor, runConnect, baseId, effort,
  armEffort, thinkingOn, toggleThinking, ladderOf, effortFor, detailPreset, selected,
}: PickerView): ReactNode {
  let detailBody: ReactNode = null
  if (detailPreset) {
    detailBody = detailPreset.detail && (
      <Text textStyle="bodySmall" color="fg.default" mt="16px" lineHeight="1.5">
        {detailPreset.detail}
      </Text>
    )
  } else if (detailModel) {
    const m = detailModel
    const blocked = blockedReason(m)
    const mLevels = ladderOf(m)
    // The model has a ladder and this surface applies none of it for this row's runtime.
    const unapplied = !hideThinking && mLevels.length === 0 && thinkingLevels(m).length > 0
    const isSel = m === selected
    const showToggle = !hideThinking && !!thinkingToggle && hasThinkingToggle(m)
    const showAlways = !hideThinking && !!thinkingToggle && !showToggle && hasThinkingAlways(m)
    if (blocked) {
      // A Connect button only where pressing it actually starts something.
      // Where it can't, the reason takes its place — a Connect that does
      // nothing teaches people we're broken.
      const connectReason = !isConnected(m.provider) ? connectBlockedFor(m.provider) : null
      detailBody = (
        <VStack align="stretch" gap="10px" mt="16px">
          <Text textStyle="bodySmall" color="fg.default">{blocked}.</Text>
          {!isConnected(m.provider) && (
            connectReason ? (
              <Text textStyle="caption" color="fg.muted">{connectReason}</Text>
            ) : (
              <Button
                variant="outline"
                size="sm"
                alignSelf="start"
                onClick={() => runConnect(m.provider)}
              >
                Connect {providerLabel(m.provider)}
              </Button>
            )
          )}
        </VStack>
      )
    } else if (hideThinking) {
      detailBody = (
        <Text textStyle="caption" color="fg.muted" mt="16px">
          {mLevels.length > 0
            ? `${m.name}’s reasoning level isn’t set here.`
            : `${m.name} has no reasoning controls.`}
        </Text>
      )
    } else if (mLevels.length === 0 && !showToggle && !showAlways) {
      detailBody = (
        <Text textStyle="caption" color="fg.muted" mt="16px">
          {unapplied
            ? `${m.name}’s reasoning level can’t be set here yet — it answers without extended reasoning.`
            : `${m.name} has no reasoning controls.`}
        </Text>
      )
    } else {
      // A laddered model is ALWAYS armed. A previewed (non-selected) row shows exactly what
      // picking it would give you — the level set for it earlier, else its own default —
      // which is the whole point of the preview pane.
      const armed = isSel ? effort : effortFor(m)
      const desc = armed ? EFFORT_COPY[armed]?.desc : undefined
      const marker = armed && m.default_reasoning_level === armed
        ? `(${providerLabel(m.provider)} default)` : ''
      const readout = armed
        ? [effortLabel(armed), desc].filter(Boolean).join(' — ') + (marker ? ` ${marker}` : '')
        : ''
      detailBody = (
        <>
          {armed && (
            <>
              <Flex align="center" justify="space-between" mt="20px" mb="8px" minH="20px">
                <Text textStyle="label" color="fg.muted">Reasoning</Text>
              </Flex>
              <ReasoningDial
                id={`${baseId}-dial`}
                levels={mLevels}
                value={armed}
                onChange={next => armEffort(m, next)}
                labelFor={effortLabel}
                shortLabelFor={shortEffortLabel}
                describeFor={level => effortDesc(level, m) ?? effortLabel(level)}
              />
              {/* ONE readout for the whole ladder, at a FIXED 36px (two caption
                  lines). A minH here would move the Thinking row every time the
                  copy changed length — the same jump bug, one level down. The
                  title attribute is the safety net if a locale ever needs three. */}
              <Box mt="12px" h="36px" overflow="hidden" title={readout} aria-live="polite" aria-atomic="true">
                <Text textStyle="caption" color="fg.default">
                  <Text as="span" fontWeight="600">{effortLabel(armed)}</Text>
                  {desc ? ` — ${desc}` : ''}
                  {marker && <Text as="span" color="fg.muted">{` ${marker}`}</Text>}
                </Text>
              </Box>
            </>
          )}
          {showToggle && (
            <Box mt="20px" pt="16px" borderTopWidth="1px" borderColor="border.default">
              {/* The Switch root IS the label, so the description toggles too. */}
              <Switch checked={isSel && thinkingOn} onChange={() => toggleThinking(m)}>
                <Text textStyle="bodySmall" fontWeight="600" color="fg.default">Thinking</Text>
                <Text textStyle="caption" color="fg.muted">Extended thinking on this chat</Text>
              </Switch>
            </Box>
          )}
          {showAlways && (
            // Deliberately NOT a checked-disabled switch: a disabled control lies
            // about being a control and invites "why can't I turn this off". This
            // is a fact, so it is text — and it renders only for a row carrying
            // the catalog's `thinking-always` capability.
            <Flex
              align="center" gap="12px" mt="20px" pt="16px"
              borderTopWidth="1px" borderColor="border.default"
            >
              <Box flex="1" minW="0">
                <Text textStyle="bodySmall" fontWeight="600" color="fg.default">Thinking</Text>
                <Text textStyle="caption" color="fg.muted">Always on for {m.name}</Text>
              </Box>
              <Flex align="center" gap="6px">
                <Box w="6px" h="6px" borderRadius="full" bg="accent.solid" flexShrink="0" />
                <Text textStyle="caption" color="fg.muted">Always thinks</Text>
              </Flex>
            </Flex>
          )}
        </>
      )
    }
  }
  return detailBody
}

function renderRightPane(view: PickerView) {
  const {
    rowKeys, models, effectiveHighlight, detailModel, detailTitle,
    detailPreset, typedChoices, query, value, onChange, typedRef, stale,
    gateway, connectBlockedFor, runConnect, baseId, open,
  } = view
  const gatewayRow = gateway.rows.find(r => r.key === effectiveHighlight)
  const detailBody = renderDetailBody(view)
  return (
          <Box flex="1 1 0" minW="0" minH="0" p="16px" overflowY="auto" overflowWrap="anywhere"
            // Stacked under the list, the pane is as tall as what it holds: a basis of 0 in a
            // column of no set height left it its padding and nothing else.
            css={{ '@media (max-width: 503px)': { flex: '0 0 auto' } }}>
            {stale && (
              <Text textStyle="bodySmall" color="fg.default" mb="12px">{STALE_DETAIL}</Text>
            )}
            {effectiveHighlight === TYPED_KEY && (
              <TypedIdPane key={query} providers={typedChoices} initial={query} value={value} inputRef={typedRef}
                onUse={(model, provider) => onChange({ model: typedModelId(provider, model), provider })} />
            )}
            {gatewayRow && (
              <GatewayPane key={gatewayRow.provider} row={gatewayRow} data={gateway.data(gatewayRow.provider)}
                text={gateway.text} setText={gateway.setText} selectedId={gatewayRow.selected ? gateway.selectedId : ''}
                onPick={id => gateway.pick(gatewayRow.provider, id)} open={open} onShow={() => gateway.load(gatewayRow.provider)}
                connectBlocked={connectBlockedFor(gatewayRow.provider)} onConnect={() => runConnect(gatewayRow.provider)}
                inputRef={gateway.inputRef} baseId={baseId} />
            )}
            {rowKeys.length === 0 && models.length > 0 && (
              <Text textStyle="caption" color="fg.muted">Nothing to configure.</Text>
            )}
            {(detailPreset || detailModel) && (
              <>
                <Flex align="center" gap="8px">
                  {detailModel?.provider && (
                    <ProviderDot
                      color={PROVIDER_DOTS[detailModel.provider] ?? 'fg.muted'}
                      size="10px"
                      radius="3px"
                    />
                  )}
                  <Text textStyle="h4" truncate>{detailTitle}</Text>
                </Flex>
                {detailModel && (
                  <Text textStyle="caption" color="fg.muted" mt="2px">
                    {providerLabel(detailModel.provider)}
                    {contextLabel(detailModel.context_window) ? ` · ${contextLabel(detailModel.context_window)}` : ''}
                  </Text>
                )}
                {detailModel && serverId(detailModel.id) && (
                  <Text textStyle="caption" color="fg.muted" fontFamily="mono" mt="2px">{serverId(detailModel.id)}</Text>
                )}
                {detailBody}
              </>
            )}
          </Box>
  )
}

export { renderDetailBody, renderRightPane }
