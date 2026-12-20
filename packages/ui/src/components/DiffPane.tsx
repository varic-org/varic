import { useMemo } from 'react'
import { Box } from '@chakra-ui/react'
import type { BoxProps } from '@chakra-ui/react'
import { Decoration, Diff, Hunk, markEdits, parseDiff, tokenize } from 'react-diff-view'
import { withFileHeader } from './filePatch'
import { Text } from './Text'

/*
 * The library's ONLY styling. Every rule in it is written as
 *   background-color: #eaffee; background-color: var(--diff-code-insert-background-color);
 * — a light-mode literal followed by a custom property — which is precisely why
 * redeclaring the 22 properties on our wrapper below wins with no specificity fight
 * and no media queries.
 *
 * DO NOT DELETE THIS AS AN "UNUSED IMPORT". It is a side-effect import; without it the
 * diff renders as an unstyled table. `packages/ui/package.json` names this exact file in
 * its `sideEffects` array for the same reason — the package is otherwise declared
 * side-effect-free, which lets a bundler drop a bare CSS import from a module whose
 * exports it has already decided are pure.
 */
import 'react-diff-view/style/index.css'

/** Mirrors the library's file kinds so app code never names a `gitdiff-parser` type. */
export type DiffFileType = 'add' | 'delete' | 'modify' | 'rename' | 'copy'

export interface DiffPaneProps extends Omit<BoxProps, 'children'> {
  /** A unified diff for ONE file (`git diff` output, or a GitHub PR file `patch`). */
  patch: string
  /** Side-by-side by default; `unified` stacks the two sides into one column. */
  viewType?: 'split' | 'unified'
  /** Off by default: long lines scroll horizontally instead of wrapping (GitHub-style). */
  wrapLines?: boolean
  showLineNumbers?: boolean
  /** Word-level highlight of what changed inside a paired line. */
  markWordEdits?: boolean
}

// The 22 custom properties the stylesheet declares on :root, restated as token
// references. Nothing here is a hex: light/dark × classic/iris all fall out of the
// semantic token layer, so the diff repaints with the rest of the app for free.
const diffVars = {
  // The table inherits whatever the wrapper paints, so a caller's `bg` override can
  // never be contradicted by a background baked into the table.
  '--diff-background-color': 'inherit',
  '--diff-text-color': '{colors.fg.default}',
  '--diff-font-family': '{fonts.mono}',
  '--diff-selection-background-color': '{colors.accent.subtle}',
  '--diff-selection-text-color': '{colors.fg.default}',

  '--diff-gutter-insert-background-color': '{colors.success.subtle}',
  '--diff-gutter-insert-text-color': '{colors.fg.muted}',
  '--diff-gutter-delete-background-color': '{colors.danger.subtle}',
  '--diff-gutter-delete-text-color': '{colors.fg.muted}',
  '--diff-gutter-selected-background-color': '{colors.warning.subtle}',
  '--diff-gutter-selected-text-color': '{colors.fg.default}',

  '--diff-code-insert-background-color': '{colors.success.subtle}',
  '--diff-code-insert-text-color': '{colors.fg.default}',
  '--diff-code-delete-background-color': '{colors.danger.subtle}',
  '--diff-code-delete-text-color': '{colors.fg.default}',

  // Word-level edits: the row's own hue mixed toward its solid, rather than four more
  // hand-picked colours that would then need a value per palette × mode.
  '--diff-code-insert-edit-background-color':
    'color-mix(in srgb, {colors.success.solid} 30%, transparent)',
  '--diff-code-insert-edit-text-color': '{colors.fg.default}',
  '--diff-code-delete-edit-background-color':
    'color-mix(in srgb, {colors.danger.solid} 30%, transparent)',
  '--diff-code-delete-edit-text-color': '{colors.fg.default}',

  '--diff-code-selected-background-color': '{colors.warning.subtle}',
  '--diff-code-selected-text-color': '{colors.fg.default}',
  '--diff-omit-gutter-line-color': '{colors.border.subtle}',
}

const structureCss = {
  '& .diff': { fontSize: '12.5px' },
  // The gutter is decorative here — no change-selection handlers are wired, so the
  // library's `cursor: pointer` would promise a click that does nothing.
  '& .diff-gutter': { cursor: 'default', width: '1%' },
  '& .diff-gutter-col': { width: '5ch' },
  '& .diff-code': { paddingLeft: '1ch', paddingRight: '1ch' },
  // In split view the second gutter is the seam between the two sides.
  '& .diff-code + .diff-gutter': { borderLeft: '1px solid', borderColor: 'border.subtle' },
  '& .diff-decoration-content': {
    paddingLeft: '1ch',
    paddingTop: '2px',
    paddingBottom: '2px',
    color: 'fg.muted',
    bg: 'bg.subtle',
    fontSize: '11px',
    borderTop: '1px solid',
    borderBottom: '1px solid',
    borderColor: 'border.subtle',
  },
}

// `.diff-code` ships `white-space: pre-wrap; word-break: break-all`. Turning that off is
// only half the job: `.diff` is `table-layout: fixed; width: 100%`, so unwrapped lines
// would overflow their cells instead of widening the table. Sizing the table to its
// content is what turns the wrapper's `overflow-x` into a real horizontal scroll.
const noWrapCss = {
  '& .diff-code': { whiteSpace: 'pre', wordBreak: 'normal', wordWrap: 'normal' },
  '& .diff': { tableLayout: 'auto', width: 'max-content', minWidth: '100%' },
}

// Wrapped, a line breaks BETWEEN words where it can. The library's `break-all` cuts at the
// pane's edge wherever that falls ("nu|mber"); a token longer than the line still breaks.
// (`td.diff-code`, not `.diff-code`: spread beside structureCss, the same key would replace it.)
const wrapCss = {
  '& td.diff-code': { wordBreak: 'normal', overflowWrap: 'anywhere' },
}

export function DiffPane({
  patch,
  viewType = 'split',
  wrapLines = false,
  showLineNumbers = true,
  markWordEdits = true,
  ...rest
}: DiffPaneProps) {
  // parseDiff/tokenize run on text that arrived over the network; malformed input
  // throws rather than returning empty, and a thrown render takes the page with it.
  const file = useMemo(() => {
    try {
      return parseDiff(withFileHeader(patch))[0]
    } catch {
      return undefined
    }
  }, [patch])

  const tokens = useMemo(() => {
    if (!file || !markWordEdits) return undefined
    try {
      return tokenize(file.hunks, { enhancers: [markEdits(file.hunks, { type: 'block' })] })
    } catch {
      return undefined
    }
  }, [file, markWordEdits])

  if (!file || file.hunks.length === 0) {
    return (
      <Box bg="bg.surface" {...rest}>
        <Text textStyle="bodySmall" color="fg.muted">
          No line changes to show.
        </Text>
      </Box>
    )
  }

  return (
    <Box
      bg="bg.surface"
      overflowX="auto"
      css={{ ...diffVars, ...structureCss, ...(wrapLines ? wrapCss : noWrapCss) }}
      {...rest}
    >
      <Diff
        diffType={file.type}
        hunks={file.hunks}
        viewType={viewType}
        gutterType={showLineNumbers ? 'default' : 'none'}
        tokens={tokens}
      >
        {hunks =>
          hunks.flatMap(hunk => [
            // Without this, non-adjacent hunks butt together and read as contiguous code.
            <Decoration key={`decoration-${hunk.content}`}>{hunk.content}</Decoration>,
            <Hunk key={hunk.content} hunk={hunk} />,
          ])
        }
      </Diff>
    </Box>
  )
}
