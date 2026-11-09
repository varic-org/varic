// The two pieces of page furniture: the busy ring and the sign-up stepper.
import { Check } from '@varic/ui/icons'
import { Box, Flex, Span } from '@varic/ui'

/** `@keyframes ui-spin` is app-wide (styles/globals.css) — no per-file keyframe. */
function Ring({ size = 14 }: { size?: number }) {
  return (
    <Box
      aria-hidden w={`${size}px`} h={`${size}px`} flexShrink={0}
      border="2px solid" borderColor="border.default" borderTopColor="accent.solid"
      borderRadius="full" animation="ui-spin 0.7s linear infinite"
    />
  )
}

type StepState = 'done' | 'active' | 'upcoming'

const STEPS: { key: string; label: string; state: StepState }[] = [
  { key: 'account', label: 'Account', state: 'done' },
  { key: 'workspace', label: 'Workspace', state: 'active' },
  { key: 'invite', label: 'Invite your team', state: 'upcoming' },
]

const STEP_ANNOUNCE: Record<StepState, string> = {
  done: 'complete',
  active: 'current step',
  upcoming: 'not started',
}

function Stepper() {
  return (
    <Flex role="list" aria-label="Setup progress" align="center" gap="8px" mb="26px">
      {STEPS.map((step, index) => {
        const last = index === STEPS.length - 1
        const { state } = step
        return (
          <Flex
            key={step.key} role="listitem" align="center" gap="8px" minW="0"
            flex={last ? '0 0 auto' : '1'}
            aria-label={`${step.label} — ${STEP_ANNOUNCE[state]}`}
            aria-current={state === 'active' ? 'step' : undefined}
          >
            <Flex
              align="center" justify="center" flexShrink={0} w="22px" h="22px"
              borderRadius="full" border="1px solid"
              borderColor={state === 'done' ? 'success.solid' : state === 'active' ? 'accent.solid' : 'border.default'}
              bg={state === 'done' ? 'success.subtle' : state === 'active' ? 'accent.solid' : 'transparent'}
              color={state === 'done' ? 'success.solid' : state === 'active' ? 'fg.onAccent' : 'fg.muted'}
            >
              {state === 'done'
                ? <Check size={12} strokeWidth={3} aria-hidden="true" />
                : <Span textStyle="caption" fontWeight={600}>{index + 1}</Span>}
            </Flex>
            <Span
              textStyle="caption" whiteSpace="nowrap"
              fontWeight={state === 'active' ? 600 : 400}
              color={state === 'upcoming' ? 'fg.muted' : 'fg.default'}
            >
              {step.label}
            </Span>
            {!last && <Box h="1px" flex="1" minW="12px" bg={state === 'done' ? 'success.solid' : 'border.subtle'} />}
          </Flex>
        )
      })}
    </Flex>
  )
}

export { Ring, Stepper }
