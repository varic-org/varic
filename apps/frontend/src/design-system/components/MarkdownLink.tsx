import type { ReactNode } from 'react'
import { Link } from '@varic/ui'
import { leavesApp } from '../../utils/externalLink'

/** The `a` of a react-markdown map. The text it draws is model output (and repository and
 *  ticket text behind that), so a link out of the app must not take the app's own window with
 *  it: it opens outside — the user's browser from the desktop app, a new tab on the web. A
 *  link inside the app stays a plain one. Drawn as KnowledgeTab/InlineMarkdown.tsx draws its
 *  links. */
export function MarkdownLink({ href, children }: { href?: string; children?: ReactNode }) {
  const out = leavesApp(href, window.location.origin) ? { target: '_blank', rel: 'noopener noreferrer' } : {}
  return <Link href={href} {...out} color="accent.solid" textDecoration="underline">{children}</Link>
}
