// The harness LIBRARY view (split out of HarnessSection.tsx): both lists, the one
// radio group across them, the per-row actions, and the Save that moves the project's
// assignment. No hooks — a plain render component, so the element tree is unchanged.

import { Box, Flex, Text, Button, Radio, Badge, Link } from '@varic/ui'
import { ChevronDown, ChevronRight } from '@varic/ui/icons'
import type { Harness, HarnessModel } from '../../../services/devtoolsService'
import { AGENTS, agentEnabled, missingProviders, modelName, vendorName } from './harnessDefs'
import { crewDescription, reviewerModel } from './reviewer'

// One radio group across BOTH lists (Built-in and Yours, or the team's). Two <Box>es, one
// group — the browser keys grouping off the shared name, not the DOM parent, so
// splitting the name would let a row in each list read as checked at once.
const HARNESS_RADIO_NAME = 'harness-assignment'

interface LibraryViewProps {
  /** Whose harness Save sets: 'this project' or 'this workspace' (its default). */
  where: string
  harnesses: Harness[]
  models: HarnessModel[]
  /** What the PROJECT runs. Moves only when the server confirms a save — never
      optimistically, or the badge would state something untrue on a failure. */
  assignedId: string | null
  /** What the radio shows — the draft. Differs from assignedId ⇒ unsaved. */
  pendingId: string | null
  /** Providers the account holds credentials for; undefined = status unknown
      → no warning badges (never wrongly accuse). */
  connectedProviders?: string[]
  /** "Not connected" badges open Settings → AI providers. */
  onConnect?: () => void
  busy: boolean
  saving: boolean
  justSaved: boolean
  error: string | null
  onPick: (id: string) => void
  onSave: () => void
  onNew: () => void
  /** Builds and picks "My model" on the project's tested server model; absent when the
   *  project has none, or already holds a harness on its server. */
  onMyModel?: () => void
  onOpen: (h: Harness) => void
  onDuplicate: (h: Harness) => void
  onDelete: (h: Harness) => void
  /** The TEAM's default: the customs here are the workspace's team harnesses ("Your team’s"),
   *  which every member sees and changes; a new one is the team's. */
  team?: boolean
  /** The chooser leads with "New harness", the built-ins folded beneath: none of them runs on
   *  what the team holds, and it has made none of its own (`leadsWithNew`). */
  leadWithNew?: boolean
  builtinsOpen?: boolean
  onToggleBuiltins?: () => void
}

function LibraryView({ where, harnesses, models, assignedId, pendingId, connectedProviders, onConnect, busy, saving, justSaved, error, onPick, onSave, onNew, onMyModel, onOpen, onDuplicate, onDelete, team, leadWithNew, builtinsOpen, onToggleBuiltins }: LibraryViewProps) {
  // Same visibility rule as the picker: quick_fix and the legacy tier
  // harnesses ship listed:false and stay resolvable but unrendered — except
  // the one this project is actually on, which hiding would make look unset.
  const visible = harnesses.filter(h => h.listed !== false || h.id === assignedId)
  const builtins = visible.filter(h => h.is_builtin)
  const customs = visible.filter(h => !h.is_builtin)

  // Folded under "New harness" unless opened, or one of them is the pick or what runs now.
  const builtinsShown = !!builtinsOpen || builtins.some(h => h.id === assignedId || h.id === pendingId)

  const dirty = pendingId !== null && pendingId !== assignedId
  const vendorOf = (id: string) => {
    const provider = models.find(m => m.id === id)?.provider
    return provider ? vendorName(provider) : undefined
  }

  const row = (h: Harness, i: number) => {
    // +1 for codezilla, which is not in AGENTS (its model is worker_model)
    // but is very much on the run.
    const crew = AGENTS.filter(a => agentEnabled(h, a.key)).length + 1
    const missing = missingProviders(models, h, connectedProviders)
    const picked = h.id === pendingId
    return (
      <Flex
        key={h.id}
        align="center"
        gap="14px"
        p="12px 16px"
        borderTop={i > 0 ? '1px solid' : undefined}
        borderTopColor={i > 0 ? 'border.subtle' : undefined}
        bg={picked ? 'accent.subtle' : undefined}
        // The rail carries the pick, not just the tint: in DARK, accent.subtle
        // resolves to the same grey as bg.hover, so a hovered row and the picked
        // row were indistinguishable by background alone. Same device the
        // settings left-nav already uses for "this is the selected one".
        // Transparent on the rest so picking never shifts the row by 3px.
        borderLeft="3px solid"
        borderLeftColor={picked ? 'accent.solid' : 'transparent'}
        cursor="pointer"
        _hover={{ bg: picked ? 'accent.subtle' : 'bg.hover' }}
        // The whole row picks. Safe only because picking is now a DRAFT — when
        // this persisted on click, a row-click to read would have changed what
        // the next ticket runs on, and the radio had to be the only target.
        onClick={() => onPick(h.id)}
      >
        <Radio
          name={HARNESS_RADIO_NAME}
          value={h.id}
          checked={picked}
          onChange={c => { if (c) onPick(h.id) }}
          disabled={busy}
          aria-label={`Use ${h.name} on ${where}`}
          alignItems="center"
          flexShrink={0}
        />
        <Box flex="1" minW="0">
          <Link
            href="#"
            textStyle="bodySmall"
            fontWeight={600}
            color="fg.default"
            onClick={(e) => { e.preventDefault(); e.stopPropagation(); onOpen(h) }}
          >
            {h.name}
          </Link>
          <Text textStyle="codeSmall" color="fg.muted" mt="2px" truncate>
            {modelName(models, h.worker_model)} writes · {modelName(models, reviewerModel(h))} reviews · {crew} agent{crew === 1 ? '' : 's'}
          </Text>
          {h.description.trim() !== '' && (
            <Text textStyle="caption" color="fg.muted" mt="2px" truncate>{crewDescription(h, vendorOf)}</Text>
          )}
        </Box>
        {/* Every action here is account-wide and immediate — Save governs the
            assignment only — so each one stops the row's pick from also firing. */}
        <Flex flexShrink={0} align="center" gap="8px" onClick={e => e.stopPropagation()}>
          {missing.length > 0 && (
            <Button variant="ghost" size="sm" h="auto" p="0" minW="0" _hover={{ bg: 'transparent' }} onClick={onConnect} disabled={!onConnect}
              aria-label={`Connect ${missing.map(vendorName).join(' and ')} in AI providers`}>
              <Badge tone="warning">{missing.map(vendorName).join(' + ')} not connected — connect in AI providers ›</Badge>
            </Button>
          )}
          {h.id === assignedId && <Badge tone="accent">On {where}</Badge>}
          <Flex gap="2px">
            {h.is_builtin ? (
              <>
                <Button variant="ghost" size="sm" aria-label={`View ${h.name}`} onClick={() => onOpen(h)}>View</Button>
                <Button variant="ghost" size="sm" aria-label={`Duplicate ${h.name}`} onClick={() => onDuplicate(h)}>Duplicate</Button>
              </>
            ) : (
              <>
                <Button variant="ghost" size="sm" aria-label={`Edit ${h.name}`} onClick={() => onOpen(h)}>Edit</Button>
                <Button variant="ghost" size="sm" aria-label={`Duplicate ${h.name}`} onClick={() => onDuplicate(h)}>Duplicate</Button>
                <Button
                  variant="ghost"
                  size="sm"
                  color="danger.solid"
                  aria-label={`Delete ${h.name}`}
                  onClick={() => onDelete(h)}
                  disabled={busy}
                >
                  Delete
                </Button>
              </>
            )}
          </Flex>
        </Flex>
      </Flex>
    )
  }

  return (
    <Box maxW="760px">
      <Flex align="flex-start" gap="12px" mb="16px" wrap="wrap">
        <Box flex="1" minW="220px">
          <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.5">
            {team ? `Which models run each agent for everyone in ${where}, on the AI your team holds. A harness made here is the team’s: every member sees it and can change it.`
              : <>Which models run each agent on {where}{'’'}s tickets. One library for your
            whole account — the workspace default runs every project that picks none.</>}
          </Text>
        </Box>
        {onMyModel && <Button variant="outline" size="sm" onClick={onMyModel} disabled={busy}>Use My model</Button>}
        {!leadWithNew && <Button variant="solid" size="sm" onClick={onNew} disabled={busy}>＋ New harness</Button>}
      </Flex>
      {error && (
        <Box mb="16px" p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid">{error}</Text>
        </Box>
      )}
      {leadWithNew && (
        <Flex direction="column" align="flex-start" gap="12px" mb="20px" p="16px" border="1px solid" borderColor="accent.solid" borderRadius="8px" bg="accent.subtle">
          <Text textStyle="bodySmall" color="fg.default">
            No built-in harness runs on the AI your team holds. Make one: pick a model for each agent, and it is the team’s.
          </Text>
          <Button variant="solid" size="sm" onClick={onNew} disabled={busy}>＋ New harness</Button>
        </Flex>
      )}
      {visible.length === 0 ? (
        <Box border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
          <Box p="14px 16px">
            <Text textStyle="bodySmall" color="fg.muted">No harnesses yet.</Text>
          </Box>
        </Box>
      ) : (
        <>
          {builtins.length > 0 && (leadWithNew ? (
            // Folded, not gone: none runs on what the team holds, and each still says why.
            <Box>
              <Button variant="ghost" size="sm" h="auto" p="0" gap="4px" mb="8px" fontSize="12px" fontWeight={700} color="fg.default"
                aria-expanded={builtinsShown} onClick={onToggleBuiltins}>
                {builtinsShown ? <ChevronDown size={13} /> : <ChevronRight size={13} />}Built-in ({builtins.length}) · none runs on what your team holds
              </Button>
              {builtinsShown && <Box border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
                {builtins.map(row)}
              </Box>}
            </Box>
          ) : (
            <Box>
              <Text textStyle="label" css={{ fontWeight: 700, fontSize: "12px" }} color="fg.default" mb="8px">Built-in</Text>
              <Box border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
                {builtins.map(row)}
              </Box>
            </Box>
          ))}
          {!leadWithNew && <Box mt={builtins.length > 0 ? '20px' : undefined}>
            <Text textStyle="label" css={{ fontWeight: 700, fontSize: "12px" }} color="fg.default" mb="8px">{team ? 'Your team’s' : 'Yours'}</Text>
            <Box border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
              {customs.length === 0 ? (
                <Box p="14px 16px">
                  <Text textStyle="bodySmall" color="fg.muted">{team ? 'No team harness yet — make one, or duplicate a built-in.'
                    : 'No custom harnesses yet — duplicate a built-in to make your own.'}</Text>
                </Box>
              ) : customs.map(row)}
            </Box>
          </Box>}
        </>
      )}
      {/* Stated, not left to be discovered: Save covers the assignment while the
          row buttons above have already committed. A Save button sitting under
          controls that write immediately is exactly the mixed mode that teaches
          people not to trust it. */}
      <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="10px" lineHeight="1.5">
        Save applies your choice to {where}. Editing, duplicating and deleting a harness
        happen right away{team ? ', for everyone on the team.' : ' and affect every project.'}
      </Text>
      <Flex align="center" gap="14px" mt="20px">
        <Button variant="solid" onClick={onSave} disabled={!dirty || saving || busy}>
          {saving ? 'Saving…' : 'Save'}
        </Button>
        {dirty && !saving && (
          <Text textStyle="bodySmall" color="accent.solid">unsaved changes</Text>
        )}
        {justSaved && !dirty && (
          <Text textStyle="bodySmall" color="success.solid">Saved ✓</Text>
        )}
      </Flex>
    </Box>
  )
}

export { LibraryView }
