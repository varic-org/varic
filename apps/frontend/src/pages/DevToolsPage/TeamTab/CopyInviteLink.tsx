import { CopyValue, CopyValueView, copyText, type CopyWords, type Place } from '../../../components/CopyValue'

export const copyLink = copyText

const words = (email: string): CopyWords => ({
  label: `Copy invite link for ${email}`,
  field: `Invite link for ${email}`,
  copied: `Invite link for ${email} copied.`,
  text: 'Copy link',
  failed: 'Couldn’t copy — the link is shown in a text field.',
  manual: 'Copy this link manually (⌘C / Ctrl+C).',
  // Measured width of "Copy link" at sm.
  minW: '106px',
})

interface CopyInviteLinkViewProps {
  url: string
  email: string
  copied: boolean
  failed: boolean
  announce: string
  onCopy: () => void
  children: Place
}

export function CopyInviteLinkView({ url, email, ...rest }: CopyInviteLinkViewProps) {
  return <CopyValueView value={url} words={words(email)} {...rest} />
}

interface CopyInviteLinkProps {
  // Null for a non-admin or an expired invite — the backend decides; both parts are then null.
  url?: string | null
  email: string
  children: Place
}

export function CopyInviteLink({ url, email, children }: CopyInviteLinkProps) {
  if (!url) return <>{children(null, null)}</>
  return <CopyValue value={url} words={words(email)}>{children}</CopyValue>
}
