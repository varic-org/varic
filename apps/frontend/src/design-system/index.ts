// SHIM — the old design-system surface now re-exports @varic/ui.
// Existing relative imports across ~20 pages keep working unchanged. Deleted in the final
// converge phase once every page imports from @varic/ui directly.

// system: provider engine (only main.tsx imports it; kept for compat).
export { system } from '@varic/ui/theme'

// colors: still raw `var(--color-*)` strings. @varic/ui's globalCss now defines those
// vars from semantic tokens (which carry _light/_dark), so pages concatenating them in CSS
// keep rendering identically while color-mode flips via next-themes.
export { colors } from './colors'

// Primitives, all from @varic/ui — zero @chakra-ui/react imports left in apps/.
// `RawText as Text` is deliberate: @varic/ui's own <Text> pins textStyle + color, and the
// legacy pages here import a bare <Text> expecting Chakra's unstyled one. They adopt the
// opinionated <Text> during P4.
export { Box, Flex, Grid, Span, RawText as Text } from '@varic/ui'
export {
  TooltipRoot, TooltipTrigger, TooltipContent,
  TooltipPositioner, TooltipArrow, TooltipArrowTip,
  Portal,
} from '@varic/ui'

// Local design-system components (not yet migrated to @varic/ui).
export { Nav, PageShellSimple, MarkdownEditor, inlineMarkdownCommands, ExecutionModeBadge } from './components'

import { colors } from './colors'
export const regimeColor = (label: string | undefined): string =>
  (colors.regime as Record<string, string>)[label ?? 'NEUTRAL'] ?? colors.regime.NEUTRAL
