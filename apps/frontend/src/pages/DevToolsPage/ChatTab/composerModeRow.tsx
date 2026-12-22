import { Flex, Text, Button } from '@varic/ui'
import { colors, TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal } from '../../../design-system'
import { ModelPicker } from '../../../components/ModelPicker'
import { RunsWhere } from '../../../components/WorkspaceKind'
import { convCost } from './messages'
import { PROJECT_DEFAULT_MODEL } from './modes'
import type { ModeRowArgs } from './composerArgs'

// ─── The composer's control row ───────────────────────────────────────────────
// The shared model picker and the cost readout. A plain render FUNCTION, not a
// component: no new boundary, nothing that can remount.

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
  providerSources,
  pickerScope,
  isLocal,
  onWorkspace,
  loading,
  convStats,
  catalogModels,
  resolvedDefaultModelId,
  resolvedRow,
  noAI,
  openHarness,
  showCost,
  contextRing,
}: ModeRowArgs) {
  return (
      <Flex align="center" gap="10px" mb="8px" wrap="wrap">
        <RunsWhere />
        <Flex align="center" gap="8px" wrap="wrap" justify="flex-end" ml="auto">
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
          {contextRing}
        {/* The Cost value with a visible label. Its only breakdown is the unpriced note, a real
            tooltip (hover AND focus) on a focusable Button; with no note it is plain text. */}
        {showCost && (() => {
          const note = convCost(convStats).note
          const value = (
            <>
              <Text as="span" fontFamily="body" fontSize="11px" color={colors.muted}>Cost</Text>
              <Text as="span" fontFamily="mono" fontSize="11px" color={colors.muted}>{convCost(convStats).label}</Text>
            </>
          )
          if (!note) return <Flex align="center" gap="5px" px="2px">{value}</Flex>
          return (
            <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
              <TooltipTrigger asChild>
                <Button variant="plain" px="2px" h="auto" minH="0" cursor="default" gap="5px" display="flex" alignItems="center">
                  {value}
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
                    {note}
                  </TooltipContent>
                </TooltipPositioner>
              </Portal>
            </TooltipRoot>
          )
        })()}
        </Flex>
      </Flex>
  )
}

export { renderModeRow }
