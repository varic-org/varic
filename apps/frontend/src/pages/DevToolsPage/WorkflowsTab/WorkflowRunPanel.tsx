/** The run record: per-node status, the gate's proposals, and the approve/reject
 *  affordances. Split out of WorkflowsTab.tsx.
 */
import { useState } from 'react'
import { Box, Flex, Text } from '../../../design-system'
import { Badge, Button, Link } from '@varic/ui'
import { IconButton } from '../../../design-system/components/IconButton'
import { X } from '@varic/ui/icons'
import type { WorkflowRunDetail, GateProposal, ReviewVerdict } from '../../../services/workflowService'
import type { StageNodeT } from './workflowCanvas'
import { useCanvasPalette, MONO } from './workflowCanvas'
import { statusLabel } from './workflowFormat'
import { isRetried, rowNumbers, runNumbers } from './nodeLogFormat'
import { NumberSegments } from './numberSegments'
import { RefreshButton } from './WorkflowRunPopovers'
import { HIDDEN, hiddenSentence, isHidden } from '../../../utils/connectionAccess'

// ─── gate proposals: readable, per-item approval for ANY gate ─────────────────
// Generic by design — every proposal (a GitHub review finding, a DB row
// reset) renders as one selectable, fully-legible card. Review gates
// (kind='review_finding') additionally get a severity tag and a verdict selector;
// everything else shows its blast radius and integration·capability. No truncation.
export function GateProposals({ proposals, busy, onApprove }: {
  proposals: GateProposal[]; busy: boolean; onApprove: (indices: number[], verdict?: ReviewVerdict) => void
}) {
  const pal = useCanvasPalette()
  const [sel, setSel] = useState<Set<number>>(() => new Set(proposals.map((_, i) => i)))
  const [verdict, setVerdict] = useState<ReviewVerdict | null>(null)
  const isReview = proposals.some(p => p.kind === 'review_finding')
  const isReplyGate = proposals.some(p => p.kind === 'reply_proposal')
  // Default to Comment — never auto-select Request-changes (GitHub blocks it on your
  // own PR, and a comment is the safe universal default). Approve / Request-changes
  // stay available as explicit choices for someone else's PR.
  const suggested: ReviewVerdict = sel.size === 0 ? 'approve' : 'comment'
  const active = verdict ?? suggested
  const toggle = (i: number) => setSel(s => { const n = new Set(s); if (n.has(i)) n.delete(i); else n.add(i); return n })
  const sevColor = (s?: string) => s === 'critical' ? pal.dangerText : s === 'warning' ? pal.warnText : pal.muted2
  const sevBg = (s?: string) => s === 'critical' ? pal.dangerBg : s === 'warning' ? pal.warnBg : pal.chipBg
  const blastColor = (b?: string) => b === 'destructive' ? pal.dangerText : b === 'reversible' ? pal.noteGreenText : pal.muted2
  const blastBg = (b?: string) => b === 'destructive' ? pal.dangerBg : b === 'reversible' ? pal.successBg : pal.chipBg
  const verdictColor = (v: ReviewVerdict) => v === 'approve' ? pal.successText : v === 'changes' ? pal.dangerText : pal.muted2
  const VERDICTS: [ReviewVerdict, string][] = [['comment', 'Comment'], ['approve', 'Approve'], ['changes', 'Request changes']]
  const tag = (text: string, fg: string, bg: string) => (
    <Box as="span" px="6px" py="1px" borderRadius="4px" fontSize="9px" fontWeight={800} letterSpacing="0.04em" textTransform="uppercase" bg={bg} color={fg}>{text}</Box>
  )
  const n = sel.size
  return (
    <Box mt="16px" p="13px" border={`1px solid ${pal.border}`} borderRadius="10px" bg={pal.surfaceInset}>
      <Text fontSize="11px" letterSpacing="0.06em" color={pal.muted} fontWeight={700} mb="10px">
        {isReplyGate ? `PROPOSED REPLIES · ${proposals.length} not-actionable comment${proposals.length === 1 ? '' : 's'}`
          : isReview ? `REVIEW · ${proposals.length} finding${proposals.length === 1 ? '' : 's'}`
          : `AWAITING APPROVAL · ${proposals.length} item${proposals.length === 1 ? '' : 's'}`}
      </Text>
      {isReplyGate && (
        <Text fontSize="11.5px" color={pal.muted2} mt="-6px" mb="9px">
          Only the replies you approve get posted — skipped comments get nothing. The fix path continues either way.
        </Text>
      )}
      <Flex direction="column" gap="7px">
        {proposals.map((p, i) => (
          <Flex key={i} as="button" onClick={() => toggle(i)} textAlign="left" align="flex-start" gap="9px" p="8px 9px" borderRadius="8px" cursor="pointer" w="100%"
            bg={sel.has(i) ? pal.surface : 'transparent'} border={`1px solid ${sel.has(i) ? pal.border : 'transparent'}`} opacity={sel.has(i) ? 1 : 0.5}>
            <Box mt="1px" w="15px" h="15px" flexShrink={0} borderRadius="4px" display="grid" placeItems="center" fontSize="10px" fontWeight={800}
              border={`1.5px solid ${sel.has(i) ? pal.successText : pal.muted}`} bg={sel.has(i) ? pal.successText : 'transparent'} color={pal.onAccent}>{sel.has(i) ? '✓' : ''}</Box>
            <Box minW="0" flex="1">
              <Flex align="center" gap="6px" mb="3px" wrap="wrap">
                {isReplyGate && p.kind === 'reply_proposal'
                  ? <>{tag('reply', pal.muted2, pal.chipBg)}
                      {p.comment?.user && <Text as="span" fontFamily={MONO} fontSize="10.5px" color={pal.muted2}>@{p.comment.user}</Text>}
                      {p.comment?.path && <Text as="span" fontFamily={MONO} fontSize="10.5px" color={pal.muted2}>{p.comment.path}{p.comment.line ? `:${p.comment.line}` : ''}</Text>}</>
                  : isReview
                  ? <>{tag(p.severity || 'info', sevColor(p.severity), sevBg(p.severity))}
                      {p.path && <Text as="span" fontFamily={MONO} fontSize="10.5px" color={pal.muted2}>{p.path}{p.line ? `:${p.line}` : ''}</Text>}</>
                  : <>{p.blast_radius && tag(p.blast_radius, blastColor(p.blast_radius), blastBg(p.blast_radius))}
                      {(p.integration || p.capability) && <Text as="span" fontFamily={MONO} fontSize="10.5px" color={pal.muted2}>{[p.integration, p.capability].filter(Boolean).join(' · ')}</Text>}</>}
              </Flex>
              {/* full text, wrapped — never truncated */}
              {isReplyGate && p.kind === 'reply_proposal' ? (
                <>
                  <Box p="7px 9px" borderRadius="7px" bg={pal.chipBg}>
                    <Text fontSize="12px" color={pal.muted2} lineHeight="1.5" whiteSpace="pre-wrap" wordBreak="break-word">{p.comment?.body}</Text>
                  </Box>
                  <Text fontSize="10px" fontWeight={700} letterSpacing="0.05em" textTransform="uppercase" color={pal.muted} mt="6px" mb="2px">Proposed reply</Text>
                  <Text fontSize="12.5px" color={pal.text} lineHeight="1.5" whiteSpace="pre-wrap" wordBreak="break-word">{p.reply}</Text>
                </>
              ) : (
                <Text fontSize="12.5px" color={pal.text} lineHeight="1.5" whiteSpace="pre-wrap" wordBreak="break-word">{p.body || p.summary}</Text>
              )}
            </Box>
          </Flex>
        ))}
      </Flex>
      {isReview && (<>
        <Text fontSize="10px" letterSpacing="0.05em" textTransform="uppercase" color={pal.muted} fontWeight={700} mt="13px" mb="6px">
          Verdict {verdict === null && <Text as="span" textTransform="none" letterSpacing="0" color={pal.muted}>· suggested</Text>}
        </Text>
        <Flex gap="6px" mb="4px">
          {VERDICTS.map(([v, label]) => (
            <Button key={v} onClick={() => setVerdict(v)} flex="1" fontSize="11.5px" px="6px" py="7px" h="auto"
              variant={active === v ? 'solid' : 'outline'} bg={active === v ? verdictColor(v) : undefined} color={active === v ? pal.onAccent : pal.muted2}>{label}</Button>
          ))}
        </Flex>
      </>)}
      <Flex gap="8px" mt="12px">
        <Button variant="solid" bg={pal.successText} color={pal.onAccent} fontSize="13px" px="14px" py="8px" h="auto" flex="1" loading={busy} disabled={busy || (n === 0 && !isReplyGate)}
          onClick={() => onApprove([...sel], isReview ? active : undefined)}>✓ {isReplyGate ? 'Post approved replies' : isReview ? 'Approve & post' : 'Approve'}{n ? ` · ${n}` : ''}</Button>
        <Button variant="outline" fontSize="13px" px="14px" py="8px" h="auto" disabled={busy} onClick={() => onApprove([], isReview ? active : undefined)}>✕ {isReplyGate ? 'Skip all' : 'Reject'}</Button>
      </Flex>
    </Box>
  )
}

// A settled review gate's outputs — written by _approve_review_gate on BOTH hosts
// (run_builder.py / workflow_engine.py write the identical dict).
export type GateOutcome = {
  review?: { html_url?: string; state?: string } | null
  results?: { index: number; decision: string }[]
  posted_as?: string
  note?: string
}

/** The panel's width, exported so the step-log dock can end where the panel starts. */
export const PANEL_WIDTH = 380

// ─── run record (test-run result: per-node status + gate) ─────────────────────
export function RunPanel({ run, nodes, busy, notice, onRefresh, onApprove, onClose, refreshing, stopping, onStop, selectedNodeId, onSelect }: {
  run: WorkflowRunDetail; nodes: StageNodeT[]; busy: boolean; refreshing: boolean; notice: string
  onRefresh: () => void; onApprove: (indices: number[], verdict?: ReviewVerdict) => void; onClose: () => void
  stopping: boolean; onStop: () => void
  /** The step whose log the dock shows; a row click selects it (R335). */
  selectedNodeId?: string | null; onSelect?: (nodeId: string) => void
}) {
  const pal = useCanvasPalette()
  const labelOf = (nodeId: string) => nodes.find(n => n.id === nodeId)?.data.label ?? nodeId
  const gate = run.node_runs.find(nr => nr.status === 'awaiting_approval')
  const proposals = (gate?.outputs?.proposals as GateProposal[] | undefined) ?? []
  // A settled review gate carries the posted GitHub review (url + state) — surface
  // it as the success confirmation + a jump-to-PR link.
  const postedReview = run.node_runs
    .map(nr => (nr.outputs as { review?: { html_url?: string; state?: string } } | undefined)?.review)
    .find(rv => rv && rv.html_url)
  // APPROVAL RECEIPT. "Succeeded" is not an answer to "what did I just do to that PR?".
  // A settled review gate already carries the whole story in its outputs — how many
  // findings went out, how many were dropped, and under whose byline — it was simply
  // never rendered. `results` has one entry per proposal, so the counts are exact.
  const settledGate = run.node_runs
    .map(nr => nr.outputs as GateOutcome | undefined)
    .find(o => !!o && Array.isArray(o.results) && 'review' in o)
  const receipt = settledGate ? {
    approved: (settledGate.results ?? []).filter(r => r.decision === 'approved').length,
    rejected: (settledGate.results ?? []).filter(r => r.decision === 'rejected').length,
    postedAs: settledGate.posted_as,
    note: settledGate.note,
  } : undefined
  // honest-status: the failed node + its structured error drive the failure banner
  const failedNr = run.node_runs.find(nr => nr.status === 'failed')
  const failedErr = failedNr && typeof failedNr.outputs?.error === 'object' && failedNr.outputs.error !== null
    ? failedNr.outputs.error as { kind?: string; message?: string } : null
  const failKind = failedErr?.kind
  const bannerMsg = failedNr && isHidden(failedNr) ? hiddenSentence(isHidden(run) ? run.hidden_by! : failedNr.hidden_by!, 'banner')
    : run.reason || failedErr?.message || failedNr?.error || run.error
  const showBanner = run.status === 'failed' || run.status === 'handled'
  const kindBadge = (k: string) => {
    const s = k === 'infra' ? { bg: pal.bandLabelBg, color: pal.purpleText, border: pal.bandLabelBorder }
      : k === 'agent' ? { bg: pal.warnBg, color: pal.warnText, border: pal.warnBorder }
      : { bg: pal.chipBg, color: pal.muted2, border: pal.border }
    return (
      <Box as="span" px="7px" py="2px" borderRadius="5px" fontSize="10px" fontWeight={700} letterSpacing="0.08em" fontFamily={MONO}
        flexShrink={0} style={{ background: s.bg, color: s.color, border: `1px solid ${s.border}` }}>{k.toUpperCase()}</Box>
    )
  }
  const pill = (s: string) => (
    <Box as="span" px="8px" py="2px" borderRadius="6px" fontSize="11px" fontWeight={700} flexShrink={0}
      bg={`${pal.runStatusColor[s] ?? pal.muted}1f`} color={pal.runStatusColor[s] ?? pal.muted}>{statusLabel(s)}</Box>
  )
  const runLine = runNumbers(run)
  return (
    <Box position="absolute" top="0" right="0" bottom="0" w={`${PANEL_WIDTH}px`} bg={pal.surface} borderLeft={`1px solid ${pal.border}`} zIndex={50}
      boxShadow="-8px 0 24px #1c202714" display="flex" flexDirection="column" overflow="hidden" fontSize="14px" color={pal.text}>
      <Box px="18px" py="14px" borderBottom={`1px solid ${pal.border}`}>
      <Flex align="center" justify="space-between">
        <Flex align="center" gap="10px">
          <Text fontSize="14px" fontWeight={700}>Run #{run.id}</Text>
          {pill(run.status)}
          {run.ok_count != null && run.failed_count != null && (
            <Text fontFamily={MONO} fontSize="11.5px" whiteSpace="nowrap">
              <Text as="span" style={{ color: pal.successText }}>✓{run.ok_count}</Text>
              {' '}
              <Text as="span" style={{ color: run.failed_count > 0 ? pal.dangerText : pal.muted }}>✗{run.failed_count}</Text>
            </Text>
          )}
          {run.status === 'running' && (
            <Button variant='outline' fontSize='12px' px='10px' py='4px' h='auto' color='danger.solid'
              _hover={{ bg: 'danger.subtle' }} loading={stopping} disabled={stopping}
              onClick={onStop}>{stopping ? 'Stopping…' : 'Stop run'}</Button>
          )}
        </Flex>
        <Flex align="center" gap="4px">
          <RefreshButton busy={refreshing} label='Refresh run' onClick={onRefresh} />
          <IconButton aria-label="Close" onClick={onClose} color="fg.muted"><X size={16} /></IconButton>
        </Flex>
      </Flex>
      {/* the roll-up: wall time · model passes · calls · tokens · the run row's own cost */}
      {runLine.length > 0 && (
        <Text mt="6px" textStyle="codeSmall" color={pal.muted2}><NumberSegments segs={runLine} pal={pal} /></Text>
      )}
      </Box>
      <Box flex="1" overflow="auto" p="14px 18px">
        {/* posted-review confirmation + jump-to-PR link (success feedback) */}
        {postedReview && (
          <Box mb="14px" p="12px 14px" borderRadius="11px" bg={pal.successBg} border={`1px solid ${pal.successBorder}`}>
            <Flex align="center" justify="space-between" gap="10px" wrap="wrap">
              <Text fontSize="13px" fontWeight={700} color={pal.noteGreenText}>✓ Review posted to GitHub</Text>
              {postedReview.html_url && (
                <Link href={postedReview.html_url} target="_blank" rel="noreferrer" fontSize="12.5px" fontWeight={700} color={pal.accent}>
                  View on PR ↗
                </Link>
              )}
            </Flex>
            {receipt && (
              <Text mt="5px" fontSize="12px" color={pal.noteGreenText}>
                {receipt.approved} comment{receipt.approved === 1 ? '' : 's'} posted
                {receipt.rejected > 0 ? `, ${receipt.rejected} rejected` : ''}
                {receipt.postedAs ? ` · posted as ${receipt.postedAs}` : ''}
              </Text>
            )}
          </Box>
        )}
        {/* Approved nothing: no review exists, so the success banner above never
            renders. Say what happened anyway — silence here reads as "did it work?" */}
        {!postedReview && receipt && (
          <Box mb="14px" p="12px 14px" borderRadius="11px" bg={pal.chipBg} border={`1px solid ${pal.border}`}>
            <Text fontSize="13px" fontWeight={700} color={pal.muted2}>Nothing was posted to the PR</Text>
            <Text mt="4px" fontSize="12px" color={pal.muted2}>
              {receipt.note ?? `${receipt.rejected} finding${receipt.rejected === 1 ? '' : 's'} rejected, none approved.`}
            </Text>
          </Box>
        )}
        {/* click feedback: whatever the approve/reject returned (incl. a GitHub rejection) */}
        {/* …unless a receipt already says it, in more detail and durably (the notice
            is transient state; the receipt survives a refresh because it's run data). */}
        {notice && !postedReview && !receipt && (
          <Box mb="14px" p="11px 13px" borderRadius="10px"
            bg={notice.startsWith('Could') || notice.startsWith('GitHub') ? pal.dangerBg : pal.successBg}
            border={`1px solid ${notice.startsWith('Could') || notice.startsWith('GitHub') ? pal.dangerBorder : pal.successBorder}`}>
            <Text fontSize="12.5px" lineHeight="1.5" color={notice.startsWith('Could') || notice.startsWith('GitHub') ? pal.errorText : pal.noteGreenText}>{notice}</Text>
          </Box>
        )}
        {/* stopped banner — neutral, same geometry as the failure banner */}
        {run.status === 'cancelled' && (
          <Box mb="14px" p="13px 15px" borderRadius="11px" bg="bg.subtle" border="1px solid" borderColor="border.default">
            <Text fontSize="13px" fontWeight={700} color="fg.default">Run stopped — remaining steps did not run.</Text>
          </Box>
        )}
        {/* failure banner — the headline of a failed/handled run, not a footnote */}
        {showBanner ? (
          <Box mb="14px" p="13px 15px" borderRadius="11px" bg={run.status === 'failed' ? pal.dangerBg : pal.warnBg}
            border={`1px solid ${run.status === 'failed' ? pal.dangerBorder : pal.warnBorder}`}>
            <Flex align="center" gap="9px" wrap="wrap">
              <Text fontSize="13px" fontWeight={700} color={run.status === 'failed' ? pal.dangerText : pal.warnText}>
                {run.status === 'failed'
                  ? `✕ Run failed at ${failedNr ? labelOf(failedNr.node_id) : 'a step'}`
                  : `⚠ Completed, but ${failedNr ? labelOf(failedNr.node_id) : 'a step'} failed — the ✗ failure path handled it`}
              </Text>
              {failKind ? kindBadge(failKind) : null}
            </Flex>
            {bannerMsg && <Text mt="7px" fontSize="12.5px" color={pal.text} lineHeight="1.55">{bannerMsg}</Text>}
            {/* No blanket "fix it here" line: every infra message the engine raises names
                its own fix ("set a repo on this step…", "connect GitHub on this project…"). */}
          </Box>
        ) : (
          run.error ? <Box mb="12px" p="9px 11px" borderRadius="8px" bg={pal.dangerBg} color={pal.errorText} fontSize="12.5px">{run.error}</Box> : null
        )}
        {run.node_runs.map(nr => {
          const selected = selectedNodeId === nr.node_id
          // The row opens the step's log in the dock (the label is the real button, for the
          // keyboard); a link inside it keeps its own job and does not also switch the dock.
          const select = onSelect && ((e: React.MouseEvent) => {
            if ((e.target as HTMLElement).closest('a')) return
            onSelect(nr.node_id)
          })
          return (
          <Flex key={nr.id} align="center" justify="space-between" gap="10px" py="8px" px="6px" mx="-6px" borderRadius="8px"
            borderBottom={`1px solid ${pal.rowBorder}`} boxShadow={selected ? `0 0 0 2px ${pal.accent}` : undefined}
            cursor={onSelect ? 'pointer' : undefined} _hover={onSelect ? { bg: pal.hover } : undefined} onClick={select || undefined}>
            <Box minW="0">
              <Flex align="center" gap="6px" minW="0">
                <Text as={onSelect ? 'button' : undefined} aria-pressed={onSelect ? selected : undefined} textAlign="left"
                  bg="none" border="none" p="0" cursor={onSelect ? 'pointer' : undefined} color="inherit" fontFamily="inherit"
                  fontSize="13px" fontWeight={600} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{labelOf(nr.node_id)}</Text>
                {isRetried(nr) && <Badge tone="warning">retried</Badge>}
              </Flex>
              <Text fontSize="11px" color={pal.muted}>
                <NumberSegments segs={rowNumbers(nr)} pal={pal} />
                {typeof (nr.outputs as Record<string, unknown>)?.count === 'number' ? ` · ${String((nr.outputs as Record<string, unknown>).count)} row${(nr.outputs as Record<string, unknown>).count === 1 ? '' : 's'}` : ''}
                {typeof (nr.outputs as Record<string, unknown>)?.iterations === 'number' ? ` · ↻ ${String((nr.outputs as Record<string, unknown>).iterations)}×` : ''}
                {(nr.outputs as Record<string, unknown>)?.outcome ? ` · → ${String((nr.outputs as Record<string, unknown>).outcome)}` : ''}
                {nr.error && nr.status !== 'failed' ? ` · ${nr.error.slice(0, 50)}` : ''}
                {isHidden(nr) ? HIDDEN.stepSuffix : ''}
              </Text>
              {/* WHICH GitHub credential acted. Emitted as `posted_as` on every write and
                  `read_as` on every read — a failed GitHub step is otherwise a guessing
                  game between the project's connection and Varic. */}
              {(() => {
                const out = nr.outputs as Record<string, unknown>
                const who = typeof out?.posted_as === 'string' ? out.posted_as
                  : typeof out?.read_as === 'string' ? out.read_as : ''
                if (!who) return null
                const why = typeof out?.posted_as_note === 'string' ? ` · ${out.posted_as_note}` : ''
                return <Text fontSize="11px" color={pal.muted2}>via {who}{why}</Text>
              })()}
              {(() => {
                const out = nr.outputs as Record<string, unknown>
                const prUrl = typeof out?.pr_url === 'string' ? out.pr_url : ''
                const branch = typeof out?.branch === 'string' ? out.branch : ''
                if (prUrl) return <Link href={prUrl} target="_blank" rel="noreferrer" fontSize="11.5px" fontWeight={600} color={pal.accent}>View PR ↗</Link>
                if (branch) return <Text fontSize="11.5px" fontWeight={600} color={pal.muted2} fontFamily={MONO}>⎇ {branch}</Text>
                return null
              })()}
              {/* a failed node shows its FULL error — never a 50-char slice */}
              {nr.status === 'failed' && (() => {
                const eo = typeof nr.outputs?.error === 'object' && nr.outputs.error !== null ? nr.outputs.error as { kind?: string; message?: string } : null
                const msg = nr.error || eo?.message || ''
                if (!msg) return null
                return (
                  <Box mt="6px" p="8px 10px" borderRadius="8px" bg={pal.dangerBg} border={`1px solid ${pal.dangerBorder}`}>
                    <Flex align="center" gap="8px" mb="3px">
                      <Text fontSize="10.5px" fontWeight={700} letterSpacing="0.05em" color={pal.dangerText}>✕ FAILED</Text>
                      {eo?.kind ? kindBadge(eo.kind) : null}
                    </Flex>
                    <Text fontSize="12px" color={pal.errorText} lineHeight="1.5" whiteSpace="pre-wrap">{msg}</Text>
                  </Box>
                )
              })()}
            </Box>
            {pill(nr.status)}
          </Flex>
          )
        })}
        {run.status === 'awaiting_approval' && <GateProposals proposals={proposals} busy={busy} onApprove={onApprove} />}
      </Box>
      <Box px="18px" py="12px" borderTop={`1px solid ${pal.border}`}>
        <Button variant="plain" fontSize="12.5px" color={pal.muted2} px="0" h="auto" onClick={onClose}>Close run</Button>
      </Box>
    </Box>
  )
}
