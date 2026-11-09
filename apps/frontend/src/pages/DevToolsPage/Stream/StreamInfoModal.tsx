import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Flex, Text, Button, Code, Modal } from '@varic/ui'
import { GitBranch, Copy, Check, FolderGit2, FileDiff } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import type { Stream } from '../../../services/devtoolsService'

interface Props {
  stream: Stream
  open: boolean
  onClose: () => void
}

// F8 + F9. Where a stream's code lives (branch / how to check it out / how to view it).
//
// NAMING TRAP: `stream.base_branch` is the stream's WORK branch (runner/stream-<id>) —
// it is NOT the base of the diff. The base is `target_branch` (already resolved server-side,
// falling back to default_branch). Diffing base_branch against a re-derived runner/stream-<id>
// compares the branch with itself and always prints nothing, which is what this modal shipped
// with. Read both refs off the stream; never rebuild a branch name on the client.
//
// Three-dot (merge-base) semantics deliberately match the in-app Changes pane, so the terminal
// command and the pane can never disagree about what "changed" means.
export function StreamInfoModal({ stream, open, onClose }: Props) {
  const branch = stream.base_branch
  const baseRef = stream.target_branch || stream.default_branch
  const checkoutCmd = `git checkout ${branch}`
  const diffCmd = `git diff ${baseRef}...${branch}`

  const [copied, setCopied] = useState<string | null>(null)
  const copy = (text: string, key: string) => {
    navigator.clipboard.writeText(text)
      .then(() => {
        setCopied(key)
        setTimeout(() => setCopied(null), 1500)
      })
      .catch(() => {})
  }

  const Label = ({ children }: { children: ReactNode }) => (
    <Text fontSize="10px" fontWeight={700} letterSpacing="0.06em" color={colors.muted} mb="3px">
      {children}
    </Text>
  )

  const CopyRow = ({ value, k }: { value: string; k: string }) => (
    <Flex align="center" gap="8px">
      <Code fontSize="12px" flex="1" overflowX="auto" whiteSpace="nowrap">{value}</Code>
      <Button variant="ghost" px="6px" py="4px" h="auto" minH="auto" onClick={() => copy(value, k)} title="Copy" aria-label="Copy">
        {copied === k ? <Check size={13} color={colors.riskOn} /> : <Copy size={13} />}
      </Button>
    </Flex>
  )

  return (
    <Modal open={open} onOpenChange={(o) => { if (!o) onClose() }} size="md" aria-label="Workstream details">
      <Modal.Body>
        <Flex align="center" gap="8px" mb="4px">
          <GitBranch size={16} color={colors.accent} />
          <Text fontSize="15px" fontWeight={700} color={colors.text}>Where this workstream&rsquo;s code lives</Text>
        </Flex>
        <Text fontSize="12px" color={colors.muted} mb="14px">
          {stream.user_owned_branch
            ? 'varic commits onto your own branch. Check it out to run or edit it locally.'
            : 'The work lives on its own branch in your repo. Check it out to run or edit it locally.'}
        </Text>

        <Box mb="12px">
          <Label>{stream.user_owned_branch ? 'BRANCH (YOURS)' : 'BRANCH'}</Label>
          <CopyRow value={branch} k="branch" />
        </Box>

        <Box mb="12px">
          <Label>CHECK IT OUT</Label>
          <CopyRow value={checkoutCmd} k="checkout" />
        </Box>

        <Box mb="12px">
          <Label>VIEW THE CHANGES</Label>
          <CopyRow value={diffCmd} k="diff" />
        </Box>

        {/* F9: in-app diff. No diff source is reachable locally yet — gate it with a
            clear message instead of a dead spinner. */}
        <Box mb="14px">
          <Label>DIFF (IN-APP)</Label>
          <Flex
            align="center" gap="8px" px="12px" py="10px"
            border={`1px dashed ${colors.border}`} borderRadius="8px"
          >
            <FileDiff size={14} color={colors.muted} />
            <Text fontSize="12.5px" color={colors.muted}>
              In-app diff isn&rsquo;t available in this build yet. Run the command above to review the
              changes in your terminal.
            </Text>
          </Flex>
        </Box>

        {stream.user_owned_branch && (
          <Box mb="14px">
            <Text fontSize="11.5px" color={colors.muted} lineHeight="1.5">
              Your history is never rewritten — no rebase, no force-push, no reset. Nothing reaches{' '}
              <Text as="span" fontFamily="mono">{baseRef}</Text> until you merge the pull request.
            </Text>
          </Box>
        )}

        <Box mb="2px">
          <Label>RUN LOCALLY</Label>
          <Flex
            align="center" gap="8px" px="12px" py="10px"
            border={`1px dashed ${colors.border}`} borderRadius="8px"
          >
            <FolderGit2 size={14} color={colors.muted} />
            <Text fontSize="12.5px" color={colors.muted}>
              &#9654; Preview &mdash; coming soon. For now, check out the branch above and run the
              project the way you normally do.
            </Text>
          </Flex>
        </Box>

        <Flex justify="flex-end" mt="16px">
          <Button variant="ghost" onClick={onClose}>Close</Button>
        </Flex>
      </Modal.Body>
    </Modal>
  )
}
