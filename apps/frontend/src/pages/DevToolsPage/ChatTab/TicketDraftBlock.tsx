import React, { useEffect, useId, useRef, useState } from 'react'
import { Box, Flex, Text, Input, Textarea, Button } from '@varic/ui'
import { colors } from '../../../design-system'
import { devtoolsService } from '../../../services'
import { STREAMS_CHANGED, type ExtractedTicket, type TicketBatchProblem } from '../../../services/devtoolsService'

// ─── Ticket draft block ───────────────────────────────────────────────────────

// Shared style props for the draft edit inputs/textareas (replaces the old
// draftInputStyle object): 13px, 5px/8px pad, 5px radius, page-bg fill.
const draftFieldProps = {
  fontFamily: 'body',
  fontSize: '13px',
  height: 'auto',
  px: '8px',
  py: '5px',
  borderRadius: '5px',
  border: `1px solid ${colors.border}`,
  bg: colors.bg,
  color: colors.text,
  width: '100%',
} as const

// `detail` is a plain string on most rejections, but the Build race's 409 sends a
// STRUCTURED detail ({error, plan_id, revision, tickets}) so the loser can be told
// which tickets the winner made. Handing that object straight to setError would
// throw at render ("Objects are not valid as a React child") — i.e. the honest
// message the server went to the trouble of writing would surface as a blank
// screen. Narrow it to the one human-readable field.
function createErrorText(e: unknown): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail === 'object') {
    const { error } = detail as { error?: unknown }
    if (typeof error === 'string' && error) return error
  }
  return 'Failed to create tickets. Please try again.'
}

/** A server problem bound to the DRAFT it belongs to. The server indexes the array it was
    SENT (the checked selection), which is not the draft list whenever anything is unchecked,
    so the index is translated once here rather than at every read site. `index` is null for a
    problem about the batch as a whole (a cycle, a shipped stream) — nothing to mark. */
type DraftProblem = { index: number | null; problem: TicketBatchProblem }

// Typing an id is typing; a check per keystroke would be one request per character and a
// marked chip that flickers while the user is still writing the id.
const VALIDATE_DEBOUNCE_MS = 300

export const TicketDraftBlock = React.memo(function TicketDraftBlock({
  tickets,
  conversationId,
  projectId,
  planId,
  planRevision,
  planContent,
  onCreated,
}: {
  tickets: ExtractedTicket[]
  conversationId: string
  projectId: number
  /** Set when this draft came from a plan's Build — carries the provenance through
      to creation, which is where the server stamps the plan built. */
  planId?: string
  /** The revision the plan pane was showing when Build was pressed — the server
      refuses the stamp if the plan has moved since. */
  planRevision?: number
  /** The plan document the human approved — the bytes half of R140's promise. */
  planContent?: string
  onCreated: (ids: string[]) => void
}) {
  const [drafts, setDrafts]       = useState<ExtractedTicket[]>(() => tickets.map(t => ({ ...t })))
  const [checked, setChecked]     = useState<Set<number>>(() => new Set(tickets.map((_, i) => i)))
  const [expanded, setExpanded]   = useState<number | null>(null)
  const [creating, setCreating]   = useState(false)
  const [error, setError]         = useState<string | null>(null)
  const [criterionInputs, setCriterionInputs] = useState<string[]>(() => tickets.map(() => ''))
  const [prereqInputs, setPrereqInputs]       = useState<string[]>(() => tickets.map(() => ''))
  const [problems, setProblems]   = useState<DraftProblem[]>([])
  const reasonId = useId()
  // A key the workstream's chat wrote, while the workstream implements none: one click links it.
  const offer = tickets.find(t => t.issue_offer && t.issue_key)?.issue_key ?? ''
  const [linked, setLinked] = useState<string | null>(null)
  const linkOffer = () => {
    setLinked('…')
    devtoolsService.linkChatIssue(conversationId, offer, projectId)
      .then(s => { setLinked(s.notice || `Linked ${offer} to this workstream.`); window.dispatchEvent(new Event(STREAMS_CHANGED)) })
      .catch(() => setLinked(null))
  }

  // ── Make itself visible on arrival ─────────────────────────────────────────
  // The draft is APPENDED to the end of the transcript, and the transcript only
  // follows appends while it is pinned to the live edge — which it usually is NOT,
  // because reading the plan that produced this draft scrolls you up. Result
  // (measured live 2026-08-21, app's own 1200x800 window): press "Extract tickets",
  // and the "Create N tickets" button lands at top 842 with innerHeight 800. The
  // primary CTA of the thing you just asked for is off-screen and the button reads
  // as a no-op.
  //
  // Re-pinning the transcript at click time is NOT enough on its own, and that is
  // the whole reason this lives here: the follow effect fires when the message
  // COUNT changes, which is before this block has laid out its rows, so it scrolls
  // to a scrollHeight that is ~one viewport short of final. The block knows its own
  // height only once it has mounted — so the block is what scrolls.
  //
  // `block: 'nearest'` so an already-visible draft is left exactly where it is, and
  // mount-only (no deps) so editing a row never yanks the view.
  const selfRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    selfRef.current?.scrollIntoView({ block: 'nearest', behavior: 'auto' })
  }, [])

  const checkedCount = checked.size

  // ── Pre-flight ─────────────────────────────────────────────────────────────
  // Whether this batch is creatable is knowable the MOMENT the drafts render: the lane and
  // every prerequisite are already on screen, and the server exposes the very checks
  // creation refuses from as a read-only route. Before this, the user learned their batch
  // was invalid only by pressing Create after reviewing four tickets, and the answer was one
  // flat sentence with nothing in it to click.
  //
  // Exactly the CHECKED drafts are sent, because that is what Create sends — so the answer
  // is about the batch that would actually be created, and unchecking an offending ticket
  // clears the block by itself.
  const selectedRef = useRef<{ draft: ExtractedTicket; index: number }[]>([])
  selectedRef.current = drafts
    .map((draft, index) => ({ draft, index }))
    .filter(({ index }) => checked.has(index))
  // Only `local_id` and `prerequisites` can change the answer — re-running on every keystroke
  // in what_to_do would be a request per character about a field no rule reads.
  const validationKey = JSON.stringify(
    selectedRef.current.map(({ draft }) => [draft.local_id ?? '', draft.prerequisites]))

  useEffect(() => {
    const selected = selectedRef.current
    if (selected.length === 0) {
      setProblems([])
      return
    }
    const controller = new AbortController()
    const timer = setTimeout(() => {
      devtoolsService
        .validateTicketsBatch(conversationId, selected.map(s => s.draft), projectId, controller.signal)
        .then(found => setProblems(found.map(problem => ({
          index: problem.ticket_index == null
            ? null
            : selected[problem.ticket_index]?.index ?? null,
          problem,
        }))))
        // A pre-flight that cannot run must never take the button away: fall back to what
        // this always did — press Create and read the server's refusal.
        .catch(() => setProblems([]))
    }, VALIDATE_DEBOUNCE_MS)
    return () => { clearTimeout(timer); controller.abort() }
  }, [validationKey, conversationId, projectId])

  const problemsFor = (i: number) => problems.filter(p => p.index === i)
  const chipProblem = (i: number, prereq: string) => problems.find(
    p => p.index === i && p.problem.field === 'prerequisites' && p.problem.value === prereq)
  const batchProblems = problems.filter(p => p.index === null)
  const blocked = problems.length > 0
  // The reason is stated, never implied by a dead button. Ticket-scoped problems are already
  // printed on their own ticket, so this points there instead of repeating them.
  const blockedReason = batchProblems.length > 0
    ? batchProblems.map(p => p.problem.message).join(' ')
    : problems.length === 1
      ? 'One problem has to be fixed before these tickets can be created — it is marked above.'
      : `${problems.length} problems have to be fixed before these tickets can be created — they are marked above.`

  const toggleCheck = (i: number) => {
    setChecked(prev => {
      const next = new Set(prev)
      next.has(i) ? next.delete(i) : next.add(i)
      return next
    })
  }

  const updateDraft = (i: number, patch: Partial<ExtractedTicket>) =>
    setDrafts(prev => prev.map((d, idx) => idx === i ? { ...d, ...patch } : d))

  const addCriterion = (i: number) => {
    const val = criterionInputs[i].trim()
    if (!val) return
    updateDraft(i, { acceptance_criteria: [...drafts[i].acceptance_criteria, val] })
    setCriterionInputs(prev => prev.map((v, idx) => idx === i ? '' : v))
  }

  const removeCriterion = (i: number, ci: number) =>
    updateDraft(i, { acceptance_criteria: drafts[i].acceptance_criteria.filter((_, idx) => idx !== ci) })

  const addPrereq = (i: number) => {
    const val = prereqInputs[i].trim()
    if (!val || drafts[i].prerequisites.includes(val)) return
    updateDraft(i, { prerequisites: [...drafts[i].prerequisites, val] })
    setPrereqInputs(prev => prev.map((v, idx) => idx === i ? '' : v))
  }

  const removePrereq = (i: number, pi: number) =>
    updateDraft(i, { prerequisites: drafts[i].prerequisites.filter((_, idx) => idx !== pi) })

  const handleCreate = async () => {
    if (creating || checkedCount === 0 || blocked) return
    setCreating(true)
    setError(null)
    const selected = drafts.filter((_, i) => checked.has(i))
    try {
      const rows = await devtoolsService.createTicketsBatch(conversationId, selected, projectId, planId, planRevision, planContent)
      const ids = rows.map(r => r.id)
      try {
        await devtoolsService.createMessage(conversationId, 'success', `Tickets created: ${ids.join(', ')}`, projectId)
      } catch {
        // createMessage failure is non-blocking — ticket creation already succeeded
      }
      onCreated(ids)
    } catch (e: unknown) {
      setError(createErrorText(e))
      setCreating(false)
    }
  }

  return (
    <Box
      ref={selfRef}
      bg={colors.cardBg}
      border={`1px solid ${colors.border}`}
      borderRadius="10px"
      overflow="hidden"
      mb="10px"
    >
      {/* Header */}
      <Flex
        align="center"
        justify="space-between"
        px="14px"
        py="10px"
        borderBottom={`1px solid ${colors.border}`}
        bg={colors.sectionBg}
      >
        <Text fontFamily="body" fontSize="13px" fontWeight={600} color={colors.text}>
          {drafts.length} ticket{drafts.length !== 1 ? 's' : ''} extracted
        </Text>
        <Text fontFamily="body" fontSize="11px" color={colors.muted}>
          {checkedCount} selected
        </Text>
      </Flex>

      {/* Cards */}
      {drafts.map((draft, i) => {
        const isChecked  = checked.has(i)
        const isExpanded = expanded === i
        return (
          <Box key={i} borderBottom={i < drafts.length - 1 ? `1px solid ${colors.rowBorder}` : undefined}>
            {/* Card header row */}
            <Flex align="center" gap="10px" px="14px" py="10px">
              {/* Checkbox — bare 14px inline box; @varic/ui Checkbox wraps in a
                  label w/ gap + mt:3px that would shift it and break this single row */}
              {/* eslint-disable-next-line react/forbid-elements -- see note above */}
              <input
                type="checkbox"
                checked={isChecked}
                onChange={() => toggleCheck(i)}
                // eslint-disable-next-line react/forbid-dom-props -- raw checkbox; accentColor/size has no Chakra-prop equivalent here
                style={{ accentColor: colors.accent, width: '14px', height: '14px', flexShrink: 0, cursor: 'pointer' }}
              />
              {/* What to do (truncated) */}
              <Text
                fontFamily="body"
                fontSize="13px"
                lineHeight="1.45"
                color={isChecked ? colors.text : colors.muted}
                flex="1"
                // A flex item's default `min-width: auto` refuses to shrink below its
                // CONTENT, so `flex: 1` alone left a long ticket wider than the pane and
                // `overflow: hidden` never engaged — the row ran off the screen instead of
                // clipping. minW=0 is what lets this column actually give way.
                minW={0}
                // WRAP, don't ellipsis on one line: an extracted ticket's first line is a
                // whole sentence ("Fix CSS nesting syntax in src/pages/Login.css. Lines
                // 39–56 …") and one truncated line tells you the file but not the problem.
                // Clamped at 2 so the list stays scannable and a long ticket cannot push
                // the row to any height it likes; the ▼ toggle still shows all of it.
                overflow="hidden"
                css={{
                  display: '-webkit-box',
                  WebkitBoxOrient: 'vertical',
                  WebkitLineClamp: 2,
                  overflowWrap: 'anywhere',
                }}
                opacity={isChecked ? 1 : 0.5}
              >
                {draft.what_to_do.split('\n')[0]}
              </Text>
              {/* Expand toggle */}
              <Button
                variant="plain"
                onClick={() => setExpanded(isExpanded ? null : i)}
                fontFamily="body"
                fontSize="11px"
                color={colors.muted}
                cursor="pointer"
                flexShrink={0}
                px="4px"
                py="2px"
              >
                {isExpanded ? '▲' : '▼'}
              </Button>
            </Flex>

            {/* The guidance belongs to THIS ticket, so it sits on it — not in a page-level
                banner the user has to map back onto four cards. Rendered whether or not the
                card is expanded, because a marked chip inside a collapsed card is invisible. */}
            {problemsFor(i).map((p, pi) => (
              <Text key={pi} fontFamily="body" fontSize="12px" lineHeight="1.5"
                    color={colors.riskOff} px="14px" pb="8px" pl="38px">
                {p.problem.message}
              </Text>
            ))}

            {/* Expanded edit area */}
            {isExpanded && (
              <Box px="14px" pb="14px" pt="2px">
                {/* What to do */}
                <Box mb="10px">
                  <Text fontFamily="body" fontSize="10px" fontWeight={600} color={colors.muted} mb="4px" textTransform="uppercase" letterSpacing="0.08em">What to do</Text>
                  <Textarea
                    {...draftFieldProps}
                    value={draft.what_to_do}
                    onChange={e => updateDraft(i, { what_to_do: e.target.value })}
                    minH="60px"
                    resize="vertical"
                    lineHeight="1.5"
                  />
                </Box>
                {/* Acceptance criteria */}
                <Box mb="10px">
                  <Text fontFamily="body" fontSize="10px" fontWeight={600} color={colors.muted} mb="4px" textTransform="uppercase" letterSpacing="0.08em">Acceptance criteria</Text>
                  {draft.acceptance_criteria.map((c, ci) => (
                    <Flex key={ci} align="center" gap="6px" mb="4px">
                      <Input
                        {...draftFieldProps}
                        flex={1}
                        value={c}
                        onChange={e => updateDraft(i, { acceptance_criteria: draft.acceptance_criteria.map((x, xi) => xi === ci ? e.target.value : x) })}
                      />
                      <Button variant="plain" onClick={() => removeCriterion(i, ci)} color={colors.muted} cursor="pointer" fontSize="14px" px="2px">✕</Button>
                    </Flex>
                  ))}
                  <Flex gap="6px">
                    <Input
                      {...draftFieldProps}
                      flex={1}
                      value={criterionInputs[i]}
                      onChange={e => setCriterionInputs(prev => prev.map((v, idx) => idx === i ? e.target.value : v))}
                      onKeyDown={e => e.key === 'Enter' && addCriterion(i)}
                      placeholder="Add criterion…"
                    />
                    <Button variant="plain" onClick={() => addCriterion(i)} fontFamily="body" fontSize="11px" px="10px" py="4px" borderRadius="5px" border={`1px solid ${colors.border}`} bg={colors.rowHover} color={colors.text} cursor="pointer">Add</Button>
                  </Flex>
                </Box>
                {/* Prerequisites */}
                <Box mb="10px">
                  <Text fontFamily="body" fontSize="10px" fontWeight={600} color={colors.muted} mb="4px" textTransform="uppercase" letterSpacing="0.08em">Prerequisites</Text>
                  <Flex gap="6px" mb="6px" wrap="wrap">
                    {draft.prerequisites.map((p, pi) => {
                      // The offending chip is marked, and its accessible name STATES the
                      // problem — a colour alone tells a screen-reader user nothing, and the
                      // ✕ that fixes it is right here. role="group" is what makes the label
                      // announced; without a role, aria-label on a div is dropped.
                      const bad = chipProblem(i, p)
                      return (
                        <Flex key={pi} align="center" gap="4px" px="8px" py="2px" borderRadius="20px"
                              role={bad ? 'group' : undefined}
                              aria-label={bad ? `Prerequisite ${p} — ${bad.problem.message}` : undefined}
                              bg={bad ? colors.riskOffLight : colors.rowHover}
                              border={`1px solid ${bad ? colors.riskOff : colors.border}`}>
                          <Text fontFamily="mono" fontSize="11px" color={bad ? colors.riskOff : colors.text}>{p}</Text>
                          <Button variant="plain" aria-label={`Remove prerequisite ${p}`}
                                  onClick={() => removePrereq(i, pi)}
                                  color={bad ? colors.riskOff : colors.muted}
                                  cursor="pointer" fontSize="11px" px="2px">✕</Button>
                        </Flex>
                      )
                    })}
                  </Flex>
                  <Flex gap="6px">
                    <Input
                      {...draftFieldProps}
                      flex={1}
                      value={prereqInputs[i]}
                      onChange={e => setPrereqInputs(prev => prev.map((v, idx) => idx === i ? e.target.value : v))}
                      onKeyDown={e => e.key === 'Enter' && addPrereq(i)}
                      placeholder="e.g. S7-001"
                    />
                    <Button variant="plain" onClick={() => addPrereq(i)} fontFamily="body" fontSize="11px" px="10px" py="4px" borderRadius="5px" border={`1px solid ${colors.border}`} bg={colors.rowHover} color={colors.text} cursor="pointer">Add</Button>
                  </Flex>
                </Box>
                {/* Notes */}
                <Box>
                  <Text fontFamily="body" fontSize="10px" fontWeight={600} color={colors.muted} mb="4px" textTransform="uppercase" letterSpacing="0.08em">Notes</Text>
                  <Textarea
                    {...draftFieldProps}
                    value={draft.notes}
                    onChange={e => updateDraft(i, { notes: e.target.value })}
                    minH="48px"
                    resize="vertical"
                    lineHeight="1.5"
                  />
                </Box>
              </Box>
            )}
          </Box>
        )
      })}

      {/* Footer */}
      <Box px="14px" py="10px" bg={colors.sectionBg} borderTop={`1px solid ${colors.border}`}>
        {/* The refusal is GUIDANCE, and it is sized like it. The server's cross-lane
            message names the offending prerequisite and says what to do about it (remove
            it, or move the work to that lane), which is two or three lines — the old
            11px line was tuned for a short code and made a real sentence look like a
            stack trace. role="alert" because it appears after a press, with no other
            signal that the batch was refused. */}
        {error && (
          <Text role="alert" fontFamily="body" fontSize="12px" lineHeight="1.5"
                color={colors.riskOff} mb="8px">
            {error}
          </Text>
        )}
        {/* The button is blocked WITH ITS REASON, never silently inert. Ticket-scoped
            problems are marked on their own card; this line says how many and, for a
            batch-level problem (a cycle, a shipped stream), says the whole thing. */}
        {blocked && !error && (
          <Text id={reasonId} fontFamily="body" fontSize="12px" lineHeight="1.5"
                color={colors.riskOff} mb="8px">
            {blockedReason}
          </Text>
        )}
        <Flex justify={offer ? 'space-between' : 'flex-end'} align="center" gap="10px">
          {offer && (linked
            ? <Text role="status" fontFamily="body" fontSize="12px" color={colors.muted}>{linked}</Text>
            : <Button variant="outline" size="sm" onClick={linkOffer}>Link {offer} to this workstream</Button>)}
          <Button
            variant="plain"
            onClick={handleCreate}
            disabled={creating || checkedCount === 0}
            // aria-disabled, not `disabled`: an HTML-disabled button takes no hover and no
            // focus, so the sentence explaining WHY would be unreachable for exactly the
            // people who need it (the Extract-tickets-while-dirty precedent, PlanPane).
            aria-disabled={blocked || undefined}
            aria-describedby={blocked && !error ? reasonId : undefined}
            title={blocked ? blockedReason : undefined}
            fontFamily="body"
            fontSize="13px"
            fontWeight={600}
            px="16px"
            py="6px"
            borderRadius="6px"
            bg={creating || checkedCount === 0 || blocked ? colors.border : colors.accent}
            color={creating || checkedCount === 0 || blocked ? colors.muted : colors.bg}
            cursor={creating || checkedCount === 0 || blocked ? 'not-allowed' : 'pointer'}
            _disabled={{ opacity: 1 }}
            display="flex"
            alignItems="center"
            gap="6px"
          >
            {creating && (
              <Box w="11px" h="11px" border={`2px solid ${colors.border}`} borderTopColor={colors.bg} borderRadius="50%" animation="spin 0.7s linear infinite" />
            )}
            {creating ? 'Creating…' : `Create ${checkedCount} ticket${checkedCount !== 1 ? 's' : ''}`}
          </Button>
        </Flex>
      </Box>
    </Box>
  )
})
