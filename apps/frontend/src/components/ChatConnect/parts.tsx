// The small pieces every chat app's dialog (Slack, Teams), the Agents card and the trigger form
// share. A leaf: it imports nothing from the vendor directories.
import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Text, toaster } from '@varic/ui'
import { CircleAlert, Copy, Info, Laptop, Users } from '@varic/ui/icons'

export const KindIcon = ({ kind }: { kind: 'cloud' | 'computer' }) => (kind === 'cloud' ? <Users size={16} /> : <Laptop size={16} />)

/** Bold, in the vendor's own words: what to click there. */
export const UI = ({ children }: { children: ReactNode }) => <Text as="span" fontWeight={600} color="fg.default">{children}</Text>

/** Numbered sub-steps, in the vendor's own labels. */
export function Path({ items }: { items: ReactNode[] }) {
  return <Box as="ol" m="0" pl="20px" fontSize="13px" color="fg.muted" lineHeight="1.7">
    {items.map((x, i) => <li key={i}>{x}</li>)}
  </Box>
}

export function Note({ children }: { children: ReactNode }) {
  return <Flex gap="8px" align="flex-start" fontSize="13px" color="fg.muted">
    <Box mt="2px" flexShrink={0}><Info size={14} /></Box><Text as="span">{children}</Text>
  </Flex>
}

/** One failure: what happened, the one fix, its buttons, and the vendor's own word under Details. */
/** `focus`: take focus when it appears (a refusal after a save), so keyboard users land on it. */
export function Alert({ what, fix, vendor, said, focus, children }: {
  what: string; fix: ReactNode; vendor: string; said?: string; focus?: boolean; children?: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!focus) return
    const frame = requestAnimationFrame(() => ref.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [focus, what])
  return <Flex ref={ref} tabIndex={-1} outline="none" role="alert" gap="10px" p="12px 14px" borderRadius="8px" bg="danger.subtle" color="danger.solid">
    <Box mt="2px" flexShrink={0}><CircleAlert size={16} /></Box>
    <Flex direction="column" gap="6px" flex="1" minW="0" color="fg.default">
      <Text fontWeight={600}>{what}</Text>
      <Text fontSize="13px" color="fg.muted">{fix}</Text>
      {children && <Flex gap="8px" wrap="wrap" align="center">{children}</Flex>}
      {said && <Box as="details" fontSize="12px" color="fg.muted"><summary>Details from {vendor}</summary>
        <Text as="code" fontFamily="mono">{said}</Text></Box>}
    </Flex>
  </Flex>
}

/** What a connection is, as label/value lines. */
export function Facts({ rows }: { rows: [string, string][] }) {
  return <Box as="dl" display="grid" gridTemplateColumns="130px 1fr" rowGap="4px" m="0" fontSize="13px">
    {rows.map(([t, d]) => <Box key={t} display="contents"><Text as="dt" color="fg.muted">{t}</Text><Text as="dd" m="0">{d || '—'}</Text></Box>)}
  </Box>
}

/** "Who does this?" with the one button that copies the steps for whoever does. */
export function WhoDoes({ body, button, onCopy }: { body: string; button: string; onCopy: () => void }) {
  return <Flex gap="12px" align="center" wrap="wrap" p="12px 14px" borderRadius="8px" bg="bg.subtle">
    <Box flex="1" minW="240px"><Text fontWeight={600} fontSize="13.5px">Who does this?</Text>
      <Text fontSize="13px" color="fg.muted">{body}</Text></Box>
    <Button size="sm" variant="outline" onClick={onCopy}><Copy size={13} />{button}</Button>
  </Flex>
}

export async function copyText(text: string, done: string) {
  try { await navigator.clipboard.writeText(text); toaster.create({ description: done }) }
  catch { toaster.create({ description: 'Couldn’t copy here — select the text and copy it yourself' }) }
}

/** A save the vendor refused carries which part to fix; anything else is a plain failure. */
export function refusalOf<T extends { code: string }>(e: unknown): T | null {
  const data = (e as { response?: { data?: Partial<T> } }).response?.data
  return data && typeof data.code === 'string' ? data as T : null
}

export const LinkButton = ({ onClick, children }: { onClick: () => void; children: ReactNode }) =>
  <Button variant="link" size="sm" onClick={onClick}>{children}</Button>
