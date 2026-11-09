import type { ReactNode } from 'react'
import { Box, Button, Code, Flex, Text } from '@varic/ui'
import { provenance, stepLabel } from './setupCopy'
import type { SetupRecipe } from '../../../services/devtoolsService/setupTypes'

// The recorded recipe — what varic will do next time, and who proved it.
//
// `RunRecipeCard` and `RecipeRow` in SettingsTab/PreviewSection.tsx are both PRIVATE and
// both bound to preview: the card self-fetches preview status and its header says "how
// varic runs your app". `RecipeRow` is 18 generic lines and is DUPLICATED here rather than
// promoted, because preview may be dumped in release 1 (SETUP_RECIPE_PLAN §7) and this
// card must not die with the file it was copied from.

function RecipeRow({ label, value, meta, hint }: {
  label: string
  value: ReactNode
  meta?: string | null
  hint?: string
}) {
  return (
    <Box py="10px" borderTop="1px solid" borderTopColor="border.subtle">
      <Flex align="baseline" justify="space-between" gap="12px">
        <Text textStyle="caption" color="fg.muted" flexShrink="0">{label}</Text>
        <Box textAlign="right" minW="0">{value}</Box>
      </Flex>
      {(meta || hint) && (
        <Text textStyle="caption" fontSize="11px" color="fg.muted" mt="4px" lineHeight="1.5"
          textAlign="right">
          {[meta, hint].filter(Boolean).join(' · ')}
        </Text>
      )}
    </Box>
  )
}

export interface RecipeAction {
  label: string
  onClick: () => void
}

export function SetupRecipeCard({
  recipe, isLocal, removedJustNow, actions, onRemove, staleNote, children,
}: {
  recipe: SetupRecipe
  isLocal: boolean
  removedJustNow?: boolean
  actions: RecipeAction[]
  /** Said when the most recent check did NOT pass. The header carries a timestamp and the
   *  word "verified", which is a claim about the past; without this the card goes on making
   *  it moments after a run disproved it. */
  staleNote?: string
  /** Local only — there is nothing on a cloud machine for a person to reclaim. */
  onRemove?: () => void
  children?: ReactNode
}) {
  const steps = [...recipe.system_steps, ...recipe.user_steps]
  const last = steps[steps.length - 1]
  const proof = recipe.end_predicate.map(p => p.url || p.path || p.kind).join(' · ')
  const needs = recipe.requires ?? []
  return (
    <Box mb="24px" border="1px solid" borderColor="border.default" borderRadius="8px"
      overflow="hidden" maxW="820px">
      <Box p="12px 16px" bg="bg.subtle">
        <Text textStyle="label" color="fg.default">How varic runs this project</Text>
        <Text textStyle="caption" fontSize="11px" color="fg.muted" mt="2px">
          {provenance(recipe, isLocal, removedJustNow)}
        </Text>
        {staleNote && (
          // Inside a tinted surface every sentence is fg.default; the tone is the ground.
          <Box mt="8px" p="8px 10px" borderRadius="6px" bg="warning.subtle">
            <Text textStyle="caption" fontSize="11px" color="fg.default">{staleNote}</Text>
          </Box>
        )}
      </Box>
      {children}
      <Box px="16px" pb="10px">
        <RecipeRow
          label="Steps"
          value={<Text textStyle="bodySmall" color="fg.default">{steps.length}</Text>}
          meta={last ? stepLabel(recipe, last.id) : null}
          hint={proof || undefined}
        />
        {recipe.runtime_needs && recipe.runtime_needs.length > 0 && (
          <RecipeRow
            label="Needs on the machine"
            value={
              <Flex gap="6px" wrap="wrap" justify="flex-end">
                {recipe.runtime_needs.map(t => (
                  <Code key={t.tool} textStyle="codeSmall">
                    {t.tool}{t.wants ? ` ${t.wants}` : ''}
                  </Code>
                ))}
              </Flex>
            }
          />
        )}
        {needs.length > 0 && (
          <Box py="10px" borderTop="1px solid" borderTopColor="border.subtle">
            <Text textStyle="caption" color="fg.muted" mb="8px">
              Needs from you (names only — add values in Environment)
            </Text>
            <Flex gap="6px" wrap="wrap">
              {needs.map(r => <Code key={r.id} textStyle="codeSmall">{r.name}</Code>)}
            </Flex>
          </Box>
        )}
        <Flex gap="8px" wrap="wrap" align="center" pt="12px">
          {actions.map(a => (
            <Button key={a.label} variant="outline" size="sm" onClick={a.onClick}>{a.label}</Button>
          ))}
          {onRemove && (
            <>
              {/* Separated, and GHOST rather than variant="danger": a filled red button in
                  a row of outlines out-shouts "Open the app", which is the thing people
                  actually came here to press. */}
              <Box w="1px" h="16px" bg="border.subtle" flexShrink={0} />
              <Button variant="ghost" size="sm" onClick={onRemove} color="danger.solid"
                _hover={{ bg: 'danger.subtle' }}>
                Remove what setup created
              </Button>
            </>
          )}
        </Flex>
      </Box>
    </Box>
  )
}
