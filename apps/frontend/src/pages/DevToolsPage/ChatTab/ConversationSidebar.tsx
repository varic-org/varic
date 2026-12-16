import React, { useState, useRef } from 'react'
import { Star, Pencil, Trash2, Plus, Users, Lock } from '@varic/ui/icons'
import { Box, Flex, Text, Input, Button, Modal } from '@varic/ui'
import { TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal } from '../../../design-system'
import { devtoolsService } from '../../../services'
import type { ChatScope, ConversationSummary } from '../../../services/devtoolsService'
import { summaryText } from './helpers'
import { relativeTime } from './messages'
import { SHARE_FILES_NOTE } from './cloudSync'
import { shareChat } from './useCloudSync'
import { ConversationListSkeleton } from './ChatSkeletons'

function ConversationItem({
  conv,
  isActive,
  scope,
  workspaceId,
  onSelect,
  onRenamed,
  onRenameError,
  onDelete,
  onPin,
}: {
  conv: ConversationSummary
  isActive: boolean
  scope: ChatScope
  workspaceId: number | null
  onSelect: (id: string) => void
  onRenamed: (id: string, updated: ConversationSummary) => void
  onRenameError: (msg: string) => void
  onDelete: (id: string) => void
  onPin: (id: string) => void
}) {
  const [hovered, setHovered]             = useState(false)
  const [editing, setEditing]             = useState(false)
  const [editValue, setEditValue]         = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const inputRef                          = useRef<HTMLInputElement>(null)

  // summaryText, not the raw bytes: both of these are message content, and a plan or
  // questions turn's metadata fence is plumbing that has no business in a list row.
  const displayTitle = conv.title?.trim() || summaryText(conv.preview)
  const displayPreview = conv.sync_note || summaryText(conv.last_agent_snippet) || summaryText(conv.preview)
  const showPreview = displayPreview && displayPreview !== displayTitle
  // R560: a teammate's shared chat is read-only here — no rename, delete, pin or share.
  // A hosted chat with no copy here is opened (taken in) before it can be changed.
  const theirs = conv.mine === false || !!conv.hosted_only
  const shared = conv.visibility === 'shared'

  const toggleShare = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (workspaceId === null) return
    shareChat(conv, workspaceId, !shared)
      .then(updated => onRenamed(conv.id, updated))
      .catch(() => onRenameError('Couldn’t change who can see this chat. Please try again.'))
  }

  const startEdit = (e: React.MouseEvent) => {
    e.stopPropagation()
    setEditValue(conv.title ?? '')
    setEditing(true)
    setTimeout(() => inputRef.current?.focus(), 0)
  }

  const commitEdit = () => {
    const trimmed = editValue.trim()
    setEditing(false)
    setEditValue('')
    devtoolsService.renameConversation(conv.id, trimmed, scope)
      .then(updated => onRenamed(conv.id, updated))
      .catch(() => onRenameError('Failed to rename conversation. Please try again.'))
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') { e.preventDefault(); commitEdit() }
    if (e.key === 'Escape') { e.preventDefault(); setEditing(false); setEditValue('') }
  }

  return (
    <>
      <Flex
        role="button"
        tabIndex={editing ? -1 : 0}
        align="flex-start"
        gap="8px"
        w="100%"
        textAlign="left"
        px="10px"
        py="8px"
        borderRadius="8px"
        border="1px solid"
        borderColor={isActive ? 'accent.muted' : 'transparent'}
        borderLeft="3px solid"
        borderLeftColor={isActive ? 'accent.solid' : 'transparent'}
        bg={isActive ? 'bg.surface' : hovered ? 'bg.hover' : 'transparent'}
        cursor={editing ? 'default' : 'pointer'}
        transition="background 0.1s, border-color 0.1s"
        flexShrink={0}
        onClick={() => { if (!editing) onSelect(conv.id) }}
        onKeyDown={(e) => {
          if (editing) return
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onSelect(conv.id)
          }
        }}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        aria-current={isActive ? 'page' : undefined}
        _focusVisible={{ boxShadow: '0 0 0 2px var(--chakra-colors-accent-muted)' }}
      >
        {editing ? (
          <Input
            ref={inputRef}
            value={editValue}
            onChange={e => setEditValue(e.target.value)}
            onKeyDown={handleKeyDown}
            onBlur={commitEdit}
            placeholder={summaryText(conv.preview)}
            fontSize="13px"
            h="auto"
            px="6px"
            py="3px"
            borderRadius="4px"
            onClick={e => e.stopPropagation()}
          />
        ) : (
          <>
            <Box
              w="7px"
              h="7px"
              mt="5px"
              borderRadius="full"
              bg={isActive ? 'accent.muted' : 'border.default'}
              opacity={isActive ? 1 : 0.55}
              flexShrink={0}
            />
            <Box flex="1" minW={0}>
              <Flex align="center" gap="6px" minW={0}>
                <Text
                  fontSize="13px"
                  fontWeight={isActive ? 700 : 600}
                  color="fg.default"
                  flex="1"
                  minW={0}
                  overflow="hidden"
                  whiteSpace="nowrap"
                  textOverflow="ellipsis"
                >
                  {displayTitle}
                </Text>
                {(hovered || isActive) && !theirs && (
                  <Flex align="center" gap="2px" flexShrink={0}>
                    {workspaceId !== null && (
                      <Button
                        variant="plain"
                        title={shared ? 'Shared with the workspace — make private' : `Only you — share with the workspace${conv.cloud_id ? `. ${SHARE_FILES_NOTE}` : ''}`}
                        aria-label={shared ? 'Make conversation private' : 'Share conversation with workspace'}
                        aria-pressed={shared}
                        onClick={toggleShare}
                        color={shared ? 'accent.solid' : 'fg.muted'}
                        px="1px"
                        h="auto"
                        minH="auto"
                        flexShrink={0}
                        opacity={shared ? 1 : 0.75}
                        display="flex"
                        alignItems="center"
                        _hover={{ opacity: 1 }}
                      >
                        {shared ? <Users size={12} /> : <Lock size={12} />}
                      </Button>
                    )}
                    <Button
                      variant="plain"
                      title="Rename conversation"
                      aria-label="Rename conversation"
                      onClick={startEdit}
                      color="fg.muted"
                      px="1px"
                      h="auto"
                      minH="auto"
                      flexShrink={0}
                      opacity={0.75}
                      display="flex"
                      alignItems="center"
                      _hover={{ opacity: 1, color: 'fg.default' }}
                    >
                      <Pencil size={12} />
                    </Button>
                    <Button
                      variant="plain"
                      title="Delete conversation"
                      aria-label="Delete conversation"
                      onClick={(e) => { e.stopPropagation(); setConfirmDelete(true) }}
                      color="fg.muted"
                      px="1px"
                      h="auto"
                      minH="auto"
                      flexShrink={0}
                      opacity={0.75}
                      display="flex"
                      alignItems="center"
                      _hover={{ opacity: 1, color: 'danger.solid' }}
                    >
                      <Trash2 size={12} />
                    </Button>
                    <Button
                      variant="plain"
                      title={conv.pinned ? 'Unpin conversation' : 'Pin conversation'}
                      aria-label={conv.pinned ? 'Unpin conversation' : 'Pin conversation'}
                      onClick={(e) => { e.stopPropagation(); onPin(conv.id) }}
                      color={conv.pinned ? 'accent.solid' : 'fg.muted'}
                      px="1px"
                      h="auto"
                      minH="auto"
                      flexShrink={0}
                      opacity={conv.pinned ? 1 : 0.75}
                      display="flex"
                      alignItems="center"
                      _hover={{ opacity: 1 }}
                    >
                      <Star size={13} fill={conv.pinned ? 'currentColor' : 'none'} />
                    </Button>
                  </Flex>
                )}
                {!hovered && !isActive && shared && !theirs && (
                  <Users size={12} aria-label="Shared with the workspace" style={{ color: 'var(--chakra-colors-fg-muted)', flexShrink: 0 }} />
                )}
                {!hovered && !isActive && conv.pinned && (
                  <Star size={12} color="currentColor" fill="currentColor" style={{ color: 'var(--chakra-colors-accent-solid)', flexShrink: 0 }} />
                )}
              </Flex>
              <Flex align="center" gap="6px" mt="2px" minW={0}>
                {conv.mine === false && (
                  <Text fontSize="11px" color="fg.muted" flexShrink={0}>by {conv.author || 'a teammate'}</Text>
                )}
                {showPreview && (
                  <Text
                    fontSize="11px"
                    color="fg.muted"
                    flex="1"
                    minW={0}
                    overflow="hidden"
                    whiteSpace="nowrap"
                    textOverflow="ellipsis"
                  >
                    {displayPreview}
                  </Text>
                )}
                <Text fontSize="11px" color="fg.muted" flexShrink={0} fontVariantNumeric="tabular-nums" ml={showPreview ? 'auto' : 0}>
                  {relativeTime(conv.latest_activity)}
                </Text>
              </Flex>
            </Box>
          </>
        )}
      </Flex>

      {/* Confirmation modal */}
      <Modal
        open={confirmDelete}
        onOpenChange={(open) => { if (!open) setConfirmDelete(false) }}
        size="sm"
        aria-label="Delete conversation"
      >
        <Modal.Body>
          <Text fontSize="14px" fontWeight={600} color="fg.default" mb="10px">
            Delete conversation?
          </Text>
          <Text fontSize="14px" color="fg.muted" mb="20px" lineHeight="1.55">
            Are you sure? This will permanently delete this conversation and all its messages.
          </Text>
          <Flex gap="10px" justify="flex-end">
            <Button variant="ghost" onClick={() => setConfirmDelete(false)}>Cancel</Button>
            <Button
              onClick={() => { setConfirmDelete(false); onDelete(conv.id) }}
              bg="danger.solid"
              color="fg.onAccent"
              _hover={{ bg: 'danger.solid', opacity: 0.9 }}
            >
              Delete
            </Button>
          </Flex>
        </Modal.Body>
      </Modal>
    </>
  )
}

// The room's adaptive chat panel (left, fixed 248px): ＋ New chat · search ·
// Pinned / Chats sections with star pin-on-hover. It hides when the preview (or the
// board) takes the width — the room bar's chat pill ▾ carries the same data then.
// The old collapse toggle + drag-to-resize persistence are gone (one panel).
export function ConversationSidebar({
  conversations,
  loading = false,
  activeId,
  scope,
  workspaceId,
  readOnly = false,
  onSelect,
  onNew,
  onConversationsChange,
  onRenameError,
  onDeleted,
  onPin,
}: {
  conversations: ConversationSummary[]
  loading?: boolean   // the list is still being fetched
  activeId: string | null
  scope: ChatScope
  workspaceId: number | null
  readOnly?: boolean   // shipped-stream lock: New Chat is disabled (aria-disabled + tooltip)
  onSelect: (id: string) => void
  onNew: () => void
  onConversationsChange: (updated: ConversationSummary[]) => void
  onRenameError: (msg: string) => void
  onDeleted: (id: string) => void
  onPin: (id: string) => void
}) {
  const [query, setQuery] = useState('')

  const handleRenamed = (id: string, updated: ConversationSummary) => {
    onConversationsChange(conversations.map(c => c.id === id ? updated : c))
  }

  // Shipped-stream lock: aria-disabled (NOT html disabled) keeps the button focusable
  // and hoverable so the explanatory tooltip below can still show.
  const withReadOnlyTooltip = (trigger: React.ReactElement) => !readOnly ? trigger : (
    <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
      <TooltipTrigger asChild>{trigger}</TooltipTrigger>
      <Portal>
        <TooltipPositioner>
          <TooltipContent
            bg="bg.surface"
            color="fg.muted"
            border="1px solid"
            borderColor="border.default"
            borderRadius="6px"
            px="10px"
            py="6px"
            fontSize="12px"
            maxW="240px"
            boxShadow="md"
          >
            This workstream shipped — new chats go in General or a new workstream.
          </TooltipContent>
        </TooltipPositioner>
      </Portal>
    </TooltipRoot>
  )

  const matches = (c: ConversationSummary) =>
    !query || (c.title?.trim() || summaryText(c.preview)).toLowerCase().includes(query.toLowerCase())
  const mine = conversations.filter(c => c.mine !== false && matches(c))
  const pinnedConvs   = mine.filter(c => c.pinned)
  const unpinnedConvs = mine.filter(c => !c.pinned)
  const sharedWithMe  = conversations.filter(c => c.mine === false && matches(c))

  const sectionLabel = (label: string) => (
    <Text
      textStyle="caption"
      fontSize="10px"
      fontWeight={700}
      letterSpacing="0.08em"
      textTransform="uppercase"
      color="fg.muted"
      px="8px"
      pt="9px"
      pb="3px"
      flexShrink={0}
    >
      {label}
    </Text>
  )

  return (
    <Flex
      direction="column"
      gap="2px"
      w="268px"
      minW="268px"
      flexShrink={0}
      h="100%"
      bg="bg.subtle"
      borderRight="1px solid"
      borderColor="border.default"
      p="10px"
      overflowY="auto"
      aria-label={typeof scope === 'number' ? 'Chats in this project' : 'Chats in this workspace'}
    >
      {withReadOnlyTooltip(
        <Button
          variant="ghost"
          onClick={() => { if (!readOnly) onNew() }}
          aria-disabled={readOnly || undefined}
          display="flex"
          alignItems="center"
          justifyContent="center"
          gap="6px"
          h="30px"
          minH="30px"
          border="1px solid"
          borderColor="accent.solid"
          color="accent.solid"
          borderRadius="6px"
          fontSize="13px"
          fontWeight={700}
          mb="6px"
          flexShrink={0}
          cursor={readOnly ? 'not-allowed' : 'pointer'}
          opacity={readOnly ? 0.45 : 1}
          _hover={{ bg: readOnly ? 'transparent' : 'accent.subtle' }}
        >
          <Plus size={14} /> New chat
        </Button>
      )}

      <Box mb="2px" flexShrink={0}>
        <Input
          value={query}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => setQuery(e.target.value)}
          placeholder="Search chats…"
          aria-label="Search chats"
          fontSize="12px"
          px="9px"
          py="6px"
          h="32px"
          borderRadius="7px"
          bg="bg.canvas"
        />
      </Box>

      {conversations.length === 0 && loading && <ConversationListSkeleton />}
      {conversations.length === 0 && !loading && (
        <Text fontSize="11px" color="fg.muted" px="8px" py="14px">
          No conversations yet.
        </Text>
      )}

      {pinnedConvs.length > 0 && (
        <>
          {sectionLabel('Pinned')}
          {pinnedConvs.map(conv => (
            <ConversationItem
              key={conv.id}
              conv={conv}
              isActive={conv.id === activeId}
              scope={scope}
              workspaceId={workspaceId}
              onSelect={onSelect}
              onRenamed={handleRenamed}
              onRenameError={onRenameError}
              onDelete={onDeleted}
              onPin={onPin}
            />
          ))}
        </>
      )}
      {(unpinnedConvs.length > 0 || pinnedConvs.length > 0) && sectionLabel('Chats')}
      {unpinnedConvs.map(conv => (
        <ConversationItem
          key={conv.id}
          conv={conv}
          isActive={conv.id === activeId}
          scope={scope}
          workspaceId={workspaceId}
          onSelect={onSelect}
          onRenamed={handleRenamed}
          onRenameError={onRenameError}
          onDelete={onDeleted}
          onPin={onPin}
        />
      ))}
      {sharedWithMe.length > 0 && sectionLabel('Shared with me')}
      {sharedWithMe.map(conv => (
        <ConversationItem
          key={conv.id}
          conv={conv}
          isActive={conv.id === activeId}
          scope={scope}
          workspaceId={workspaceId}
          onSelect={onSelect}
          onRenamed={handleRenamed}
          onRenameError={onRenameError}
          onDelete={onDeleted}
          onPin={onPin}
        />
      ))}
    </Flex>
  )
}
