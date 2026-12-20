import { Flex } from '@varic/ui'

export type WorkspaceMarkSize = 'sm' | 'md'

const MARK_SIZE: Record<WorkspaceMarkSize, { box: string; font: string }> = {
  sm: { box: '18px', font: '10px' },
  md: { box: '32px', font: '14px' },
}

// Deliberately no danger tone: a red workspace mark reads as "something is wrong
// with this workspace" every time the user glances at the nav.
const MARK_TONES = [
  { bg: 'accent.subtle', fg: 'accent.solid' },
  { bg: 'info.subtle', fg: 'info.solid' },
  { bg: 'success.subtle', fg: 'success.solid' },
  { bg: 'warning.subtle', fg: 'warning.solid' },
  { bg: 'type.frontend.subtle', fg: 'type.frontend.solid' },
  { bg: 'type.fullstack.subtle', fg: 'type.fullstack.solid' },
] as const

// Keyed on the slug, not the name: the slug is globally unique and immutable in
// practice, so a workspace keeps the same colour after someone renames it.
function toneForSlug(slug: string) {
  let hash = 0
  for (let i = 0; i < slug.length; i++) hash = (hash * 31 + slug.charCodeAt(i)) | 0
  return MARK_TONES[Math.abs(hash) % MARK_TONES.length]
}

export interface WorkspaceMarkProps {
  name: string
  slug: string
  size?: WorkspaceMarkSize
}

// Renders as a <span> so it stays valid inside the trigger <button> and inside the
// <span>-based rows in the menu.
export function WorkspaceMark({ name, slug, size = 'sm' }: WorkspaceMarkProps) {
  const tone = toneForSlug(slug)
  const dims = MARK_SIZE[size]
  const letter = (name.trim().charAt(0) || slug.charAt(0) || '?').toUpperCase()
  return (
    <Flex
      as="span"
      aria-hidden="true"
      display="inline-flex"
      align="center"
      justify="center"
      flexShrink={0}
      w={dims.box}
      h={dims.box}
      borderRadius="6px"
      bg={tone.bg}
      color={tone.fg}
      fontSize={dims.font}
      fontWeight={700}
      lineHeight="1"
    >
      {letter}
    </Flex>
  )
}
