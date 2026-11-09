import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Button, Flex, Text, Tooltip } from '@varic/ui'
import { Spinner } from '../../../design-system/components/Spinner'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import { emptyThread } from './setupThread'
import { runRepoState } from './runRepoState'
import { onSetupStatus } from './setupStatusBus'
import { CHECKLIST_PARAM } from '../Onboarding/onboardingState'
import type { RunRepoView } from './runRepoState'
import type { SetupStatus } from '../../../services/devtoolsService/setupTypes'

// "Setup repo" — THE entry point to how this project runs. The icon rail no longer carries
// one: two permanent doors to a single surface is the ambiguity the rail's own comment
// warns about, and the move was the point.
//
// It replaces the old progress-only chip, which rendered nothing at rest and so could
// never answer the question people actually have — "can varic start this thing?" — until
// something was already going wrong. Green tick and red warning are the two RESTING
// states; amber is reserved for the two transient ones, so amber that is still there
// tomorrow is a bug rather than a mood.
//
// It lives HERE and not in `design-system/components/`, where it visually belongs,
// because that tree is a shrinking shim the rulebook forbids adding to. Nav.tsx mounts
// it in the ambient-chip slot.

const RUNNING_COPY: [string, string] = ['Working out how to run this', 'Runs in the background — nothing is blocked.']
const POPOVER: Partial<Record<RunRepoView['kind'], [string, string]>> = {
  'needs-you': ['Waiting for your answer', 'Setup asked a question and is waiting for you.'],
  paused: ['Paused', 'Nothing happened for 30 minutes, so it saved its place.'],
}

function Glyph({ kind, tone }: { kind: RunRepoView['glyph']; tone: RunRepoView['tone'] }) {
  // Spinner carries its own role="status", and that ambient "something is happening"
  // announcement is half the reason this control exists.
  if (kind === 'spinner') return <Spinner size={10} aria-label="Setting up how to run" />
  // A DOT, not an icon. Two states, one shape, and the meaning is the colour plus the
  // sentence in the tooltip and the accessible name — never the colour alone. Drawn as a
  // Box for the same reason the traces draw theirs that way: an 8px icon renders worse than
  // an 8px circle at every pixel density.
  return (
    <Box
      as="span"
      w="8px"
      h="8px"
      borderRadius="50%"
      flexShrink={0}
      bg={tone === 'none' ? 'fg.muted' : `${tone}.solid`}
    />
  )
}

export function RunRepoControl({ projectId }: { projectId: number }) {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [status, setStatus] = useState<SetupStatus | null>(null)
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement | null>(null)
  const chipRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    let cancelled = false
    setStatus(null)
    setOpen(false)
    setupApi.getStatus(projectId)
      .then(s => { if (!cancelled) setStatus(s) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [projectId])

  // What the How-to-run tab reads is this project's status too: a run it started and ended.
  useEffect(() => onSetupStatus((id, s) => { if (id === projectId) setStatus(s) }), [projectId])

  // Poll ONLY while a run is going. Recorded, never-set-up and failed are resting states
  // and a background poll on them is a request per project per four seconds, forever.
  const running = !!status?.running
  useEffect(() => {
    if (!running) return
    const id = setInterval(() => {
      setupApi.getStatus(projectId).then(setStatus).catch(() => {})
    }, 4000)
    return () => clearInterval(id)
  }, [running, projectId])

  useEffect(() => {
    if (!open) return
    const onMouse = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      // Escape returns focus to the chip — the popover is a dialog, not a hover card.
      if (e.key === 'Escape') { setOpen(false); chipRef.current?.focus() }
    }
    document.addEventListener('mousedown', onMouse)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onMouse)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const openTab = useCallback(() => {
    setOpen(false)
    // A cloud project (its setup runs in a sandbox) has a setup checklist, and until
    // setup is done THAT is what this opens — over the current tab. The page decides which,
    // because it holds the checklist's answer.
    if (status?.can_stop === false || status?.sandboxed) {
      const next = new URLSearchParams(searchParams)
      next.set(CHECKLIST_PARAM, '1')
      navigate(`/devtools?${next.toString()}`)
      return
    }
    navigate(`/devtools?project_id=${projectId}&tab=setup`)
  }, [navigate, projectId, status, searchParams])

  // The SERVED status only. A thread running in the tab beside this already shows
  // everything; the control exists for the case where nobody is looking at it.
  const view = runRepoState(status, emptyThread())
  if (view.kind === 'hidden') return null

  // The rail used to mark the active surface with aria-current. It no longer can, so this
  // carries it — in a border as well as a word, because the rail's selected state was
  // never colour alone either.
  const here = searchParams.get('tab') === 'setup'
  const copy = POPOVER[view.kind] ?? RUNNING_COPY

  return (
    <Box position="relative" ref={rootRef} flexShrink={0}>
      <Tooltip label={view.name}>
        <Button
          ref={chipRef}
          variant="plain"
          // It is a button and it opens the thing it names, in EVERY state. A control that
          // sometimes navigates and sometimes opens a popover makes the person guess which
          // one they are about to get before they press it.
          onClick={openTab}
          aria-label={view.name}
          aria-current={here ? 'page' : undefined}
          borderRadius="6px"
          px="10px"
          py="3px"
          h="auto"
          minH="auto"
          fontSize="11px"
          fontWeight={600}
          // 1.35: the inherited 1.5 stands the pill a clear 4px taller than it should be.
          lineHeight="1.35"
          letterSpacing="0.04em"
          display="inline-flex"
          alignItems="center"
          gap="6px"
          border="1px solid"
          // It reads as a BUTTON, not a status pill: a real border and the surface ground,
          // because it starts something. The state lives in the dot beside the label, not in
          // a tinted background that would make it look like a badge again.
          borderColor={here ? 'accent.solid' : 'border.default'}
          bg="bg.surface"
          color="fg.default"
        >
          <Box as="span" display="inline-flex" alignItems="center">
            <Glyph kind={view.glyph} tone={view.tone} />
          </Box>
          <Text as="span" fontSize="inherit" fontWeight="inherit" lineHeight="inherit" color="inherit">{view.label}</Text>
        </Button>
      </Tooltip>
      {open && (
        <Box
          position="absolute"
          top="calc(100% + 8px)"
          left="0"
          zIndex={70}
          w="300px"
          textAlign="left"
          bg="bg.surface"
          border="1px solid"
          borderColor="border.default"
          borderRadius="10px"
          boxShadow="0 6px 24px rgba(0,0,0,0.18)"
          px="14px"
          py="13px"
          role="dialog"
          aria-label="Setting up how to run this project"
        >
          {/* The age line that used to sit here read `agoText(Date.now() / 1000)`, which is
              "last update just now" forever, whatever the run is doing. This control polls
              a status endpoint and never sees a frame, so it has no last-frame timestamp to
              feed it — and a liveness claim nothing measured is worse than no line. The
              real one lives under the trace in the tab, where the frames arrive. */}
          <Text fontSize="13px" fontWeight={600} color="fg.default">{copy[0]}</Text>
          <Text fontSize="11px" color="fg.default" mt="8px" lineHeight="1.5">{copy[1]}</Text>
          <Flex gap="8px" mt="10px">
            <Button variant="outline" size="sm" onClick={openTab}>Open How to run →</Button>
          </Flex>
        </Box>
      )}
    </Box>
  )
}
