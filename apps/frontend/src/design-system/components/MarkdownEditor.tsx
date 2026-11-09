import type { ComponentProps } from 'react'
import MDEditor, { commands } from '@uiw/react-md-editor'
import { useColorMode } from '@varic/ui'

// Toolbar for surfaces whose text must survive as ONE LINE — currently the Knowledge tab,
// where every entry is injected into a prompt as `- <text>`. Only inline constructs are
// offered: a heading or list button there would produce markdown that is inert at best
// (literal text after the bullet) and at worst FABRICATES a second entry. Offering a button
// whose output the surface then strips is the kind of lie a toolbar should never tell.
export const inlineMarkdownCommands = [
  commands.bold,
  commands.italic,
  commands.strikethrough,
  commands.divider,
  commands.code,
  commands.link,
]

// Theme-aware wrapper around @uiw/react-md-editor. The library ships its own light/dark
// CSS keyed off a `data-color-mode` ancestor attribute — left to a call site it gets
// hardcoded (every usage was pinned to "light", so the editor stayed white in dark mode).
// This wrapper drives `data-color-mode` from the app's color mode so the editor (and its
// preview pane) always tracks the theme. Import THIS, never `@uiw/react-md-editor` directly
// (ESLint-banned) — see CODEBASE_RULEBOOK.md "Color mode".
export default function MarkdownEditor(props: ComponentProps<typeof MDEditor>) {
  const { colorMode } = useColorMode()
  return (
    <div data-color-mode={colorMode ?? 'light'}>
      <MDEditor {...props} />
    </div>
  )
}
