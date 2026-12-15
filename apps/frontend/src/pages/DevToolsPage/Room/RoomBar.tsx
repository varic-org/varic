import React, { useState } from 'react'
import type { ReactNode } from 'react'
import {
  Box, Flex, Text, Button, Input, Modal,
  Menu, SegmentedControl,
} from '@varic/ui'
import {
  Check, ChevronDown, MessageSquare, LayoutGrid, MoreHorizontal, House, Plus, Star, ExternalLink,
  GitBranch,
} from '@varic/ui/icons'

// Micro-label inside the breadcrumb pills — says outright which is which.
function PillLabel({ children }: { children: React.ReactNode }) {
  return (
    <Text as="span" fontSize="10px" fontWeight={700} letterSpacing="0.07em"
      textTransform="uppercase" color="fg.muted" flexShrink={0}>
      {children}
    </Text>
  )
}
import type { ConversationSummary, Stream } from '../../../services/devtoolsService'
import { summaryText } from '../ChatTab/helpers'
import { relativeTime } from '../ChatTab/messages'
import { streamDotToken, streamBadge, isTerminal } from '../Stream/streamStatus'
import { useStreamActions } from '../Stream/streamActions'
import { useIssueLink } from './IssueLink'

// summaryText: `preview` is raw message bytes, fences and all (see helpers.summaryText).
const convTitle = (c: ConversationSummary) => c.title?.trim() || summaryText(c.preview)

// A conversation row shared by the chat-pill menu (check · name · star pin · time).
function ChatMenuRow({ conv, active, onSelect, onPin }: {
  conv: ConversationSummary
  active: boolean
  onSelect: (id: string) => void
  onPin: (id: string) => void
}) {
  return (
    <Menu.Item onClick={() => onSelect(conv.id)} aria-label={convTitle(conv)}>
      <Box as="span" w="14px" display="inline-flex" justifyContent="center" color="accent.solid" flexShrink={0}>
        {active ? <Check size={12} /> : null}
      </Box>
      <Text as="span" flex="1" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
        {convTitle(conv)}
      </Text>
      <Box
        as="span"
        display="inline-flex"
        color={conv.pinned ? 'accent.solid' : 'fg.muted'}
        flexShrink={0}
        px="2px"
        role="button"
        aria-label={conv.pinned ? 'Unpin' : 'Pin'}
        title={conv.pinned ? 'Unpin' : 'Pin'}
        onClick={(e: React.MouseEvent) => { e.stopPropagation(); e.preventDefault(); onPin(conv.id) }}
      >
        <Star size={12} fill={conv.pinned ? 'currentColor' : 'none'} />
      </Box>
      <Text as="span" fontSize="11px" color="fg.muted" flexShrink={0}>
        {relativeTime(conv.latest_activity)}
      </Text>
    </Menu.Item>
  )
}

// ONE contextual bar for a room (a stream or General): ‹ Home · stream pill ▾ ·
// [rail-open: chat pill ▾ + ＋ New chat] · spacer · Chat|Board · status
// slot · ⋯ overflow. Replaces the old stream header + info icon + branch pill.
export function RoomBar({
  projectId,
  isGeneral,
  stream,
  streams,
  githubRepo,
  isLocal,
  readOnly,
  sview,
  onSview,
  onGoHome,
  onSelectGeneral,
  onSelectStream,
  onStreamsChanged,
  onDismissShipped,
  onShowInfo,
  onDiscarded,
  changesToggle,
  statusSlot,
  providerHealth,
  chatControlsVisible,
  conversations,
  activeConvId,
  onSelectConversation,
  onNewChat,
  onPinConversation,
  onActionError,
}: {
  projectId: number
  isGeneral: boolean
  stream?: Stream
  streams: Stream[]
  githubRepo: string
  isLocal: boolean
  readOnly: boolean
  sview: 'chat' | 'board'
  onSview: (v: 'chat' | 'board') => void
  onGoHome: () => void
  onSelectGeneral: () => void
  onSelectStream: (id: number) => void
  onStreamsChanged: () => void
  onDismissShipped: (id: number) => void
  onShowInfo: (s: Stream) => void
  onDiscarded: () => void
  /** Stream-scoped. A slot the room bar renders without owning. */
  changesToggle: ReactNode
  statusSlot: ReactNode
  providerHealth?: ReactNode
  chatControlsVisible: boolean
  conversations: ConversationSummary[]
  activeConvId: string | null
  onSelectConversation: (id: string) => void
  onNewChat: () => void
  onPinConversation: (id: string) => void
  /** Stream-action failures land in DevToolsPage's styled error toast. */
  onActionError: (msg: string) => void
}) {
  const [branchOpen, setBranchOpen] = useState(false)
  const [chatQuery, setChatQuery] = useState('')
  // Local mode has no remote to PR against — the "Open a PR" path explains where the
  // code landed in a modal instead (the stream whose guidance is showing, or null).
  const [landedStream, setLandedStream] = useState<Stream | null>(null)

  // Rename + Discard come from the one shared definition (../streamActions) — the same
  // items, modals, copy and gating the Home stream card renders.
  const actions = useStreamActions({ projectId, stream, isGeneral, onStreamsChanged, onDiscarded, onError: onActionError })
  const issue = useIssueLink({ projectId, stream: isGeneral ? undefined : stream, canModify: actions.canModify, onStreamsChanged, onError: onActionError })

  // FB-3: close the "landed on X, not yet in main" gap. Web → open a PR (compare) on
  // GitHub; local → guidance (no remote to PR against). Moved from StreamList.
  const openPr = (s: Stream) => {
    if (isLocal || !githubRepo) {
      setLandedStream(s)
      return
    }
    const url = `https://github.com/${githubRepo}/compare/${encodeURIComponent(s.default_branch)}...${encodeURIComponent(s.target_branch)}?expand=1`
    window.open(url, '_blank', 'noopener')
  }

  const filteredConvs = (list: ConversationSummary[]) =>
    chatQuery ? list.filter(c => convTitle(c).toLowerCase().includes(chatQuery.toLowerCase())) : list
  const pinnedConvs = filteredConvs(conversations.filter(c => c.pinned))
  const restConvs = filteredConvs(conversations.filter(c => !c.pinned))
  const activeConv = conversations.find(c => c.id === activeConvId)

  return (
    <>
      <Flex align="center" gap="10px" px="16px" py="6px" minH="44px" borderBottom="1px solid" borderColor="border.default" flexShrink={0} wrap="wrap">
        <Button
          variant="ghost"
          onClick={onGoHome}
          px="8px" py="4px" h="auto" minH="auto"
          fontSize="13px" fontWeight={600} color="fg.muted"
          _hover={{ color: 'fg.default', bg: 'bg.hover' }}
        >
          ‹ Home
        </Button>

        {/* Stream pill ▾ — jump to any stream (or Home) without leaving the room. */}
        <Menu>
          <Menu.Trigger asChild>
            <Button
              variant="ghost"
              aria-label="Switch workstream"
              title="Workstream — switch"
              display="inline-flex" alignItems="center" gap="6px"
              h="28px" px="8px" borderRadius="full"
              fontSize="14px" fontWeight={600} color="fg.default"
              maxW="260px"
              _hover={{ bg: 'bg.hover' }}
            >
              {!isGeneral && (
                <>
                  <Box as="span" color="fg.muted" display="inline-flex" flexShrink={0}>
                    <GitBranch size={13} />
                  </Box>
                  <PillLabel>Workstream</PillLabel>
                </>
              )}
              <Box w="7px" h="7px" borderRadius="full" flexShrink={0}
                bg={isGeneral || !stream ? 'fg.muted' : streamDotToken(stream)} />
              <Text as="span" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
                {isGeneral ? 'General' : stream?.name ?? 'Workstream'}
              </Text>
              <ChevronDown size={12} />
            </Button>
          </Menu.Trigger>
          <Menu.Content>
            <Menu.Item onClick={onSelectGeneral} fontWeight={isGeneral ? 700 : 500}>
              <Box w="7px" h="7px" borderRadius="full" bg="fg.muted" flexShrink={0} />
              <Text as="span" flex="1">General</Text>
            </Menu.Item>
            {streams.map(s => {
              const badge = streamBadge(s)
              return (
                <Menu.Item key={s.id} onClick={() => onSelectStream(s.id)}
                  fontWeight={!isGeneral && stream?.id === s.id ? 700 : 500}>
                  <Box w="7px" h="7px" borderRadius="full" bg={streamDotToken(s)} flexShrink={0} />
                  <Text as="span" flex="1" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{s.name}</Text>
                  {badge && (
                    <Text as="span" fontSize="10px" fontWeight={700} px="7px" borderRadius="full"
                      color={badge.color} bg={badge.bg} flexShrink={0}>{badge.label}</Text>
                  )}
                </Menu.Item>
              )
            })}
            <Menu.Separator />
            <Menu.Item onClick={onGoHome}>
              <House size={13} /> Home — all streams
            </Menu.Item>
          </Menu.Content>
        </Menu>

        {issue.chip}

        {/* Chat pill ▾ + ＋ New chat — the adaptive panel's handover when a right pane
            takes its space. Same data source as the panel (no state loss). */}
        {chatControlsVisible && (
          <>
            {/* Breadcrumb separator: stream › chat — the two pills read as parent/child,
                not as two interchangeable dropdowns. */}
            <Text as="span" color="fg.muted" fontSize="13px" flexShrink={0} aria-hidden="true">›</Text>
            <Menu onOpenChange={(d: { open: boolean }) => { if (d.open) setChatQuery('') }}>
              <Menu.Trigger asChild>
                <Button
                  variant="ghost"
                  aria-label="Switch chat"
                  title="Chat in this project — switch"
                  display="inline-flex" alignItems="center" gap="6px"
                  h="28px" px="12px" borderRadius="full"
                  border="1px solid" borderColor="border.default"
                  fontSize="13px" fontWeight={500} color="fg.default"
                  maxW="260px"
                  _hover={{ bg: 'bg.hover' }}
                >
                  <Box as="span" color="fg.muted" flexShrink={0} display="inline-flex">
                    <MessageSquare size={13} />
                  </Box>
                  <PillLabel>Chat</PillLabel>
                  <Text as="span" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
                    {activeConv ? convTitle(activeConv) : 'New chat'}
                  </Text>
                  <ChevronDown size={12} />
                </Button>
              </Menu.Trigger>
              <Menu.Content minW="260px">
                <Box px="4px" pb="5px">
                  <Input
                    value={chatQuery}
                    onChange={(e: React.ChangeEvent<HTMLInputElement>) => setChatQuery(e.target.value)}
                    onKeyDown={(e: React.KeyboardEvent) => { if (e.key !== 'Escape') e.stopPropagation() }}
                    onClick={(e: React.MouseEvent) => e.stopPropagation()}
                    placeholder="Search chats…"
                    aria-label="Search chats"
                    fontSize="13px"
                    px="9px" py="6px" h="auto"
                  />
                </Box>
                <Menu.Item onClick={onNewChat} disabled={readOnly} color="accent.solid" fontWeight={700}>
                  <Plus size={13} /> Start a new chat
                </Menu.Item>
                {pinnedConvs.length > 0 && <Menu.Label>Pinned</Menu.Label>}
                {pinnedConvs.map(c => (
                  <ChatMenuRow key={c.id} conv={c} active={c.id === activeConvId}
                    onSelect={onSelectConversation} onPin={onPinConversation} />
                ))}
                <Menu.Label>Chats</Menu.Label>
                <Box maxH="264px" overflowY="auto">
                  {restConvs.map(c => (
                    <ChatMenuRow key={c.id} conv={c} active={c.id === activeConvId}
                      onSelect={onSelectConversation} onPin={onPinConversation} />
                  ))}
                </Box>
              </Menu.Content>
            </Menu>
            <Button
              variant="ghost"
              onClick={onNewChat}
              disabled={readOnly}
              h="28px" px="12px" borderRadius="6px"
              border="1px solid" borderColor="accent.solid" color="accent.solid"
              fontSize="12px" fontWeight={600}
              display="inline-flex" alignItems="center" gap="6px"
              _hover={{ bg: 'accent.subtle' }}
            >
              <Plus size={13} /> New chat
            </Button>
          </>
        )}

        <Box flex="1" />

        {providerHealth}

        <SegmentedControl
          size="sm"
          aria-label="View"
          value={sview}
          onChange={(v) => onSview(v as 'chat' | 'board')}
          items={[
            { value: 'chat', label: 'Chat', icon: <MessageSquare size={14} /> },
            { value: 'board', label: 'Board', icon: <LayoutGrid size={14} /> },
          ]}
        />

        {changesToggle}
        {statusSlot}

        {/* ⋯ overflow — Rename / Where's the code? / Target branch / Discard. The old
            header info icon + branch pill and the row hover-icons live here now. */}
        {!isGeneral && stream && (
          <Menu>
            <Menu.Trigger asChild>
              <Button
                variant="ghost"
                aria-label="Workstream options"
                w="28px" h="28px" minW="28px" p={0} borderRadius="6px"
                display="inline-flex" alignItems="center" justifyContent="center"
                color="fg.muted"
                _hover={{ bg: 'bg.hover', color: 'fg.default' }}
              >
                <MoreHorizontal size={14} />
              </Button>
            </Menu.Trigger>
            <Menu.Content>
              {/* Available for EVERY stream, terminal or not — the old header info icon
                  showed for all non-General streams (F6). */}
              <Menu.Item onClick={() => onShowInfo(stream)}>Where&rsquo;s the code?</Menu.Item>
              {actions.canModify && (
                <>
                  {actions.renameItem}
                  {issue.linkItem}
                  <Menu.Item onClick={() => setBranchOpen(true)}>
                    <Text as="span" flex="1">Target branch</Text>
                    <Text as="span" fontSize="11px" color="fg.muted" fontFamily="mono" maxW="120px"
                      overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{stream.target_branch}</Text>
                  </Menu.Item>
                  <Menu.Separator />
                  {actions.discardItem}
                </>
              )}
              {isTerminal(stream) && (
                <>
                  {stream.merge_state === 'shipped_to_branch' && (
                    <Menu.Item onClick={() => openPr(stream)}
                      title={`Landed on ${stream.target_branch} — not yet in ${stream.default_branch}. Open a PR to bring it in.`}>
                      <ExternalLink size={13} /> Open a PR into {stream.default_branch}
                    </Menu.Item>
                  )}
                  <Menu.Item onClick={() => onDismissShipped(stream.id)}
                    title="Dismiss — remove from the list (code is already merged)">
                    Dismiss from Home
                  </Menu.Item>
                </>
              )}
            </Menu.Content>
          </Menu>
        )}
      </Flex>

      {issue.strip}
      {actions.modals}
      {issue.modal}

      {/* Local / no-repo mode: where the shipped code landed and how to bring it into
          the default branch — replaces the old native alert. */}
      {landedStream && (
        <Modal open onOpenChange={(o: boolean) => { if (!o) setLandedStream(null) }}
          size="sm" aria-label="Where this code landed">
          <Modal.Body>
            <Text fontSize="15px" fontWeight={700} color="fg.default" mb="10px">Where this code landed</Text>
            <Text fontSize="13px" color="fg.default" lineHeight="1.55">
              This workstream landed on{' '}
              <Text as="span" fontFamily="mono" fontWeight={700}>{landedStream.target_branch}</Text>. Merge{' '}
              <Text as="span" fontFamily="mono" fontWeight={700}>{landedStream.target_branch}</Text> into{' '}
              <Text as="span" fontFamily="mono" fontWeight={700}>{landedStream.default_branch}</Text>{' '}
              in your editor to bring it into the default branch.
            </Text>
            <Flex justify="flex-end" mt="16px">
              <Button variant="ghost" onClick={() => setLandedStream(null)}>Close</Button>
            </Flex>
          </Modal.Body>
        </Modal>
      )}

      {/* Target branch — read-only info (the branch is chosen at creation, immutable). */}
      {branchOpen && stream && (
        <Modal open onOpenChange={(o: boolean) => { if (!o) setBranchOpen(false) }} size="sm" aria-label="Target branch">
          <Modal.Body>
            <Text fontSize="15px" fontWeight={700} color="fg.default" mb="10px">Branches</Text>
            {/* FB-27/FB-30: "ships into X" alone was incomplete even before attach mode (the work
                still lived on varic's own branch); on a user-owned branch it would be wrong. */}
            {stream.user_owned_branch ? (
              <Text fontSize="13px" color="fg.default" mb="6px">
                varic works on your branch{' '}
                <Text as="span" fontFamily="mono" fontWeight={700}>{stream.base_branch}</Text>{' '}
                and opens a pull request into{' '}
                <Text as="span" fontFamily="mono" fontWeight={700}>{stream.target_branch}</Text>.
              </Text>
            ) : (
              <Text fontSize="13px" color="fg.default" mb="6px">
                This workstream works on{' '}
                <Text as="span" fontFamily="mono" fontWeight={700}>{stream.base_branch}</Text>{' '}
                and ships into <Text as="span" fontFamily="mono" fontWeight={700}>{stream.target_branch}</Text>
                {stream.is_branch_target ? ' (not the default branch)' : ''}.
              </Text>
            )}
            <Text fontSize="12px" color="fg.muted" lineHeight="1.5">
              {stream.user_owned_branch
                ? 'Your history is never rewritten — no rebase, no force-push. Nothing reaches the target branch until you merge the pull request. Branches are chosen when a workstream is created and can’t be changed later.'
                : 'The target branch is chosen when a workstream is created and can’t be changed later.'}
            </Text>
            <Flex justify="flex-end" mt="16px">
              <Button variant="ghost" onClick={() => setBranchOpen(false)}>Close</Button>
            </Flex>
          </Modal.Body>
        </Modal>
      )}
    </>
  )
}
