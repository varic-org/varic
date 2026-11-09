import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Flex, Text, Button, Skeleton } from '@varic/ui'
import { RefreshCw, TriangleAlert, X } from '@varic/ui/icons'
import { IconButton } from '../../design-system/components/IconButton'
import {
  MarkdownEditor, inlineMarkdownCommands,
  colors, TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal,
} from '../../design-system'
import { devtoolsService } from '../../services/devtoolsService'
import type { PlanDetail } from '../../services/devtoolsService'
import {
  BUILD_DIRTY_REASON, RESTORE_TITLE, conflictBody, conflictHeading, degradedCopy,
} from './planPaneCopy'
import { axiosMessage, extractError } from '../../utils/apiError'
import type { PlanConflict } from './planPaneCopy'

/**
 * The plan pane (docs/private/CHAT_MODES_V1_PLAN.md §5). A right-side pane in the SAME
 * slot mechanism ChangesPanel uses — appended last in DevToolsPage's fixed-slot
 * body so opening it never shifts a sibling and nothing remounts — and it borrows
 * ChangesPanel's header grammar (breadcrumb bar, close IconButton).
 *
 * THE PANE IS THE EDITOR. There is no view mode and no Edit button: opening it lands
 * in the editable document at full pane height. A read/edit toggle would be a mode
 * that exists only to be switched off — the plan is a working document, and the
 * cheapest way to say so is to never render it as anything else.
 *
 * BOXLESS body: the editor sits bare on the pane canvas — the toolbar
 * is a hairline rule, the source is flush with the pane padding. No bordered document
 * block: a box around the only thing in a container is chrome that says nothing.
 *
 * Save is explicit (SettingsTab's convention, never autosave) because saving is the
 * approval gesture, and **extraction reads saved bytes only** — so it states its refusal
 * while dirty rather than silently greying out.
 */
export function PlanPane({
  projectId,
  projectName,
  planId,
  title,
  ticketIds,
  building,
  onBuild,
  onClose,
}: {
  projectId: number
  /** Breadcrumb root. Empty until the project loads — the crumb then starts at Plans. */
  projectName: string
  planId: string
  /** The card's title, shown in the breadcrumb before the fetch lands so the pane
      never opens nameless. The fetched title wins once it arrives. */
  title: string
  /** Ticket ids a completed extraction produced from this plan (the wire calls it a Build). */
  ticketIds?: string[]
  /** An extract is in flight for this conversation. */
  building: boolean
  /** Called with the revision THIS PANE loaded — not the one the server happens to hold
      when the request lands. Build's "the plan changed since these drafts were made"
      guard is only real if the client says what it approved; a server that re-reads the
      revision one statement before checking it is comparing a value with itself. */
  onBuild: (planRevision: number, planContent: string) => void
  onClose: () => void
}) {
  const [plan, setPlan] = useState<PlanDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')

  // `saved` is what the server holds as far as we know; `draft` is what is in the editor.
  // Dirty is derived from the two, never tracked as its own flag — a restore that lands
  // byte-identical bytes is honestly NOT dirty, and a flag would claim otherwise.
  // `revision` is READ FROM `plan`, never mirrored into its own state. Every setPlan in
  // this file was immediately followed by setRevision from the SAME payload, so the two
  // could only ever agree — until a future setter forgot one, and then the pane would send
  // a stale base_revision to the very 409 guard it exists to honour. Contrast `saved`,
  // which genuinely diverges from `plan` after a Restore and so earns its own slot.
  const [saved, setSaved] = useState('')
  const [draft, setDraft] = useState('')

  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [showSaved, setShowSaved] = useState(false)
  const [restoring, setRestoring] = useState(false)
  const [conflict, setConflict] = useState<PlanConflict | null>(null)
  const [copied, setCopied] = useState(false)

  const reqRef = useRef(0)
  const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const copiedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => () => {
    if (savedTimer.current) clearTimeout(savedTimer.current)
    if (copiedTimer.current) clearTimeout(copiedTimer.current)
  }, [])

  const adopt = useCallback((data: PlanDetail) => {
    setPlan(data)
    setSaved(data.content)
    setDraft(data.content)
    setConflict(null)
    setSaveError('')
  }, [])

  const load = useCallback(() => {
    const req = ++reqRef.current
    setLoading(true)
    setLoadError('')
    devtoolsService.getPlan(planId, projectId)
      .then(data => {
        if (reqRef.current !== req) return
        adopt(data)
        setLoading(false)
      })
      .catch(err => {
        if (reqRef.current !== req) return
        setLoadError(extractError(err, axiosMessage(err) || 'We could not read this plan.'))
        setLoading(false)
      })
  }, [planId, projectId, adopt])

  useEffect(() => { load() }, [load])

  const dirty = !loading && !loadError && draft !== saved
  const busy = saving || restoring

  const flashSaved = useCallback(() => {
    setShowSaved(true)
    if (savedTimer.current) clearTimeout(savedTimer.current)
    savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
  }, [])

  const handleSave = useCallback(() => {
    if (!dirty || busy) return
    setSaving(true)
    setSaveError('')
    setConflict(null)
    // `saved` is what this pane LOADED — the baseline the server needs to tell a genuine
    // save from one that would overwrite an edit made in the user's editor.
    devtoolsService.updatePlan(planId, projectId, draft, plan?.revision ?? 0, saved)
      .then(data => {
        setPlan(data)
        setSaved(data.content)
        // The server is canonical on what it stored — adopt its bytes rather than
        // assuming our draft round-tripped unchanged.
        setDraft(data.content)
        flashSaved()
      })
      .catch(err => {
        const current = conflictBody(err)
        if (current) { setConflict(current); return }
        setSaveError(extractError(err, axiosMessage(err) || 'Could not save. Please try again.'))
      })
      .finally(() => setSaving(false))
    // `saved` IS a dependency: it is the baseline sent as `base_content`, and the whole
    // external-edit guard is only as good as that value. Omitting it let the callback
    // close over a stale baseline whenever `saved` moved without one of the others
    // moving too — which is exactly what Restore does. (PR #451 review 2)
  }, [dirty, busy, planId, projectId, draft, plan?.revision, saved, flashSaved])

  // Restore refills the editor from the model's original and leaves the pane DIRTY —
  // it is an edit like any other until Saved, so it can be backed out by closing the
  // pane or by editing over it. The revision the server reports becomes the new base.
  const handleRestore = useCallback(() => {
    if (busy) return
    setRestoring(true)
    setSaveError('')
    devtoolsService.restorePlan(planId, projectId)
      .then(data => {
        setPlan(data)
        setDraft(data.content)
        setConflict(null)
      })
      .catch(err => setSaveError(extractError(err, 'Could not restore the original. Please try again.')))
      .finally(() => setRestoring(false))
  }, [busy, planId, projectId])

  // Taking the newer version is a real discard, so the escape hatch comes first:
  // the user's own bytes go to the clipboard before anything is replaced.
  const copyDraft = useCallback(() => {
    navigator.clipboard?.writeText(draft).then(() => {
      setCopied(true)
      if (copiedTimer.current) clearTimeout(copiedTimer.current)
      copiedTimer.current = setTimeout(() => setCopied(false), 1500)
    }).catch(() => setSaveError('Could not reach the clipboard — select the text and copy it manually.'))
  }, [draft])

  const takeTheirs = useCallback(() => {
    if (!conflict) return
    adopt(conflict.plan)
  }, [conflict, adopt])

  const shownTitle = plan?.title || title
  // TWO sources, because they answer different halves of the question. `ticketIds` is
  // THIS session's Build and is the only one that knows WHICH tickets came out.
  // `plan.built` is the SERVER's fact and is the only one that survives a reload —
  // without it a reopened pane re-offered a Build the server would refuse with a 409,
  // which is a button that exists only to fail (found by the review-sweep over PR #451).
  const ownTicketIds = ticketIds ?? []
  const built = ownTicketIds.length > 0 || !!plan?.built
  const buildBlocked = dirty || busy
  const buildDisabled = building || loading || !!loadError

  const buildBtn = (
    <Button
      // Both halves of "what you approved": the counter AND the bytes. The counter alone
      // cannot see an external editor edit, which does not bump it.
      onClick={() => { if (!buildBlocked) onBuild(plan?.revision ?? 0, saved) }}
      disabled={buildDisabled}
      // aria-disabled, not `disabled`: an HTML-disabled button takes no hover and no
      // focus, so the sentence explaining WHY would be unreachable for exactly the
      // people who need it (the Review-chip / offline-mic precedent).
      aria-disabled={buildBlocked || undefined}
      aria-describedby={buildBlocked ? 'plan-build-reason' : undefined}
      title={buildBlocked ? BUILD_DIRTY_REASON : undefined}
      cursor={buildBlocked ? 'not-allowed' : undefined}
      opacity={buildBlocked ? 0.55 : undefined}
      h="30px" px="16px" fontSize="13px" fontWeight={600}
    >
      {building ? 'Extracting…' : 'Extract tickets'}
    </Button>
  )

  return (
    <Flex direction="column" flex="1" minH="0" minW="0" bg="bg.canvas" overflow="hidden" aria-label="Plan">
      {/* Breadcrumb bar — ChangesPanel's header grammar. */}
      <Flex align="center" gap="6px" minH="36px" px="14px" flexShrink={0}
        bg="bg.subtle" borderBottom="1px solid" borderColor="border.subtle">
        {projectName && (
          <>
            <Text fontSize="12px" color="fg.muted" whiteSpace="nowrap">{projectName}</Text>
            <Text fontSize="12px" color="fg.muted" opacity={0.6} aria-hidden="true">›</Text>
          </>
        )}
        <Text fontSize="12px" color="fg.muted" whiteSpace="nowrap">Plans</Text>
        <Text fontSize="12px" color="fg.muted" opacity={0.6} aria-hidden="true">›</Text>
        <Text fontSize="12px" fontWeight={600} color="fg.default" whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis">
          {shownTitle}
        </Text>
        <Box ml="auto" flexShrink={0}>
          <IconButton
            aria-label="Close plan"
            title={dirty ? 'Close plan — your unsaved edits are discarded' : 'Close plan'}
            onClick={onClose}
          >
            <X size={15} />
          </IconButton>
        </Box>
      </Flex>

      {/* Actions — the hairline rule the boxless body sits under. */}
      <Flex direction="column" gap="8px" px="14px" py="8px" flexShrink={0}
        borderBottom="1px solid" borderColor="border.default">
        {plan?.degraded && (
          // Never hidden: a plan that isn't in the repo must say so, in a SENTENCE, next to
          // the button that acts on it. The machine token rides along as a data attribute —
          // reachable when someone is debugging a report, never on screen.
          <Flex align="flex-start" gap="8px" data-degraded-reason={plan.degraded_reason || ''}>
            <Box as="span" display="inline-flex" color="warning.solid" flexShrink={0} mt="2px" aria-hidden="true">
              <TriangleAlert size={13} />
            </Box>
            <Text fontSize="12px" color="fg.muted" lineHeight="1.45">
              {degradedCopy(plan.degraded_reason)}
            </Text>
          </Flex>
        )}

        {conflict && (
          // The honest 409: a teammate, another window, or the user's own editor wrote this
          // plan while the pane held older bytes. We never overwrite silently and we never
          // force — so the state says exactly WHICH of those happened, in the server's own
          // words, and offers both real moves.
          <Box borderLeft="3px solid" borderColor="warning.solid" pl="10px" py="2px" role="alert"
            data-conflict-reason={conflict.reason}>
            <Text fontSize="13px" fontWeight={650} color="fg.default" lineHeight="1.45">
              {conflictHeading(conflict)}
            </Text>
            {/* The SERVER's sentence, not a rewrite of it: on cloud it is the only place the
                teammate's name appears, and paraphrasing it here is how the name got lost. */}
            <Text fontSize="12px" color="fg.muted" lineHeight="1.5" mt="2px">
              {conflict.message
                || 'A newer version was saved while you were editing, so your Save was refused rather than overwriting it.'}
              {' '}Your edits are still in the editor — nothing was lost.
            </Text>
            <Flex align="center" gap="10px" mt="8px" wrap="wrap">
              {/* Safety first, literally: loading their version discards this editor's
                  bytes, so the way to keep them is offered before the button that drops them. */}
              <Button variant="ghost" h="26px" px="12px" fontSize="12px" onClick={copyDraft}>
                {copied ? 'Copied ✓' : 'Copy my edits'}
              </Button>
              <Button variant="ghost" h="26px" px="12px" fontSize="12px" onClick={takeTheirs}>
                Load the newer version
              </Button>
              <Button variant="ghost" h="26px" px="12px" fontSize="12px" onClick={() => setConflict(null)}>
                Keep editing
              </Button>
            </Flex>
          </Box>
        )}

        {saveError && (
          <Text fontSize="12px" color="danger.solid" lineHeight="1.45" role="alert">{saveError}</Text>
        )}

        <Flex align="center" gap="10px" wrap="wrap">
          {/* Quiet, and on the left — Restore is a way back, never a call to action. */}
          <Button
            variant="ghost" h="26px" px="8px" fontSize="12px" fontWeight={400} color="fg.muted"
            onClick={handleRestore}
            disabled={loading || !!loadError || busy}
            title={RESTORE_TITLE}
          >
            {restoring ? 'Restoring…' : 'Restore original'}
          </Button>

          <Flex align="center" gap="10px" ml="auto" wrap="wrap">
            {dirty && !saving && (
              <Text fontSize="13px" color="accent.solid">unsaved changes</Text>
            )}
            {showSaved && !dirty && (
              <Text fontSize="13px" color="success.solid">Saved ✓</Text>
            )}
            {dirty && (
              <Button onClick={handleSave} disabled={busy}
                h="30px" px="16px" fontSize="13px" fontWeight={600}>
                {saving ? 'Saving…' : 'Save'}
              </Button>
            )}
            {built ? (
              <Text fontSize="13px" fontStyle="italic" color="accent.solid">
                {ownTicketIds.length > 0
                  /* This session made them, so it can name them. */
                  ? `Tickets created → ${ownTicketIds.join(' · ')}`
                  /* The server says built but this session did not do it (a reload, or
                     another window). Claiming ids we do not have would be a guess. */
                  : 'Already built — see the board for its tickets'}
              </Text>
            ) : buildBlocked ? (
              <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
                <TooltipTrigger asChild>{buildBtn}</TooltipTrigger>
                <Portal>
                  <TooltipPositioner>
                    <TooltipContent
                      bg={colors.cardBg} color={colors.text}
                      border={`1px solid ${colors.border}`} borderRadius="6px"
                      px="10px" py="6px" fontFamily="body" fontSize="12px" maxW="240px"
                      boxShadow="0 4px 12px rgba(0,0,0,0.28)"
                    >
                      {BUILD_DIRTY_REASON}
                    </TooltipContent>
                  </TooltipPositioner>
                </Portal>
              </TooltipRoot>
            ) : (
              <>
                {buildBtn}
                <Text fontSize="11px" color="fg.muted">
                  Opens the ticket draft — you pick what gets created.
                </Text>
              </>
            )}
          </Flex>
        </Flex>

        {/* The refusal, readable by a screen reader whether or not the tooltip is open. */}
        {buildBlocked && !built && (
          <Box as="span" id="plan-build-reason" position="absolute" w="1px" h="1px" m="-1px"
            p="0" overflow="hidden" border="0" css={{ clip: 'rect(0 0 0 0)', whiteSpace: 'nowrap' }}>
            {BUILD_DIRTY_REASON}
          </Box>
        )}
      </Flex>

      {/* Body — the editor IS the body. Full height, its own scroll container, so the
          transcript never grows a nested scrollbar. */}
      <Box flex="1" minH="0" px="14px" py={loading || loadError ? '12px' : '0'} overflowY={loading || loadError ? 'auto' : 'hidden'}>
        {loading ? (
          <Box aria-busy="true" aria-label="Loading the plan">
            {['40%', '90%', '82%', '60%', '30%', '88%', '74%'].map((w, i) => (
              <Skeleton key={i} h="12px" w={w} mb="10px" />
            ))}
          </Box>
        ) : loadError ? (
          <Flex direction="column" align="flex-start" gap="10px">
            <Text fontSize="14px" fontWeight={650} color="fg.default">This plan couldn’t be loaded</Text>
            <Text fontSize="12px" color="fg.muted" lineHeight="1.5">{loadError}</Text>
            <Button variant="ghost" h="28px" px="14px" fontSize="13px" onClick={load}>
              <RefreshCw size={13} /> Try again
            </Button>
          </Flex>
        ) : (
          // BOXLESS: the shared MarkdownEditor (the Knowledge tab's editor, same
          // inline-only toolbar) stripped of its document chrome — the toolbar becomes a
          // hairline row and the source runs flush with the pane's padding. The toolbar is
          // inline-only for a load-bearing reason: Build parses the plan's `##` sections,
          // so a heading button would let a formatting click break the Build contract.
          <Box
            h="100%" minH="0"
            css={{
              '& > div': { height: '100%' },
              '& .w-md-editor': {
                background: 'transparent',
                boxShadow: 'none',
                border: 'none',
                borderRadius: 0,
                height: '100%',
                // The library pins the source font with `!important` off this variable —
                // overriding the variable is the only way in that doesn't need a second
                // `!important`, and it keeps the textarea and its highlight <pre> in step.
                '--md-editor-font-family': 'var(--chakra-fonts-mono)',
              },
              '& .w-md-editor-toolbar': {
                background: 'transparent',
                borderBottom: '1px solid',
                borderColor: 'border.default',
                padding: '4px 0',
                borderRadius: 0,
              },
              '& .w-md-editor-content': { background: 'transparent' },
              // Font metrics go on the shared parent of the textarea and its highlight
              // <pre> — set on either alone they drift apart and the caret lies.
              // mdeditor.css ships these two as `!important` (it has to — the textarea and
              // the highlight <pre> must agree to the pixel or the caret sits off the
              // glyphs). Matching `!important` is the only thing that beats it.
              // Both selectors, both values, in px: the textarea's caret rides on the
              // highlight <pre>'s metrics, so a unitless line-height (resolved against two
              // different font-sizes) would drift them apart a line at a time.
              '& .w-md-editor-text, & .w-md-editor-text-pre > code': {
                fontSize: '12px !important',
                lineHeight: '20px !important',
              },
              '& .w-md-editor-text': { padding: '12px 0' },
            }}
          >
            <MarkdownEditor
              value={draft}
              height="100%"
              preview="edit"
              visibleDragbar={false}
              commands={inlineMarkdownCommands}
              extraCommands={[]}
              onChange={v => setDraft(v ?? '')}
              textareaProps={{
                'aria-label': 'Plan markdown source',
                spellCheck: false,
                onKeyDown: (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
                  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); handleSave() }
                },
              }}
            />
          </Box>
        )}
      </Box>
    </Flex>
  )
}
