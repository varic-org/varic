import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Flex, Text } from '../../design-system'
import { Button, Link } from '@varic/ui'
import type { GateProposal, FixComment } from '../../services/workflowService'
import type { CanvasPalette } from './WorkflowsTab/workflowCanvas'

// Approval card for the "Fix PR comments" gate (proposal kind='fix_diff'): shows the
// REAL PR-head...staging compare the human is consenting to land. Type-only import of
// CanvasPalette (pal comes in as a prop) so there is no runtime cycle with WorkflowsTab.

const MONO = '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace'

const MAX_PATCH_LINES = 300

function FileDiff({ file, pal, open, onToggle, compareUrl }: {
  file: { filename: string; additions: number; deletions: number; patch?: string; patch_truncated?: boolean }
  pal: CanvasPalette
  open: boolean
  onToggle: () => void
  compareUrl: string
}) {
  const lines = (file.patch ?? '').split('\n')
  const shown = lines.slice(0, MAX_PATCH_LINES)
  const extra = lines.length - shown.length
  const lineStyle = (ln: string): { bg: string; color: string } => {
    if (ln.startsWith('+')) return { bg: pal.successBg, color: pal.text }
    if (ln.startsWith('-')) return { bg: pal.dangerBg, color: pal.text }
    if (ln.startsWith('@@')) return { bg: pal.chipBg, color: pal.muted2 }
    return { bg: 'transparent', color: pal.muted2 }
  }
  return (
    <Box borderRadius="8px" border={`1px solid ${pal.border}`} bg={pal.surface} overflow="hidden">
      <Flex as="button" w="100%" align="center" gap="7px" px="10px" py="7px" bg={pal.chipBg}
        cursor="pointer" textAlign="left" aria-expanded={open} onClick={onToggle}>
        <Text as="span" fontSize="11px" color={pal.muted2}>{open ? '⌄' : '›'}</Text>
        <Text fontFamily={MONO} fontSize="11px" fontWeight={600} color={pal.text} flex="1" minW="0"
          overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{file.filename}</Text>
        <Text fontFamily={MONO} fontSize="10.5px" fontWeight={700} flexShrink={0}>
          <Text as="span" color={pal.successText}>+{file.additions}</Text>
          {' '}
          <Text as="span" color={pal.dangerText}>−{file.deletions}</Text>
        </Text>
      </Flex>
      {open && (
        file.patch ? (
          <>
            {/* each patch scrolls inside its own container — the page never scrolls sideways */}
            <Box overflowX="auto">
              {shown.map((ln, i) => {
                const s = lineStyle(ln)
                return (
                  <Box key={i} px="10px" fontFamily={MONO} fontSize="11px" lineHeight="1.5"
                    whiteSpace="pre" minW="fit-content" bg={s.bg} color={s.color}>{ln || ' '}</Box>
                )
              })}
            </Box>
            {(extra > 0 || file.patch_truncated) && (
              <Box px="10px" py="6px" bg={pal.chipBg} fontSize="11px" color={pal.muted2} textAlign="center">
                … {extra > 0 ? `${extra} more lines` : 'diff truncated'} —{' '}
                <Link href={compareUrl} target="_blank" rel="noreferrer" color={pal.accent}>view this file on GitHub ↗</Link>
              </Box>
            )}
          </>
        ) : (
          <Box px="10px" py="8px" bg={pal.chipBg} fontSize="11px" color={pal.muted2}>
            Diff too large to display —{' '}
            <Link href={compareUrl} target="_blank" rel="noreferrer" color={pal.accent}>view on GitHub ↗</Link>
          </Box>
        )
      )}
    </Box>
  )
}

function Disclosure({ pal, open, onToggle, label, children }: {
  pal: CanvasPalette; open: boolean; onToggle: () => void; label: string; children: ReactNode
}) {
  return (
    <Box mt="12px">
      <Flex as="button" align="center" gap="6px" cursor="pointer" bg="none" border="none" px="0"
        aria-expanded={open} onClick={onToggle}>
        <Text as="span" fontSize="11px" color={pal.muted2}>{open ? '⌄' : '›'}</Text>
        <Text fontSize="12px" fontWeight={700} color={pal.text}>{label}</Text>
      </Flex>
      {open && children}
    </Box>
  )
}

export function FixDiffGate({ proposal, pal, busy, onApprove }: {
  proposal: GateProposal
  pal: CanvasPalette
  busy: boolean
  onApprove: (indices: number[]) => void
}) {
  const target = proposal.target ?? {}
  const prNumber = target.pr_number ?? (proposal.params?.pr_number as number | undefined)
  const repo = target.repo ?? ((proposal.params?.repo as string | undefined) ?? '')
  const head = target.head_branch ?? ((proposal.params?.head_branch as string | undefined) ?? '')
  const staging = proposal.staging_branch ?? ''
  const files = proposal.compare?.files ?? []
  const commits = proposal.compare?.commits ?? []
  const comments: FixComment[] = proposal.comments ?? []
  const compareUrl = `https://github.com/${repo}/compare/${encodeURIComponent(head)}...${encodeURIComponent(staging)}`

  const [commentsOpen, setCommentsOpen] = useState(false)
  const [commitsOpen, setCommitsOpen] = useState(false)
  // ≤3 files → all expanded; more → all collapsed
  const [openFiles, setOpenFiles] = useState<Set<number>>(
    () => (files.length <= 3 ? new Set(files.map((_, i) => i)) : new Set<number>()))
  const toggleFile = (i: number) => setOpenFiles(s => {
    const n = new Set(s)
    if (n.has(i)) n.delete(i); else n.add(i)
    return n
  })

  return (
    <Box mt="16px" p="13px" border={`1px solid ${pal.border}`} borderRadius="10px" bg={pal.surfaceInset}>
      <Text fontSize="11px" fontWeight={700} letterSpacing="0.06em" color={pal.muted} mb="10px">
        REVIEW THE FIX · PR #{prNumber}
      </Text>

      <Box p="10px 12px" borderRadius="8px" bg={pal.warnBg} border={`1px solid ${pal.warnBorder}`}>
        <Flex align="center" gap="6px" wrap="wrap">
          <Text fontSize="12.5px" fontWeight={700} color={pal.text}>Approving lands this fix on</Text>
          <Box as="span" px="6px" py="1px" borderRadius="5px" bg={pal.chipBg} fontFamily={MONO} fontSize="11px" color={pal.text}>{head}</Box>
        </Flex>
        <Text fontSize="11px" color={pal.muted2} mt="3px">
          Merged into the PR branch and replied to the review comments. Nothing happens until you approve.
        </Text>
      </Box>

      <Flex align="center" gap="6px" mt="10px" fontSize="12px" fontFamily={MONO}>
        <Text color={pal.text}>{files.length} file{files.length === 1 ? '' : 's'}</Text>
        <Text color={pal.successText} fontWeight={700}>+{proposal.compare?.additions ?? 0}</Text>
        <Text color={pal.dangerText} fontWeight={700}>−{proposal.compare?.deletions ?? 0}</Text>
        <Text color={pal.muted2}>· {commits.length} commit{commits.length === 1 ? '' : 's'}</Text>
        <Box flex="1" />
        <Link href={compareUrl} target="_blank" rel="noreferrer" fontSize="11.5px" fontWeight={700} color={pal.accent}>
          Full diff on GitHub ↗
        </Link>
      </Flex>

      <Disclosure pal={pal} open={commentsOpen} onToggle={() => setCommentsOpen(o => !o)}
        label={proposal.comments_truncated
          ? `Addresses the first ${comments.length} review comments — more exist on the PR`
          : `Addresses ${comments.length} review comment${comments.length === 1 ? '' : 's'}`}>
        <Flex direction="column" gap="7px" mt="7px">
          {/* backend orders addressed comments by the classify node's option order
              (critical → major → minor); the label chip mirrors the review-finding
              tag styling in GateProposals */}
          {comments.map((c, i) => (
            <Box key={c.id ?? i} p="8px 9px" borderRadius="8px" bg={pal.surface} border={`1px solid ${pal.border}`}>
              <Flex align="center" gap="6px" mb="3px" wrap="wrap">
                {c.label && (
                  <Box as="span" px="6px" py="1px" borderRadius="4px" fontSize="9px" fontWeight={800}
                    letterSpacing="0.04em" textTransform="uppercase"
                    bg={c.label === 'critical' ? pal.dangerBg : c.label === 'major' ? pal.warnBg : pal.chipBg}
                    color={c.label === 'critical' ? pal.dangerText : c.label === 'major' ? pal.warnText : pal.muted2}>
                    {c.label}
                  </Box>
                )}
                <Text fontFamily={MONO} fontSize="10.5px" color={pal.muted2}>
                  @{c.user}{c.path ? ` · ${c.path}${c.line != null ? `:${c.line}` : ''}` : ''}
                </Text>
              </Flex>
              {/* full comment body, wrapped — never truncated */}
              <Text fontSize="12.5px" color={pal.text} lineHeight="1.5" whiteSpace="pre-wrap" wordBreak="break-word">{c.body}</Text>
            </Box>
          ))}
        </Flex>
      </Disclosure>

      <Flex direction="column" gap="7px" mt="12px">
        {files.map((f, i) => (
          <FileDiff key={f.filename} file={f} pal={pal} open={openFiles.has(i)} onToggle={() => toggleFile(i)} compareUrl={compareUrl} />
        ))}
      </Flex>

      <Disclosure pal={pal} open={commitsOpen} onToggle={() => setCommitsOpen(o => !o)}
        label={`${commits.length} commit${commits.length === 1 ? '' : 's'}`}>
        <Box mt="7px">
          {commits.map(c => (
            <Flex key={c.sha} gap="8px" py="2px" align="baseline">
              <Text fontFamily={MONO} fontSize="11px" color={pal.muted2} flexShrink={0}>{c.sha.slice(0, 7)}</Text>
              <Text fontSize="11px" color={pal.text} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{c.message}</Text>
            </Flex>
          ))}
          <Text fontSize="10.5px" color={pal.muted} mt="5px" fontFamily={MONO}>built on staging branch {staging}</Text>
        </Box>
      </Disclosure>

      <Flex gap="8px" mt="12px">
        <Button variant="solid" bg={pal.successText} color={pal.onAccent} fontSize="13px" px="14px" py="8px" h="auto"
          flex="1" loading={busy} disabled={busy} onClick={() => onApprove([0])}>✓ Approve &amp; land</Button>
        <Button variant="outline" fontSize="13px" px="14px" py="8px" h="auto" disabled={busy}
          onClick={() => onApprove([])}>✕ Reject</Button>
      </Flex>
      <Text fontSize="11px" color={pal.muted2} mt="6px">Reject leaves PR #{prNumber} untouched.</Text>
    </Box>
  )
}
