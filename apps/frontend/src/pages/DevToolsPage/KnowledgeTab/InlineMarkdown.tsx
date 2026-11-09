import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Box, Code, Link } from '@varic/ui'

/**
 * The Knowledge tab's markdown renderer — INLINE ONLY, by contract.
 *
 * `render_knowledge` writes `'- ' + text`, so an entry is one line inside a bullet.
 * `**bold**`, `*em*`, `` `code` ``, `[text](url)` and `~~strike~~` are valid mid-line
 * constructs and survive intact; block markdown cannot, and is therefore not rendered as
 * block markdown here either — showing a heading in the preview that reaches the model as
 * literal text is worse than showing the text, because the author believes it worked.
 *
 * `unwrapDisallowed` is what makes this safe BY CONSTRUCTION: anything block-shaped degrades
 * to its own text instead of vanishing, and an image drops to its alt text.
 *
 * Do NOT add `rehype-raw` and do NOT override `urlTransform` — react-markdown v9's default
 * already neutralises `javascript:` URIs, and that default is the sanitiser here.
 *
 * Page-local rather than `packages/ui`: it depends on `react-markdown`, which the design
 * system does not carry, and the allow-list is a Knowledge-tab contract, not a system one.
 */
const ALLOWED = ['p', 'strong', 'em', 'code', 'a', 'del']

// Box, not Text, for the inline wrappers: `Text` defaults textStyle to `body` (14px), so a
// bolded word inside the 13px `bodySmall` row would render a pixel larger than the sentence
// around it. Box forces no typography, so every span inherits the container's — which is the
// whole point of an INLINE renderer.
const inlineComponents = {
  // After normalisation there is exactly one paragraph, and it must not open a block box.
  p: ({ children }: { children?: React.ReactNode }) => <Box as="span">{children}</Box>,
  strong: ({ children }: { children?: React.ReactNode }) => (
    <Box as="strong" fontWeight={700} color="fg.default">{children}</Box>
  ),
  // Departs from RulebookTab, which mutes `em` to fg.muted: in a 300-char entry, muting the
  // emphasised words is backwards. Inherit the colour.
  em: ({ children }: { children?: React.ReactNode }) => (
    <Box as="em" fontStyle="italic">{children}</Box>
  ),
  // 12px against 13px body reads right here; RulebookTab's 13px/3px is tuned for body prose.
  code: ({ children }: { children?: React.ReactNode }) => (
    <Code
      textStyle="codeSmall" bg="bg.subtle" border="1px solid" borderColor="border.default"
      borderRadius="sm" px="4px" py="1px" color="fg.default"
    >
      {children}
    </Code>
  ),
  a: ({ href, children }: { href?: string; children?: React.ReactNode }) => (
    <Link href={href} target="_blank" rel="noopener noreferrer" color="accent.solid" textDecoration="underline">
      {children}
    </Link>
  ),
  del: ({ children }: { children?: React.ReactNode }) => (
    <Box as="s" color="fg.muted">{children}</Box>
  ),
}

export function InlineMarkdown({ children }: { children: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      allowedElements={ALLOWED}
      unwrapDisallowed
      components={inlineComponents}
    >
      {children}
    </ReactMarkdown>
  )
}
