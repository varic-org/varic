import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Input, Span, Text } from '@varic/ui'
import { Check, Copy } from '@varic/ui/icons'

const ANNOUNCE_MS = 2000

/** Plain-http self-host has no `navigator.clipboard` at all — the expected case there,
 *  so it resolves false like a refused write rather than throwing. */
export function copyLink(url: string, clipboard: Pick<Clipboard, 'writeText'> | undefined): Promise<boolean> {
  if (!clipboard) return Promise.resolve(false)
  return clipboard.writeText(url).then(() => true, () => false)
}

/** `children` places the two parts: the button sits in the row's actions, the fallback
 *  spans the full row underneath it. */
type Place = (button: ReactNode, fallback: ReactNode) => ReactNode

interface CopyInviteLinkViewProps {
  url: string
  email: string
  copied: boolean
  failed: boolean
  announce: string
  onCopy: () => void
  children: Place
}

export function CopyInviteLinkView({ url, email, copied, failed, announce, onCopy, children }: CopyInviteLinkViewProps) {
  const button = (
    <>
      <Button
        size="sm"
        variant="ghost"
        flexShrink={0}
        // Measured width of "Copy link" at sm, so "Copied" doesn't shrink the button.
        minW="106px"
        gap="6px"
        aria-label={`Copy invite link for ${email}`}
        onClick={onCopy}
      >
        {copied
          ? <Span display="inline-flex" color="success.solid"><Check size={14} /></Span>
          : <Copy size={14} />}
        {copied ? 'Copied' : 'Copy link'}
      </Button>
      <Span srOnly role="status" aria-live="polite">{announce}</Span>
    </>
  )
  // Persists until the row unmounts: someone copying by hand may need the time.
  const fallback = failed && (
    <Box w="100%" mt="8px">
      <Input
        size="sm"
        readOnly
        value={url}
        aria-label={`Invite link for ${email}`}
        autoFocus
        onFocus={e => e.currentTarget.select()}
      />
      <Text textStyle="caption" color="fg.muted" mt="4px">
        Copy this link manually (⌘C / Ctrl+C).
      </Text>
    </Box>
  )
  return <>{children(button, fallback)}</>
}

interface CopyInviteLinkProps {
  // Null for a non-admin or an expired invite — the backend decides; both parts are then null.
  url?: string | null
  email: string
  children: Place
}

export function CopyInviteLink({ url, email, children }: CopyInviteLinkProps) {
  const [copied, setCopied] = useState(false)
  const [failed, setFailed] = useState(false)
  const [announce, setAnnounce] = useState('')
  const timer = useRef<ReturnType<typeof setTimeout>>()
  useEffect(() => () => clearTimeout(timer.current), [])

  if (!url) return <>{children(null, null)}</>

  const onCopy = () => {
    void copyLink(url, navigator.clipboard).then(ok => {
      clearTimeout(timer.current)
      setCopied(ok)
      if (!ok) setFailed(true)
      setAnnounce(ok ? `Invite link for ${email} copied.` : 'Couldn’t copy — the link is shown in a text field.')
      timer.current = setTimeout(() => { setCopied(false); setAnnounce('') }, ANNOUNCE_MS)
    })
  }

  return (
    <CopyInviteLinkView url={url} email={email} copied={copied} failed={failed} announce={announce} onCopy={onCopy}>
      {children}
    </CopyInviteLinkView>
  )
}
