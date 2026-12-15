// A ghost Copy button for one value, with the fallback a plain-http self-host needs: there is no
// `navigator.clipboard` at all on http, so a read-only selected field to copy by hand is the
// expected path there, not an edge case. "Copied" holds 2s; a screen reader hears either outcome.
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Input, Span, Text } from '@varic/ui'
import { Check, Copy } from '@varic/ui/icons'

const ANNOUNCE_MS = 2000

/** Resolves false, never throws, when there is no clipboard or the write is refused. */
export function copyText(text: string, clipboard: Pick<Clipboard, 'writeText'> | undefined): Promise<boolean> {
  if (!clipboard) return Promise.resolve(false)
  return clipboard.writeText(text).then(() => true, () => false)
}

/** Places the two parts: the button in the row's actions, the fallback full width under it. */
export type Place = (button: ReactNode, fallback: ReactNode) => ReactNode

export interface CopyWords {
  /** The button's accessible name. */
  label: string
  /** The fallback field's accessible name. */
  field: string
  /** Announced after a copy. */
  copied: string
  /** The button's text before a copy. */
  text?: string
  failed?: string
  manual?: string
  /** Wide enough for `text`, so "Copied" doesn't shrink the button. */
  minW?: string
}

const both: Place = (button, fallback) => <>{button}{fallback}</>

interface CopyValueViewProps {
  value: string
  words: CopyWords
  copied: boolean
  failed: boolean
  announce: string
  onCopy: () => void
  children?: Place
}

export function CopyValueView({ value, words, copied, failed, announce, onCopy, children = both }: CopyValueViewProps) {
  const button = (
    <>
      <Button size="sm" variant="ghost" flexShrink={0} minW={words.minW} gap="6px" aria-label={words.label} onClick={onCopy}>
        {copied
          ? <Span display="inline-flex" color="success.solid"><Check size={14} /></Span>
          : <Copy size={14} />}
        {copied ? 'Copied' : words.text ?? 'Copy'}
      </Button>
      <Span srOnly role="status" aria-live="polite">{announce}</Span>
    </>
  )
  // Persists until the row unmounts: someone copying by hand may need the time.
  const fallback = failed && (
    <Box w="100%" mt="8px">
      <Input size="sm" readOnly value={value} aria-label={words.field} autoFocus onFocus={e => e.currentTarget.select()} />
      <Text textStyle="caption" color="fg.muted" mt="4px">{words.manual ?? 'Copy this manually (⌘C / Ctrl+C).'}</Text>
    </Box>
  )
  return <>{children(button, fallback)}</>
}

export function CopyValue({ value, words, children }: { value: string; words: CopyWords; children?: Place }) {
  const [copied, setCopied] = useState(false)
  const [failed, setFailed] = useState(false)
  const [announce, setAnnounce] = useState('')
  const timer = useRef<ReturnType<typeof setTimeout>>()
  useEffect(() => () => clearTimeout(timer.current), [])

  const onCopy = () => {
    void copyText(value, navigator.clipboard).then(ok => {
      clearTimeout(timer.current)
      setCopied(ok)
      if (!ok) setFailed(true)
      setAnnounce(ok ? words.copied : words.failed ?? 'Couldn’t copy — it’s shown in a text field.')
      timer.current = setTimeout(() => { setCopied(false); setAnnounce('') }, ANNOUNCE_MS)
    })
  }

  return <CopyValueView value={value} words={words} copied={copied} failed={failed} announce={announce} onCopy={onCopy}>{children}</CopyValueView>
}
