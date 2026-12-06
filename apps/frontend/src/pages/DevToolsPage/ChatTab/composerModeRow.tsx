import { Box, Flex, Text, Button } from '@varic/ui'
import { X } from '@varic/ui/icons'
import { colors, TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal } from '../../../design-system'
import { ModelPicker } from '../../../components/ModelPicker'
import { convCost } from './messages'
import { MODE_TONE, PROJECT_DEFAULT_MODEL } from './modes'
import type { ModeRowArgs } from './composerArgs'

// ─── The composer's control row ───────────────────────────────────────────────
// The mode chips (each its own armed toggle plus the ✕ that disarms it), the shared
// model picker, and the cost readout. A plain render FUNCTION, not a component: it is
// called from Composer's render, so the elements it returns land in the same tree
// position they were written in — no new boundary, nothing that can remount.

function renderModeRow({
  selectedModel,
  setSelectedModel,
  selectedEffort,
  setSelectedEffort,
  selectedThinking,
  setSelectedThinking,
  connectedProviders,
  connect,
  runnableRuntimes,
  effortRuntimes,
  teamKeyNote,
  providerSources,
  pickerScope,
  isLocal,
  onWorkspace,
  loading,
  convStats,
  mode,
  setMode,
  modeChips,
  catalogModels,
  resolvedDefaultModelId,
  resolvedRow,
  noAI,
  openHarness,
  showCost,
  showModeChips,
}: ModeRowArgs) {
  return (
      <Flex align="center" gap="10px" mb="8px" wrap="wrap">
        {showModeChips && (
          <Flex align="center" gap="7px" wrap="wrap" flex="1 1 280px" minW="220px">
            {modeChips.map(item => {
              const Icon = item.icon
              const tone = MODE_TONE[item.mode]
              const armed = item.armable && item.mode === mode
              // THE CHIP IS THE ARMED CONTROL. It used to vanish from this row and reappear
              // as a pill in a different container above the textarea: one state, two
              // elements, two positions. The composer grew by the pill's height, so the row,
              // the card and the transcript all moved, and the control you had just clicked
              // was no longer under your cursor.
              //
              // Now arming changes only this chip's PAINT. Nothing is inserted anywhere,
              // so nothing can reflow.
              const toggle = (
                <Button
                  variant="ghost"
                  // Toggles, like the empty state's twin: the armed chip stays under the
                  // cursor, so a second press must do something. The ✕ beside it is the
                  // explicit way out; this is the forgiving one.
                  onClick={() => { if (item.armable) setMode(armed ? null : item.mode) }}
                  // aria-disabled, not `disabled`: a disabled button takes no hover
                  // or focus, so the tooltip that explains WHY would be unreachable
                  // for exactly the people who need it (the offline-mic precedent).
                  aria-disabled={item.armable ? undefined : true}
                  // The armed state is a TOGGLE, not a new control — the chip keeps its
                  // name ("Plan") in both states and says which one it is here.
                  aria-pressed={item.armable ? armed : undefined}
                  cursor={item.armable ? 'pointer' : 'not-allowed'}
                  h="24px"
                  minH="24px"
                  minW="0"
                  pl="8px"
                  pr="6px"
                  borderRadius="6px"
                  border="none"
                  bg="transparent"
                  color={armed ? tone.fg : colors.text}
                  fontSize="11px"
                  // IDENTICAL IN BOTH STATES. A bolder armed label is wider, and a wider
                  // label pushes the chip beside it — the same complaint, one element to
                  // the right. The fill is what changes; the metrics never do.
                  fontWeight={650}
                  display="inline-flex"
                  alignItems="center"
                  gap="6px"
                  // The shell owns the hover paint, so the button must stay out of the way.
                  _hover={{ bg: 'transparent' }}
                >
                  {/* Wrapped rather than `color=` on the icon: the tone is a token, and
                      an SVG colour attribute takes a CSS string. lucide defaults to
                      currentColor, so the span's colour is what paints it. Armed, the
                      chip IS the tone, so the glyph switches to the tone's own ink —
                      tone.solid on tone.solid would be an invisible icon. */}
                  <Box as="span" display="inline-flex" color={armed ? tone.fg : tone.solid} flexShrink={0} aria-hidden="true">
                    <Icon size={12} />
                  </Box>
                  {item.label}
                </Button>
              )
              // SIBLINGS, not nested. A <button> inside a <button> is invalid HTML, and
              // the ✕'s click would bubble into the chip's own toggle — disarm, then
              // re-arm, from one press. Two controls in one shell has neither problem and
              // needs no stopPropagation to hold.
              const trigger = item.reason ? (
                <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
                  <TooltipTrigger asChild>{toggle}</TooltipTrigger>
                  <Portal>
                    <TooltipPositioner>
                      <TooltipContent
                        bg={colors.cardBg}
                        color={colors.text}
                        border={`1px solid ${colors.border}`}
                        borderRadius="6px"
                        px="10px"
                        py="6px"
                        fontFamily="body"
                        fontSize="12px"
                        maxW="240px"
                        boxShadow="0 4px 12px rgba(0,0,0,0.28)"
                      >
                        {item.reason}
                      </TooltipContent>
                    </TooltipPositioner>
                  </Portal>
                </TooltipRoot>
              ) : toggle
              return (
                <Flex
                  key={item.label}
                  align="center"
                  h="26px"
                  pr="4px"
                  borderRadius="7px"
                  border="1px solid"
                  borderColor={armed ? tone.solid : 'border.default'}
                  // SOLID, not a tint: this chip is the one place that names which mode is
                  // on, and a tinted chip in a row of tinted chrome is what made the state
                  // easy to miss. `fg` is per-mode AND per-palette because the fill is —
                  // off-white on classic light's deep blue, ink on iris dark's sky blue.
                  bg={armed ? tone.solid : colors.cardBg}
                  opacity={item.armable ? 1 : 0.55}
                  flexShrink={0}
                  transition="background 0.15s, border-color 0.15s"
                  // The chip previews the tone it will arm — so the two chips are already
                  // telling you apart before either is pressed, and pressing one is a
                  // continuation of that colour rather than a surprise. Armed, there is
                  // nothing left to preview.
                  _hover={item.armable && !armed ? { bg: colors.rowHover, borderColor: tone.solid } : undefined}
                >
                  {trigger}
                  {/* THE ✕'S SLOT IS ALWAYS IN THE LAYOUT, glyph or not. A chip that grows
                      16px when it arms holds its own left edge and shoves its neighbour —
                      the same defect, one element to the right. The alternative (padding
                      that shrinks by exactly the ✕'s width) leaves the same trailing gap
                      and hides the reservation in arithmetic, so this spells it out. */}
                  {armed ? (
                    <Button
                      variant="plain"
                      onClick={() => setMode(null)}
                      aria-label={`Remove ${item.label} mode`}
                      w="16px"
                      h="16px"
                      minW="16px"
                      p={0}
                      borderRadius="4px"
                      // The mode's own `fg`, not muted: the chip is filled, and a muted
                      // glyph on a solid fill is the contrast failure the palette work
                      // exists to stop shipping.
                      color={tone.fg}
                      cursor="pointer"
                      display="flex"
                      alignItems="center"
                      justifyContent="center"
                      flexShrink={0}
                      _hover={{ color: colors.riskOff, bg: colors.rowHover }}
                    >
                      <X size={10} />
                    </Button>
                  ) : (
                    <Box w="16px" h="16px" flexShrink={0} aria-hidden="true" />
                  )}
                </Flex>
              )
            })}
          </Flex>
        )}
        <Flex align="center" gap="8px" wrap="wrap" justify="flex-end" ml="auto">
          {teamKeyNote && <Text fontSize="12px" color="fg.muted">{teamKeyNote}</Text>}
          {/* The shared picker (provider rail → models → thinking). `catalog` is
              the live model catalog; until it loads the picker waits, offering only
              the default row. */}
          <ModelPicker
            size="sm"
            models={catalogModels}
            // '' = no explicit choice, shown on both planes as the "Project default"
            // inherit row (the server resolves the real model, pin-aware).
            // The picker offers a model's own ladder where the server says its chat turn
            // applies one (`effortRuntimes`): Claude does; a GPT turn's tool rounds run
            // without a reasoning level, so its row draws no dial.
            // The inherit row still draws no thinking row: a project-default send
            // names no model, so there is no ladder to arm against.
            value={{
              model: selectedModel,
              effort: selectedEffort,
              ...(selectedThinking ? { thinking: true } : {}),
            }}
            onChange={sel => {
              setSelectedModel(sel.model)
              setSelectedEffort(sel.effort)
              setSelectedThinking(!!sel.thinking)
            }}
            // The Options/Thinking card is a LOCAL seam (Agent SDK adaptive
            // thinking); cloud chat has none, so the toggle must not render there
            // — an armed control the send ignores would be a lie.
            thinkingToggle={isLocal}
            connectedProviders={connectedProviders}
            connect={connect}
            runnableRuntimes={runnableRuntimes}
            effortRuntimes={effortRuntimes}
            providerSources={providerSources}
            scope={pickerScope}
            // A project chat follows its project's default; a workspace chat has no such row --
            // it opens on the harness model as a pick of its own (`useChatModels`).
            inherit={onWorkspace ? undefined : {
              value: PROJECT_DEFAULT_MODEL,
              label: 'Project default',
              // '' is an answer too: the server says nothing this project connected answers.
              ...(resolvedDefaultModelId !== undefined ? { resolvedModelId: resolvedDefaultModelId } : {}),
              noAI,
              onChooseAI: openHarness,
              detail: "Follows your project's model setting — if that setting changes, this chat changes with it.",
              unavailable: {
                title: 'Reasoning and thinking',
                body: resolvedRow
                  ? `Not available on the default. Pick ${resolvedRow.name} in the list to set them.`
                  : 'Not available on the default. Pick a model in the list to set them.',
              },
            }}
            disabled={loading}
          />
        {/* The `Expert: <name>` echo is gone — it restated the Select 8px to its
            left, and the three counts (Tokens/in/out) came off the visible row:
            the number people act on is the cost, and those counts were the widest
            thing on the line. Both cuts were approved.
            COLLAPSING them was approved; putting them somewhere unreachable was
            not. They lived in `title` on this <Text> for one round — not
            focusable, so gone for keyboard and touch, and worse than gone for
            assistive tech: `title` joins the accessible name only as a FALLBACK
            for an element with no text content, and this one has text. So the
            trigger is a real focusable Button and the breakdown is a real
            tooltip, which opens on hover AND on focus. The value also carries a
            visible label now — nothing on screen said what $0.001234 was. */}
        {showCost && (
        <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
          <TooltipTrigger asChild>
            <Button
              variant="plain"
              px="2px"
              h="auto"
              minH="0"
              cursor="default"
              gap="5px"
              display="flex"
              alignItems="center"
            >
              <Text as="span" fontFamily="body" fontSize="11px" color={colors.muted}>Cost</Text>
              <Text as="span" fontFamily="mono" fontSize="11px" color={colors.muted}>
                {convCost(convStats).label}
              </Text>
            </Button>
          </TooltipTrigger>
          <Portal>
            <TooltipPositioner>
              <TooltipContent
                bg={colors.cardBg}
                color={colors.text}
                border={`1px solid ${colors.border}`}
                borderRadius="6px"
                px="10px"
                py="6px"
                fontFamily="body"
                fontSize="12px"
                maxW="240px"
                boxShadow="0 4px 12px rgba(0,0,0,0.28)"
              >
                Tokens {convStats.tokens} · in {convStats.input} · out {convStats.output}
                {convCost(convStats).note && ` · ${convCost(convStats).note}`}
              </TooltipContent>
            </TooltipPositioner>
          </Portal>
        </TooltipRoot>
        )}
        </Flex>
      </Flex>
  )
}

export { renderModeRow }
