import type { ReactNode } from 'react'
import { Box, Button, Flex, Heading, Skeleton, Text } from '@varic/ui'
import { Circle, CircleAlert, CircleCheck, Lock, TriangleAlert, X } from '@varic/ui/icons'
import { Spinner } from '../../../design-system/components/Spinner'
import type { Readiness, ReadinessStep, StepState } from '../../../services/devtoolsService/boxesApi'
import type { Tab } from '../tabs'
import { ACTION_LABEL, actionVariant, allSetLine, panelSubtitle, stepViews, trailFor } from './onboardingState'
import type { StepView } from './onboardingState'
import { PulseDot, StepLink } from './BoxPicker'

const ICON: Record<Exclude<StepState, 'running' | 'waiting'>, { Icon: typeof Circle; color: string }> = {
  done: { Icon: CircleCheck, color: 'success.solid' },
  todo: { Icon: Circle, color: 'fg.muted' },
  queued: { Icon: Circle, color: 'fg.muted' },
  blocked: { Icon: Lock, color: 'fg.muted' },
  failed: { Icon: CircleAlert, color: 'danger.solid' },
  offline: { Icon: TriangleAlert, color: 'warning.solid' },
}

function StepIcon({ state }: { state: StepState }) {
  if (state === 'running') {
    return <Box w="20px" h="20px" flexShrink={0} display="grid" placeItems="center"><Spinner size={16} aria-label="In progress" /></Box>
  }
  if (state === 'waiting') {
    return <Box w="20px" h="20px" flexShrink={0} display="grid" placeItems="center"><PulseDot /></Box>
  }
  const { Icon, color } = ICON[state]
  return (
    <Box w="20px" h="20px" flexShrink={0} display="grid" placeItems="center" color={color}>
      <Icon size={20} strokeWidth={2} />
    </Box>
  )
}

export interface PanelHandlers {
  onClose: () => void
  onGo: (tab: Tab, section?: string) => void
  onAction: (step: ReadinessStep) => void
  onCancelQueued: () => void
  /** The box picker, rendered where a box step puts its "Change". */
  picker: ReactNode
  /** The install command, drawn under the box step while no server has ever connected. */
  connect: ReactNode
  busy: boolean
  error: { key: string; message: string } | null
}

function Trail({ step, h }: { step: ReadinessStep; h: PanelHandlers }) {
  const t = trailFor(step)
  if (!t) return null
  if (t.kind === 'change') return <>{h.picker}</>
  if (t.kind === 'cancel') return <StepLink onClick={h.onCancelQueued}>Cancel</StepLink>
  return <StepLink onClick={() => h.onGo(t.tab, t.section)}>{t.label}</StepLink>
}

function StepRow({ step, steps, h, done }: { step: StepView; steps: ReadinessStep[]; h: PanelHandlers; done?: boolean }) {
  const isDone = done || step.state === 'done'
  return (
    <Box as="li" borderRadius="lg" mb="2px" bg={step.current ? 'bg.subtle' : undefined}
      aria-current={step.current ? 'step' : undefined}>
      <Flex align="center" gap="12px" p="12px">
        <StepIcon state={step.state} />
        <Box flex="1" minW="0">
          <Text fontSize="14px" fontWeight={isDone ? 500 : 600} lineHeight="1.4">{step.title}</Text>
          {step.detail && <Text fontSize="12px" lineHeight="1.4" color="fg.muted">{step.detail}</Text>}
        </Box>
        <Trail step={step} h={h} />
      </Flex>
      {step.key === 'box' && !done && h.connect}
      {step.showBody && !done && (
        <Box pl="44px" pr="12px" pb="16px" fontSize="13px" lineHeight="1.5">
          {step.reason && <Text fontSize="13px" lineHeight="1.5" color="fg.muted" mb="12px">{step.reason}</Text>}
          {step.action && (
            <Flex align="center" gap="12px">
              <Button size="sm" variant={actionVariant(step, steps)} disabled={h.busy} onClick={() => h.onAction(step)}>
                {ACTION_LABEL[step.action]}
              </Button>
            </Flex>
          )}
          {h.error?.key === step.key && (
            <Text role="alert" fontSize="12px" lineHeight="1.4" color="danger.solid" mt="8px">{h.error.message}</Text>
          )}
        </Box>
      )}
    </Box>
  )
}

function Header({ title, subtitle, onClose }: { title: string; subtitle: ReactNode; onClose: () => void }) {
  return (
    <Flex px="20px" pt="20px" pb="16px" align="flex-start" gap="12px">
      <Box flex="1">
        <Heading level={2} id="onboarding-title" tabIndex={-1} m="0" outline="none">{title}</Heading>
        <Text as="div" fontSize="12px" lineHeight="1.4" color="fg.muted" mt="2px">{subtitle}</Text>
      </Box>
      <Button variant="plain" onClick={onClose} aria-label="Close checklist" ml="auto" borderRadius="md" p="4px"
        color="fg.muted" display="flex" _hover={{ bg: 'bg.hover', color: 'fg.default' }}>
        <X size={16} />
      </Button>
    </Flex>
  )
}

const SKEL_TITLE = ['58%', '44%', '66%', '50%']
const SKEL_LINE = ['40%', '52%', '34%', '46%']

function Body({ readiness, loading, h, onFinish }: {
  readiness: Readiness | null
  loading: boolean
  h: PanelHandlers
  onFinish: () => void
}) {
  if (loading || !readiness) {
    return (
      <>
        <Header title="Get this project running" onClose={h.onClose}
          subtitle={<Skeleton display="inline-block" w="64px" h="10px" />} />
        <Box px="24px" aria-busy="true">
          {SKEL_TITLE.map((w, i) => (
            <Flex key={w} gap="12px" align="center" py="12px">
              <Skeleton w="20px" h="20px" borderRadius="full" flexShrink={0} />
              <Box flex="1">
                <Skeleton h="12px" w={w} />
                <Skeleton h="10px" w={SKEL_LINE[i]} mt="6px" />
              </Box>
            </Flex>
          ))}
        </Box>
      </>
    )
  }
  const views = stepViews(readiness)
  if (readiness.complete) {
    return (
      <>
        <Header title="You’re all set" subtitle={`${readiness.done_count} of ${readiness.total} done`} onClose={h.onClose} />
        <Box px="20px" pb="20px">
          <Text fontSize="13px" lineHeight="1.5" color="fg.muted" mb="16px">
            {allSetLine(readiness)}
          </Text>
          <Button variant="solid" onClick={onFinish}>Done</Button>
        </Box>
        <Box as="ol" listStyleType="none" m="0" px="12px" pb="20px" overflowY="auto" flex="1" aria-label="Completed steps">
          {views.map(s => <StepRow key={s.key} step={s} steps={readiness.steps} h={h} done />)}
        </Box>
      </>
    )
  }
  return (
    <>
      <Header title="Get this project running" subtitle={panelSubtitle(readiness)} onClose={h.onClose} />
      <Box as="ol" listStyleType="none" m="0" px="12px" pb="20px" overflowY="auto" flex="1" aria-label="Setup steps">
        {views.map(s => <StepRow key={s.key} step={s} steps={readiness.steps} h={h} />)}
      </Box>
    </>
  )
}

// The checklist: an overlay beside the rail, never a page. It sits over whatever tab is open
// and leaves it mounted, so opening it costs the chat nothing.
export function ChecklistPanel({ open, readiness, loading, onFinish, ...h }: PanelHandlers & {
  open: boolean
  readiness: Readiness | null
  loading: boolean
  onFinish: () => void
}) {
  return (
    <Box
      id="onboarding-panel"
      role="dialog"
      aria-modal="false"
      aria-labelledby="onboarding-title"
      aria-hidden={!open}
      position="absolute"
      left="80px"
      top="0"
      bottom="0"
      w="380px"
      bg="bg.surface"
      borderRight="1px solid"
      borderColor="border.default"
      boxShadow="md"
      display="flex"
      flexDirection="column"
      zIndex={1}
      transform={open ? 'none' : 'translateX(-8px)'}
      opacity={open ? 1 : 0}
      visibility={open ? 'visible' : 'hidden'}
      transition={open
        ? 'transform .16s ease, opacity .16s ease'
        : 'transform .16s ease, opacity .16s ease, visibility 0s linear .16s'}
      css={{ '@media (prefers-reduced-motion: reduce)': { transition: 'none' } }}
    >
      {open && <Body readiness={readiness} loading={loading} h={h} onFinish={onFinish} />}
    </Box>
  )
}
