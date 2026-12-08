// The closed picker: `● Opus 4.8 (high, thinking) ▾`, one line the model name carries. A model
// on a gateway reads `● claude-x · via OpenRouter`, or says why its gateway cannot run it.
// A plain function, not a component, as the two panes are.
import { Box, Button, Flex, Text } from '@varic/ui'
import type { CatalogModel } from '../modelCatalog'
import { PROVIDER_DOTS, providerLabel } from './catalog'
import { ProviderDot } from './rows'

interface TriggerArgs {
  size: 'sm' | 'md'
  disabled?: boolean
  ariaLabel?: string
  /** Nothing armed: what the button says instead of a model. */
  placeholder: string | null
  selectedLabel: string
  selected: CatalogModel | undefined
  typedProvider?: string
  inherited: boolean
  inheritModel: CatalogModel | undefined
  inheritLabel?: string
  effort?: string
  thinkingOn: boolean
  stale: boolean
  triggerProvider: string
  suffixBits: string[]
  /** The value is a gateway's model: the words after its name (`via OpenRouter`), the full id,
      and why it cannot run here ('' when it can). */
  gateway: { via: string; id: string; problem: string } | null
  /** Locked, and why: focusable but aria-disabled, described by the reason (`reasonId`). */
  disabledReason?: string
  reasonId?: string
}

function renderTrigger({
  size, disabled, ariaLabel, placeholder, selectedLabel, selected, typedProvider, inherited, inheritModel,
  inheritLabel, effort, thinkingOn, stale, triggerProvider, suffixBits, gateway, disabledReason, reasonId,
}: TriggerArgs) {
  const off = stale || !!gateway?.problem
  return (
        <Button
          variant="outline"
          size={size}
          bg="bg.subtle"
          maxW="100%"
          disabled={disabled}
          aria-disabled={disabledReason ? true : undefined}
          aria-describedby={disabledReason ? reasonId : undefined}
          title={gateway?.id}
          aria-label={
            `${ariaLabel ?? 'Model'}: ${placeholder ?? selectedLabel}` +
            (gateway ? ` · ${gateway.via}${gateway.problem ? `, ${gateway.problem}` : ''}` : '') +
            (selected ? ` from ${providerLabel(selected.provider)}` : '') +
            (typedProvider ? ` from ${providerLabel(typedProvider)}` : '') +
            (inherited && inheritModel
              ? ` from ${providerLabel(inheritModel.provider)}, ${inheritLabel!.toLowerCase()}`
              : inherited && suffixBits.length ? `, ${inheritLabel!.toLowerCase()}` : '') +
            (effort ? `, thinking ${effort}` : '') +
            (thinkingOn ? ', thinking on' : '')
          }
        >
          <Flex align="center" gap="7px" minW="0">
            {!placeholder && (
              <Box opacity={gateway?.problem ? 0.5 : 1} display="inline-flex">
                <ProviderDot color={stale ? 'warning.solid' : PROVIDER_DOTS[triggerProvider] ?? 'fg.muted'} size="6px" radius="2px" />
              </Box>
            )}
            <Text as="span" textStyle="bodySmall" fontWeight={placeholder ? '500' : '600'} color={off || placeholder ? 'fg.muted' : undefined}
              fontFamily={gateway ? 'mono' : undefined} truncate>
              {placeholder ?? selectedLabel}
            </Text>
            {gateway && (
              <Text as="span" textStyle="caption" color={gateway.problem ? 'warning.solid' : 'fg.muted'} truncate flexShrink={gateway.problem ? 1 : 100}>
                {gateway.problem || `· ${gateway.via}`}
              </Text>
            )}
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
          {disabledReason && (
            <Box as="span" id={reasonId} position="absolute" w="1px" h="1px" overflow="hidden"
              clip="rect(0 0 0 0)" whiteSpace="nowrap">{disabledReason}</Box>
          )}
        </Button>
  )
}

export { renderTrigger }
