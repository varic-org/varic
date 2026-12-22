import React, { useState } from 'react'
import { Box, Flex, Text, Button, Menu } from '@varic/ui'
import { GitBranch, MoreHorizontal } from '@varic/ui/icons'
import type { ConversationSummary, Stream } from '../../../services/devtoolsService'
import { summaryText } from '../ChatTab/helpers'
import { relativeTime } from '../ChatTab/messages'
import { streamDotToken, streamBadge } from '../Stream/streamStatus'
import { useStreamActions } from '../Stream/streamActions'

export function StreamCard({
  projectId,
  stream,
  latest,
  convState,
  onOpen,
  onNewChat,
  onStreamsChanged,
  onActionError,
}: {
  projectId: number
  stream: Stream
  latest: ConversationSummary | null   // most-recent conversation (null while loading/failed/none)
  // The lane's fetch state (fidelity finding 2): "No chats yet" may only render once
  // the fetch actually completed — in flight shows a quiet dash, a failure shows a
  // quiet degraded label. A failed fetch must never masquerade as an empty stream.
  convState: 'loading' | 'error' | 'ready'
  onOpen: () => void
  onNewChat: () => void
  onStreamsChanged: () => void
  /** Stream-action failures land in DevToolsPage's styled error toast. */
  onActionError: (msg: string) => void
}) {
  const [hovered, setHovered] = useState(false)
  const badge = streamBadge(stream)
  const latestTitle = latest ? (latest.title?.trim() || summaryText(latest.preview)) : null
  // FB-18: rename/discard without entering the room. Same hook the room's ⋯ menu uses,
  // so the items, the copy, the confirm and the gating are literally the same code.
  // No onDiscarded — Home has no open stream to strand (a room is never mounted here).
  const actions = useStreamActions({ projectId, stream, onStreamsChanged, onError: onActionError })

  return (
    <>
    <Flex
      direction="column"
      gap="8px"
      bg="bg.surface"
      border="1px solid"
      borderColor={hovered ? 'fg.muted' : 'border.default'}
      borderRadius="10px"
      p="14px 16px"
      cursor="pointer"
      transition="border-color 0.12s ease-out"
      role="button"
      tabIndex={0}
      aria-label={`Open workstream ${stream.name}`}
      onClick={onOpen}
      onKeyDown={(e: React.KeyboardEvent) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpen() } }}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <Flex align="center" gap="8px">
        {/* GitBranch = THE stream mark, everywhere a stream is named (cards, pill, menus). */}
        <Box as="span" color="fg.muted" display="inline-flex" flexShrink={0}>
          <GitBranch size={14} />
        </Box>
        <Box w="8px" h="8px" borderRadius="full" bg={streamDotToken(stream)} flexShrink={0} />
        <Text fontSize="14px" fontWeight={600} flex="1" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" color="fg.default">
          {stream.name}
        </Text>
        {badge && (
          <Text fontSize="10px" fontWeight={700} px="7px" py="1px" borderRadius="full" color={badge.color} bg={badge.bg} flexShrink={0}>
            {badge.label}
          </Text>
        )}
        {/* ⋯ overflow — same idiom as the room bar. Hover/focus-revealed like the card's
            ＋ New chat, kept visible while its menu is open (the menu portals out of the
            card, so `hovered` goes false the moment the pointer enters it). Clicks and
            keys stop at the trigger so the card's open-on-click never fires. */}
        {actions.canModify && (
          <Menu>
            <Menu.Trigger asChild>
              <Button
                variant="ghost"
                aria-label={`Workstream options for ${stream.name}`}
                title="Workstream options"
                onClick={(e: React.MouseEvent) => e.stopPropagation()}
                onKeyDown={(e: React.KeyboardEvent) => e.stopPropagation()}
                w="24px" h="24px" minW="24px" p={0} borderRadius="6px"
                display="inline-flex" alignItems="center" justifyContent="center"
                color="fg.muted"
                flexShrink={0}
                opacity={hovered ? 1 : 0}
                transition="opacity 0.12s"
                _focusVisible={{ opacity: 1 }}
                _open={{ opacity: 1 }}
                _hover={{ bg: 'bg.hover', color: 'fg.default' }}
              >
                <MoreHorizontal size={14} />
              </Button>
            </Menu.Trigger>
            {/* Stopping at the TRIGGER is not enough. Menu.Content is portaled to
                document.body, but React bubbles synthetic events through the REACT
                tree — where this menu is still a child of the card — so a click on
                Rename or Discard reached the card's onClick and opened the stream
                behind the modal. The item handlers must stop here too. */}
            <Menu.Content
              onClick={(e: React.MouseEvent) => e.stopPropagation()}
              onKeyDown={(e: React.KeyboardEvent) => e.stopPropagation()}
            >
              {actions.renameItem}
              <Menu.Separator />
              {actions.discardItem}
            </Menu.Content>
          </Menu>
        )}
      </Flex>
      <Text fontSize="13px" color="fg.muted" lineHeight="1.45" lineClamp={2} minH="2.6em">
        {/* What the agent last said; backends without the field (older/local) fall
            back to `preview` (the first user message). */}
        {latest ? (summaryText(latest.last_agent_snippet) || summaryText(latest.preview)) : ''}
      </Text>
      {/* FB-27/FB-30: no Home surface rendered a stream's branch at all, so the mode would have
          been invisible on the very page both reports were filed from. `yours` earns its place
          because it changes what Ship does — a PR instead of moving the target ref. */}
      <Flex align="center" gap="6px" fontFamily="mono" fontSize="11px" color="fg.muted"
            overflow="hidden" whiteSpace="nowrap">
        <Text as="span" color="fg.default" overflow="hidden" textOverflow="ellipsis"
              bg={stream.user_owned_branch ? 'accent.subtle' : undefined}
              borderRadius={stream.user_owned_branch ? '4px' : undefined}
              px={stream.user_owned_branch ? '5px' : undefined}>
          {stream.base_branch}
        </Text>
        {stream.user_owned_branch && (
          <Text as="span" fontFamily="body" fontSize="9.5px" fontWeight={700} letterSpacing="0.06em"
                color="accent.solid" flexShrink={0}>
            YOURS
          </Text>
        )}
        <Text as="span" flexShrink={0}>→</Text>
        <Text as="span" overflow="hidden" textOverflow="ellipsis">{stream.target_branch}</Text>
      </Flex>
      <Flex align="center" gap="8px" mt="auto" pt="2px">
        <Text fontSize="12px" color="fg.muted" flex="1" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
          {stream.build ? 'Built by chatting' : latest ? (
            <>
              Continue · <Text as="span" color="fg.default" fontWeight={600}>{latestTitle}</Text>{' '}
              <Text as="span" opacity={0.8}>{relativeTime(latest.latest_activity)}</Text>
            </>
          ) : convState === 'ready' ? 'No chats yet'
            : convState === 'error' ? 'Couldn’t load chats'
            : '…'}
        </Text>
        {!stream.build && <Button
          variant="plain"
          onClick={(e: React.MouseEvent) => { e.stopPropagation(); onNewChat() }}
          fontSize="12px"
          fontWeight={600}
          color="accent.solid"
          px="8px"
          py="3px"
          h="auto"
          minH="auto"
          borderRadius="5px"
          opacity={hovered ? 1 : 0}
          transition="opacity 0.12s"
          flexShrink={0}
          _hover={{ bg: 'accent.subtle' }}
          aria-label={`New chat in ${stream.name}`}
        >
          ＋ New chat
        </Button>}
      </Flex>
    </Flex>
    {/* Siblings of the card, never children — a modal's clicks/keys must not bubble
        into the card's open-on-click. */}
    {actions.modals}
    </>
  )
}
