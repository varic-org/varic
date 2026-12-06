// The harness EDITOR view (split out of HarnessSection.tsx): identity, the Agents card
// with codezilla's row, the review-model group header and one row per agent. No hooks —
// a plain render component, so the element tree is unchanged.

import type { ReactNode } from 'react'
import { Box, Flex, Grid, Text, Button, Field, Input, Textarea, Checkbox, Badge, PersonaMark } from '@varic/ui'
import { ModelPicker } from '../../../components/ModelPicker'
import { toCatalogModels } from '../../../components/modelCatalog'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import type { HarnessAgentKey, HarnessModel } from '../../../services/devtoolsService'
import type { AgentDef, Draft } from './harnessDefs'
import { AGENTS, agentEnabled, HARNESS_SLOT_RUNTIMES, modelName } from './harnessDefs'

// Select sentinel: agent inherits the harness review model (absent key in agent_models).
const INHERIT = ''

// The review group's label owns the group's accessible name, so the three rows
// inside it don't have to repeat "review" in every aria-label.
const REVIEW_GROUP_LABEL_ID = 'harness-review-model-label'

/** One slot row: gutter · mark · who · model. The picker keeps a fixed column inside the card,
 *  and drops under the agent's name when the card is narrow — never past its edge. */
function SlotRow({ gutter, mark, info, picker, divided, dim, group }: {
  gutter?: ReactNode; mark?: ReactNode; info: ReactNode; picker: ReactNode; divided?: boolean; dim?: boolean; group?: boolean
}) {
  return (
    <Grid
      templateColumns={{ base: '16px 22px minmax(0, 1fr)', md: '16px 22px minmax(0, 1fr) 280px' }}
      columnGap="14px" rowGap="8px" alignItems="center" py={group ? '11px' : '13px'}
      borderTop={divided ? '1px solid' : undefined} borderTopColor={divided ? 'border.subtle' : undefined}
    >
      <Box>{gutter}</Box>
      <Box>{mark}</Box>
      <Box minW="0" opacity={dim ? 0.45 : 1}>{info}</Box>
      <Box gridColumn={{ base: '3', md: '4' }} minW="0" opacity={dim ? 0.45 : 1}>{picker}</Box>
    </Grid>
  )
}

interface EditorViewProps {
  draft: Draft
  models: HarnessModel[]
  /** Providers this project holds credentials for; undefined = status not
      loaded → the pickers don't filter (never wrongly disable a provider). */
  connectedProviders?: string[]
  /** The connect-a-provider flow, shared by all five pickers below. */
  connect?: ProviderConnect
  /** Where the harness is edited, for the pickers: whose key pays, what the workspace used before. */
  scope?: { projectId: number } | { workspaceId: number; team?: string }
  busy: boolean
  error: string | null
  onChange: (d: Draft) => void
  onDuplicate: () => void
  onSave: () => void
  onCancel: () => void
}

function EditorView({ draft, models, connectedProviders, connect, scope, busy, error, onChange, onDuplicate, onSave, onCancel }: EditorViewProps) {
  const ro = draft.readOnly

  const set = (patch: Partial<Draft>) => onChange({ ...draft, ...patch })

  const agentOn = (key: HarnessAgentKey): boolean => agentEnabled(draft, key)

  const setAgentOn = (key: HarnessAgentKey, on: boolean) => {
    if (key === 'sherlock') set({ premap_enabled: on })
    else if (key === 'architect') set({ arch_review_enabled: on })
  }

  const setAgentModel = (key: HarnessAgentKey, v: string) => {
    const next = { ...draft.agent_models }
    if (v === INHERIT) delete next[key]
    else next[key] = v
    set({ agent_models: next })
  }

  // `i` is the position in AGENTS, so the hairline can mean "new group" instead
  // of "not the first row" — a rule that separated every peer separated nothing,
  // and made the review header look like it belonged to no one.
  const agentRow = (a: AgentDef, i: number) => {
    const on = agentOn(a.key)
    const newGroup = i > 0 && a.inherits !== AGENTS[i - 1]?.inherits
    return (
      <SlotRow
        key={a.key}
        divided={newGroup}
        dim={!on}
        // always-on agents get the slot but no checkbox — see codezilla above.
        gutter={!a.always && (
          <Checkbox
            checked={on}
            disabled={ro || busy}
            onChange={c => setAgentOn(a.key, c)}
            aria-label={`${a.name} enabled`}
          />
        )}
        // The mark: this list IS the crew. Decorative — the name is right beside it.
        mark={<PersonaMark name={a.key} size={22} opacity={on ? 1 : 0.45} />}
        info={<>
          <Flex align="center" gap="8px" wrap="wrap">
            <Text textStyle="bodySmall" fontWeight={600} color="fg.default">{a.name}</Text>
            {a.always && <Badge tone="info">always on</Badge>}
          </Flex>
          <Text textStyle="caption" fontSize="12px" color="fg.muted">{a.role}</Text>
        </>}
        picker={
          <ModelPicker
            models={toCatalogModels(models)}
            value={{ model: draft.agent_models[a.key] ?? INHERIT }}
            onChange={sel => setAgentModel(a.key, sel.model)}
            connectedProviders={connectedProviders}
            connect={connect}
            runnableRuntimes={HARNESS_SLOT_RUNTIMES}
            scope={scope}
            // Override slots store a MODEL only (agent_models: {persona: id}) —
            // an effort picked here would persist nowhere, so the row must not
            // render (FB-19). Effort rides the worker/review slots above.
            hideThinking
            // Naming the inherited model makes the group header's picker visibly
            // the thing these rows fall back to — change it and all three
            // relabel in the same render. The auditor is NOT one of them: its
            // unpinned fallback resolves server-side to the scan-role default for
            // the harness's provider, so calling that 'Default · <review model>'
            // would state something false.
            inherit={{
              value: INHERIT,
              label: a.inherits === 'scan'
                ? 'Auto (scan default)'
                : `Default · ${modelName(models, draft.review_model)}`,
            }}
            disabled={ro || busy || !on}
            ariaLabel={`${a.name} model`}
          />
        }
      />
    )
  }

  return (
    <Box maxW="640px">
      <Flex align="flex-start" gap="12px" mb="16px" wrap="wrap">
        <Box flex="1" minW="220px">
          <Text textStyle="label" color="fg.muted" mb="2px">
            {ro ? draft.name : draft.id === null ? 'New harness' : 'Edit harness'}
          </Text>
          <Text textStyle="bodySmall" color="fg.muted">{ro ? 'Built-in preset' : 'Custom harness'}</Text>
        </Box>
        <Button variant="ghost" size="sm" onClick={onCancel}>← Library</Button>
      </Flex>

      {ro && (
        <Flex align="center" gap="10px" p="10px 14px" mb="16px" borderRadius="6px" bg="warning.subtle" wrap="wrap">
          <Text textStyle="bodySmall" color="warning.solid" flex="1">🔒 Built-in harness — read-only.</Text>
          <Button size="sm" onClick={onDuplicate}>Duplicate to customize</Button>
        </Flex>
      )}

      {/* Identity is NOT a card. The border made it a peer of the Agents card,
          and the review-model picker lived inside it — one model presented as a
          nameless global, the other as an agent. It also sat in a two-column
          Grid holding a single Field, which is why it rendered half-width and
          looked stranded. review_model now heads the group of agents it feeds. */}
      <Box mb="20px">
        <Field label="Name">
          <Input
            value={draft.name}
            onChange={e => set({ name: e.target.value })}
            placeholder="My harness"
            disabled={ro || busy}
          />
        </Field>
        <Box mt="14px">
          <Field label="Description">
            <Textarea
              rows={2}
              value={draft.description}
              onChange={e => set({ description: e.target.value })}
              placeholder="When should this harness be used?"
              disabled={ro || busy}
            />
          </Field>
        </Box>
      </Box>

      <Box border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
        <Box p="14px 18px" borderBottom="1px solid" borderColor="border.subtle">
          <Flex align="center" gap="10px" wrap="wrap">
            <Text textStyle="label" color="fg.default">Agents</Text>
            <Text textStyle="caption" color="fg.muted">Who joins the run · which model each one runs on</Text>
          </Flex>
        </Box>
        <Box p="4px 18px">
          {/* Empty gutter, not a checked-and-disabled checkbox: codezilla can never be switched
              off. It is not in AGENTS because its model is worker_model, not an override. */}
          <SlotRow
            mark={<PersonaMark name="codezilla" size={22} />}
            info={<>
              <Flex align="center" gap="8px" wrap="wrap">
                <Text textStyle="bodySmall" fontWeight={600} color="fg.default">codezilla</Text>
                <Badge tone="info">always on</Badge>
              </Flex>
              <Text textStyle="caption" fontSize="12px" color="fg.muted">Writes the code — the implementer</Text>
            </>}
            picker={
              <ModelPicker
                models={toCatalogModels(models)}
                value={{ model: draft.worker_model, effort: draft.worker_effort || undefined }}
                onChange={sel => set({ worker_model: sel.model, worker_effort: sel.effort ?? '' })}
                connectedProviders={connectedProviders}
                connect={connect}
                runnableRuntimes={HARNESS_SLOT_RUNTIMES}
                scope={scope}
                disabled={ro || busy}
                ariaLabel="codezilla model"
              />
            }
          />
          {/* review_model as the head of the group it feeds, sharing the rows'
              three aligned slots (gutter · label · picker) so the picker column
              is one column. It used to float in the identity card with no agent
              behind it, which read as an unexplained global. */}
          <Box role="group" aria-labelledby={REVIEW_GROUP_LABEL_ID}>
            {/* "Review model" heads the group but is not a persona: the mark's column, no mark. */}
            <SlotRow
              group
              divided
              info={<>
                <Text id={REVIEW_GROUP_LABEL_ID} textStyle="label" color="fg.muted">Review model</Text>
                <Text textStyle="caption" fontSize="12px" color="fg.muted">These agents use it unless you override</Text>
              </>}
              // Never dimmed: bughunter is always on, so review_model is always in play.
              picker={
                <ModelPicker
                  models={toCatalogModels(models)}
                  value={{ model: draft.review_model, effort: draft.review_effort || undefined }}
                  onChange={sel => set({ review_model: sel.model, review_effort: sel.effort ?? '' })}
                  connectedProviders={connectedProviders}
                  connect={connect}
                  runnableRuntimes={HARNESS_SLOT_RUNTIMES}
                  scope={scope}
                  disabled={ro || busy}
                  ariaLabel="Review model — the default these agents use"
                />
              }
            />
            {AGENTS.map((a, i) => (a.inherits === 'review' ? agentRow(a, i) : null))}
          </Box>
          {AGENTS.map((a, i) => (a.inherits === 'scan' ? agentRow(a, i) : null))}
        </Box>
        {!ro && (
          <Flex gap="10px" justify="flex-end" p="14px 18px" borderTop="1px solid" borderColor="border.subtle">
            <Button variant="outline" size="sm" onClick={onCancel} disabled={busy}>Cancel</Button>
            {/* A role with no model yet (nothing held lists one): picked first, then saved. */}
            <Button variant="solid" size="sm" onClick={onSave} disabled={busy || !draft.name.trim() || !draft.worker_model || !draft.review_model}>
              {busy ? 'Saving…' : 'Save harness'}
            </Button>
          </Flex>
        )}
      </Box>

      {error && (
        <Box mt="16px" p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid">{error}</Text>
        </Box>
      )}
    </Box>
  )
}

export { EditorView }
