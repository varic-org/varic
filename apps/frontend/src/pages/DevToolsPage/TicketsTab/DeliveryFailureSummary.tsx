import { useId } from 'react'
import type { MouseEvent, Ref } from 'react'
import { Button, Code, Flex, Link, Text, Tooltip } from '@varic/ui'
import type { TextProps } from '@varic/ui'
import type { DeliveryAction, FailureFace } from './deliveryFailure'
import { BUSY_TIP, ISSUE_KEYS_HREF, OPEN_NAMING, RECONNECT, RECONNECT_HREF, RENAME, RETRY, firstServerLine } from './deliveryFailure'

/**
 * The cause line, with a branch name in mono where the sentence names one. `oneLine` (the
 * card): cut to the width with an ellipsis, the whole name in a tooltip.
 */
export function FailureCause({ face, oneLine, ...rest }: { face: FailureFace; oneLine?: boolean } & TextProps) {
  const line = (
    <Text {...rest} truncate={oneLine}>
      {face.lead}
      {face.name && (
        <Code variant="plain" textStyle="codeSmall" fontSize="inherit" wordBreak={oneLine ? undefined : 'break-all'}>
          {face.name}
        </Code>
      )}
      {face.tail}
    </Text>
  )
  return oneLine && face.name ? <Tooltip label={face.name}>{line}</Tooltip> : line
}

interface ActionsProps {
  face: FailureFace
  /** A sync or ship is running on this Workstream. */
  busy: boolean
  /** A same-name retry is with the runner. */
  delivering: boolean
  onRename: () => void
  onRetry: () => void
  renameLabel?: string
  renameRef?: Ref<HTMLButtonElement>
  mt?: string
}

/** The one primary and at most one secondary, chosen by the failure's kind. */
export function DeliveryActions({ face, busy, delivering, onRename, onRetry, renameLabel, renameRef, mt = '6px' }: ActionsProps) {
  const busyId = useId()
  if (!face.primary) return null
  const stop = (fn: () => void) => (e: MouseEvent) => { e.stopPropagation(); if (!busy) fn() }
  const blocked = busy || delivering
  const one = (action: DeliveryAction, primary: boolean) => {
    const variant = primary ? (face.primarySolid ? 'solid' : 'outline') : action === 'retry' ? 'outline' : 'ghost'
    if (action === 'reconnect' || action === 'naming') {
      return (
        <Link key={action} href={action === 'naming' ? ISSUE_KEYS_HREF : RECONNECT_HREF} onClick={e => e.stopPropagation()} textStyle="bodySmall" color="accent.solid" alignSelf="center">
          {action === 'naming' ? OPEN_NAMING : RECONNECT}
        </Link>
      )
    }
    const button = (
      <Button
        key={action}
        ref={action === 'rename' ? renameRef : undefined}
        size="sm"
        variant={variant}
        // Focusable while a sync runs, so the reason is reachable by keyboard too.
        aria-disabled={blocked || undefined}
        aria-describedby={busy ? busyId : undefined}
        aria-label={action === 'rename' ? renameLabel : undefined}
        disabled={delivering && !busy}
        opacity={busy ? 0.5 : undefined}
        cursor={busy ? 'not-allowed' : undefined}
        onClick={stop(action === 'rename' ? onRename : onRetry)}
      >
        {action === 'rename' ? RENAME : delivering ? 'Delivering…' : RETRY}
      </Button>
    )
    return busy ? <Tooltip key={action} label={BUSY_TIP}>{button}</Tooltip> : button
  }
  return (
    <Flex wrap="wrap" gap="6px" mt={mt} align="center">
      {one(face.primary, true)}
      {face.secondary && one(face.secondary, false)}
      {busy && <Text id={busyId} srOnly>{BUSY_TIP}</Text>}
    </Flex>
  )
}

interface SummaryProps extends Omit<ActionsProps, 'mt' | 'renameRef'> {
  serverText: string
}

/** Inside the card's existing danger box: the cause, GitHub's first line, the actions. */
export function DeliveryFailureSummary({ face, serverText, ...actions }: SummaryProps) {
  const first = face.showsText ? firstServerLine(serverText) : ''
  return (
    <>
      <FailureCause face={face} oneLine textStyle="caption" fontSize="10px" lineHeight="1.4" color="fg.default" mt="2px" />
      {first && (
        <Text textStyle="codeSmall" fontSize="9px" color="fg.muted" mt="3px" wordBreak="break-word" lineClamp={2}>
          {first}
        </Text>
      )}
      <DeliveryActions face={face} {...actions} />
    </>
  )
}
