import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useLocation } from 'react-router-dom'
import { MessageSquarePlus, Mic, Square, X, Check } from '@varic/ui/icons'
import { Box, Flex, Text, Button, Textarea, Checkbox, Tooltip } from '@varic/ui'
import { colors } from './design-system'
import { feedbackService, type FeedbackType } from './services/feedbackService'
import { useVoiceDictation } from './hooks/useVoiceDictation'
import { useCloudSession } from './auth/CloudSessionContext'

const TYPES: { value: FeedbackType; label: string }[] = [
  { value: 'issue', label: 'Issue' },
  { value: 'idea', label: 'Idea' },
  { value: 'improvement', label: 'Improvement' },
]

const MARGIN = 12
const POP_W = 340

// ONE spelling of the slot id, exported for Nav. A slot that silently never matches is
// a feedback button nobody can find.
export const FEEDBACK_SLOT_ID = 'varic-feedback-slot'


// Global, non-blocking feedback widget: a floating button that opens an in-place popover.
// No routing, no backdrop — the user never leaves the page or loses work. Mounted once in
// App.tsx alongside the Debug drawer.
export default function FeedbackWidget() {
  const { pathname } = useLocation()
  const cloudSession = useCloudSession()
  const [open, setOpen] = useState(false)
  const [type, setType] = useState<FeedbackType>('issue')
  const [body, setBody] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<
    { kind: 'sent'; id: number; withLogs: boolean } | { kind: 'partial'; id: number } | null
  >(null)
  const [error, setError] = useState<string | null>(null)
  const voice = useVoiceDictation(setBody)

  // Desktop-only "Attach app logs". Default follows type (checked for 'issue') until the
  // user manually toggles it, then their choice sticks.
  const isDesktop = typeof window !== 'undefined' && !!window.varic
  const [attachTouched, setAttachTouched] = useState(false)
  const [attachLogs, setAttachLogs] = useState(() => type === 'issue')
  useEffect(() => {
    if (!attachTouched) setAttachLogs(type === 'issue')
  }, [type, attachTouched])

  const close = () => { setOpen(false); setResult(null); setError(null) }

  // Nav mounts after this widget on first paint, so poll briefly rather than miss the
  // slot and render no trigger at all.
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  useEffect(() => {
    const find = () => setSlot(document.getElementById(FEEDBACK_SLOT_ID))
    find()
    const t = window.setInterval(find, 250)
    return () => window.clearInterval(t)
  }, [])

  // Draggable FAB: per-move updates go through CSS vars on the element (no re-renders);
  // React state only tracks the mode switches (custom position exists / drag in flight).
  const fabRef = useRef<HTMLButtonElement>(null)
  const popRef = useRef<HTMLDivElement>(null)
  const [placement, setPlacement] = useState<{ left: number; top?: number; bottom?: number }>({ left: 0 })

  // Placement guards the anchored edge at open time; the far edge needs the rendered
  // height, so measure and shift (never flip) if the popover leaves the viewport.
  useLayoutEffect(() => {
    if (!open) return
    const el = popRef.current
    if (!el) return
    const r = el.getBoundingClientRect()
    if (r.top >= MARGIN && r.bottom <= window.innerHeight - MARGIN) return
    const limit = window.innerHeight - MARGIN - r.height
    setPlacement(p => {
      if (p.bottom !== undefined) {
        const bottom = Math.max(Math.min(p.bottom, limit), MARGIN)
        return bottom === p.bottom ? p : { ...p, bottom }
      }
      if (p.top !== undefined) {
        const top = Math.max(Math.min(p.top, limit), MARGIN)
        return top === p.top ? p : { ...p, top }
      }
      return p
    })
  }, [open, placement, result, error])

  // An open popover's placement is a snapshot of the FAB rect; if the viewport resizes or
  // the debug drawer moves the default-mode FAB, close it rather than drift (placement is
  // recomputed fresh at every open).
  useEffect(() => {
    if (!open) return
    const drawerH = document.body.style.getPropertyValue('--debug-drawer-h')
    const onMove = () => close()
    window.addEventListener('resize', onMove)
    const mo = new MutationObserver(() => {
      if (document.body.style.getPropertyValue('--debug-drawer-h') !== drawerH) close()
    })
    mo.observe(document.body, { attributes: true, attributeFilter: ['style'] })
    return () => {
      window.removeEventListener('resize', onMove)
      mo.disconnect()
    }
  }, [open])

  // Not on the login screen (unauthenticated → feedback would fail), and not while the
  // route gate is still probing — the bubble would float alone on an empty canvas.
  //
  // /devtools IS included, deliberately. A `pathname.startsWith('/devtools')` suppression
  // arrived in ae14bdb9 ("bug fixes") with no stated reason, and it took the FAB off every
  // screen anyone actually works on — leaving the product with no in-app bug-report channel
  // exactly where bugs are met. That matters more than usual here: `/sync-feedback` reports
  // come from OTHER testers' machines, so a surface with no FAB is a surface whose bugs are
  // never heard about. Restored by the review-sweep over PR #451. If the motivation was the
  // bubble overlapping the composer, the fix is where it sits (it is drag-positioned and
  // persisted) — not removing the channel.
  if (pathname === '/login' || cloudSession === undefined) return null

  const busy = submitting || voice.isRecording || voice.isTranscribing


  // <5px of movement is a click (popover toggle); beyond that it's a drag and the click is consumed.

  // Shared end-of-drag cleanup, also wired to pointercancel / lostpointercapture.



  // Popover placement is computed at open time from the FAB rect: flip above/below and
  // left/right-align by which viewport half the FAB center sits in, then clamp horizontally.
  const onFabClick = () => {
    if (open) {
      close()
      return
    }
    const el = fabRef.current
    if (!el) return
    const r = el.getBoundingClientRect()
    // Measured off the REAL rect: the trigger is a 15px icon in the bar now, not a 48px
    // puck, so a hard-coded size would misjudge which half of the viewport it sits in.
    const above = r.top + r.height / 2 > window.innerHeight / 2
    const alignRight = r.left + r.width / 2 > window.innerWidth / 2
    const left = Math.max(Math.min(alignRight ? r.right - POP_W : r.left, window.innerWidth - POP_W - MARGIN), MARGIN)
    setPlacement(above
      ? { left, bottom: Math.max(window.innerHeight - r.top + 14, MARGIN) }
      : { left, top: Math.max(r.bottom + 14, MARGIN) })
    setOpen(true)
  }

  // Keyboard move: Arrow = 10px, Shift+Arrow = 50px, same clamp, persisted per move.

  // Submit the feedback. On desktop with "Attach app logs" checked, first pull the
  // gzipped log bundle over IPC and ride it on the SAME feedback POST (atomic). If the
  // bundle READ fails, still post the report WITHOUT logs and surface the partial state.
  const runSubmit = async () => {
    const text = body.trim()
    if (!text || busy) return
    const wantLogs = isDesktop && attachLogs
    // Offline: skip the attempt entirely (the POST would fail anyway); tell the user.
    if (wantLogs && !navigator.onLine) {
      setError("You're offline — logs not sent. Retry when connected.")
      return
    }
    setSubmitting(true)
    setError(null)
    setResult(null)

    let logs: string | undefined
    let bundleFailed = false
    if (wantLogs) {
      try {
        const b = await window.varic!.getLogBundle()
        if (b.ok && b.data) logs = b.data
        else bundleFailed = true
      } catch {
        bundleFailed = true
      }
    }

    try {
      const { id } = await feedbackService.submit({
        type,
        body: text,
        source: isDesktop ? 'desktop' : 'web',
        page: window.location.pathname,
        logs,
      })
      if (bundleFailed) {
        // Report saved; logs never made it. Keep `body` so "Retry logs" can re-send.
        setResult({ kind: 'partial', id })
      } else {
        const withLogs = !!logs
        setBody('')
        setResult({ kind: 'sent', id, withLogs })
        // Log-less feedback keeps the fast 1600ms auto-close; a logs-attached send
        // stays open with a persistent ref the user dismisses themselves.
        if (!withLogs) window.setTimeout(() => { setOpen(false); setResult(null) }, 1600)
      }
    } catch {
      setError('Could not send — please try again.')
    } finally {
      setSubmitting(false)
    }
  }

  const copyRef = (id: number) => { navigator.clipboard?.writeText(String(id)).catch(() => {}) }

  return (
    <>
      {open && (
        <Box
          ref={popRef}
          position="fixed" left={`${placement.left}px`} zIndex="modal" w="340px" maxW="calc(100vw - 24px)"
          top={placement.top !== undefined ? `${placement.top}px` : undefined}
          bottom={placement.bottom !== undefined ? `${placement.bottom}px` : undefined}
          bg={colors.cardBg} border={`1px solid ${colors.border}`} borderRadius="12px"
          boxShadow="0 12px 40px rgba(0,0,0,0.32)" overflow="hidden" fontFamily="body"
        >
          {result ? (
            result.kind === 'sent' && result.withLogs ? (
              <Flex direction="column" align="center" gap="10px" px="16px" py="24px" role="status" aria-live="polite">
                <Flex align="center" gap="8px">
                  <Box
                    w="20px" h="20px" borderRadius="full" bg={colors.accent} color={colors.bg}
                    display="flex" alignItems="center" justifyContent="center" flexShrink={0}
                  >
                    <Check size={13} />
                  </Box>
                  <Text fontSize="14px" color={colors.text} userSelect="text">
                    Sent — logs attached · ref #{result.id}
                  </Text>
                </Flex>
                <Button
                  variant="plain" onClick={() => copyRef(result.id)}
                  fontSize="12px" fontWeight={600} color={colors.accent} cursor="pointer"
                >
                  Copy ref
                </Button>
              </Flex>
            ) : result.kind === 'sent' ? (
              <Flex align="center" justify="center" gap="8px" px="16px" py="28px" role="status" aria-live="polite">
                <Box
                  w="20px" h="20px" borderRadius="full" bg={colors.accent} color={colors.bg}
                  display="flex" alignItems="center" justifyContent="center" flexShrink={0}
                >
                  <Check size={13} />
                </Box>
                <Text fontSize="14px" color={colors.text}>Thanks — got it.</Text>
              </Flex>
            ) : (
              <Flex direction="column" align="center" gap="10px" px="16px" py="24px" role="status" aria-live="polite">
                <Text fontSize="13px" color={colors.text} textAlign="center">Report sent, but logs didn&apos;t attach.</Text>
                <Button
                  variant="plain" onClick={runSubmit} disabled={submitting}
                  fontSize="12px" fontWeight={600} color={colors.accent}
                  cursor={submitting ? 'not-allowed' : 'pointer'}
                >
                  {submitting ? 'Sending…' : 'Retry logs'}
                </Button>
              </Flex>
            )
          ) : (
            <>
              <Flex
                align="center" justify="space-between" px="14px" py="10px"
                borderBottom={`1px solid ${colors.border}`}
              >
                <Text fontSize="13px" fontWeight={600} color={colors.text}>Send feedback</Text>
                <Button
                  variant="plain" onClick={close} aria-label="Close feedback"
                  color={colors.muted} px="4px" cursor="pointer"
                  display="flex" alignItems="center"
                >
                  <X size={15} />
                </Button>
              </Flex>

              <Flex gap="6px" px="14px" pt="12px">
                {TYPES.map(t => {
                  const active = type === t.value
                  return (
                    <Button
                      key={t.value} variant="plain" onClick={() => setType(t.value)}
                      flex="1" h="28px" borderRadius="6px" fontSize="12px" fontWeight={600}
                      border={`1px solid ${active ? colors.accent : colors.border}`}
                      bg={active ? `${colors.accent}18` : 'transparent'}
                      color={active ? colors.accent : colors.muted} cursor="pointer"
                    >
                      {t.label}
                    </Button>
                  )
                })}
              </Flex>

              <Box px="14px" pt="10px">
                <Box borderRadius="8px" border={`1px solid ${colors.border}`} bg={colors.bg} overflow="hidden">
                  <Textarea
                    value={body}
                    onChange={e => setBody(e.target.value)}
                    placeholder="What's working, what's missing, what's broken…"
                    rows={4} resize="none" aria-label="Feedback message"
                    width="100%" minH="88px" maxH="180px" overflowY="auto"
                    fontFamily="body" fontSize="13px" lineHeight="1.5" p="10px 12px"
                    border="none" borderRadius={0} bg="transparent" color={colors.text}
                    _focusVisible={{ borderColor: 'transparent', boxShadow: 'none' }}
                  />
                  <Flex align="center" px="8px" py="6px" gap="8px">
                    <Button
                      variant="plain" onClick={() => voice.toggle(body)}
                      disabled={voice.isTranscribing}
                      aria-label={voice.isRecording ? 'Stop recording' : 'Start voice input'}
                      w="26px" h="26px" borderRadius="6px" flexShrink={0}
                      border={`1px solid ${voice.isRecording || voice.micError ? colors.riskOff : colors.border}`}
                      bg={voice.isRecording ? `${colors.riskOff}18` : 'transparent'}
                      color={voice.isRecording || voice.micError ? colors.riskOff : colors.muted}
                      cursor={voice.isTranscribing ? 'not-allowed' : 'pointer'}
                      display="flex" alignItems="center" justifyContent="center"
                    >
                      {voice.isTranscribing
                        ? <Box w="11px" h="11px" border={`1.5px solid ${colors.border}`} borderTopColor={colors.accent} borderRadius="full" animation="spin 0.7s linear infinite" />
                        : voice.isRecording ? <Square size={11} fill="currentColor" /> : <Mic size={14} />}
                    </Button>
                    <Text fontSize="11px" color={colors.muted}>
                      {voice.isRecording ? 'Listening…' : voice.isTranscribing ? 'Transcribing…' : 'or speak'}
                    </Text>
                  </Flex>
                </Box>
              </Box>

              {isDesktop && (
                <Box px="14px" pt="12px">
                  <Checkbox
                    checked={attachLogs}
                    onChange={(v) => { setAttachTouched(true); setAttachLogs(v) }}
                    label={
                      <Box>
                        <Text fontSize="13px" color={colors.text}>Attach app logs</Text>
                        <Text fontSize="11px" color={colors.muted}>Sends recent app logs so we can reproduce this issue.</Text>
                      </Box>
                    }
                  />
                </Box>
              )}

              {(error || voice.micError) && (
                <Text px="14px" pt="8px" fontSize="12px" color={colors.riskOff} aria-live="assertive">
                  {error || voice.micError}
                </Text>
              )}

              <Flex px="14px" py="12px" justify="flex-end">
                <Button
                  variant="plain" onClick={runSubmit} disabled={!body.trim() || busy}
                  h="30px" px="14px" borderRadius="7px" fontSize="13px" fontWeight={600}
                  bg={!body.trim() || busy ? colors.border : colors.accent}
                  color={!body.trim() || busy ? colors.muted : colors.bg}
                  cursor={!body.trim() || busy ? 'not-allowed' : 'pointer'}
                >
                  {submitting ? 'Sending…' : 'Send'}
                </Button>
              </Flex>
            </>
          )}
        </Box>
      )}

      {/* THE TRIGGER LIVES IN THE TOP BAR, portaled into the slot Nav renders beside the
          live-service-log toggle. It was a draggable floating puck
          that sat over the app on every screen; one row of icons is one place to look, and
          nothing has to be moved out of the way to read what is underneath.

          Portaled rather than rendered by Nav so the PANEL and all of its state stay here —
          Nav would otherwise own submission, voice dictation and the log-bundle attach.
          No slot (a screen with no top bar) simply means no trigger. */}
      {slot && createPortal(
        <Tooltip label="Send feedback">
          <Button
            ref={fabRef} variant="plain" onClick={onFabClick} aria-label="Send feedback"
            aria-pressed={open}
            // Same metrics as the Bug toggle it sits beside — a different size here would
            // read as a different KIND of control.
            px="8px" py="4px" borderRadius="6px"
            display="flex" alignItems="center"
            color={open ? colors.text : colors.muted}
            bg={open ? colors.sectionBg : 'transparent'}
            _hover={{ color: colors.text, bg: colors.sectionBg }}
          >
            <MessageSquarePlus size={15} />
          </Button>
        </Tooltip>,
        slot,
      )}
    </>
  )
}
