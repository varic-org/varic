// SHIM — control-panel design-system surface now re-exports @varic/ui.
// Same load-bearing trick as frontend: migrate the engine without touching pages.

export { system } from '@varic/ui/theme'

// colors stays raw `var(--color-*)` strings; @varic/ui's globalCss defines those vars
// from semantic tokens. control-panel's warn/warnLight map to --color-warn/-light.
export { colors } from './colors'

// Logo now lives in @varic/ui. This console boots dark, so its call sites pass
// fallbackMode="dark" — see the component's comment.
export { Logo } from '@varic/ui'

// `RawText as Text`: @varic/ui's own <Text> pins textStyle + color; these pages expect
// Chakra's unstyled one.
export { Box, Flex, Grid, Span, RawText as Text } from '@varic/ui'
