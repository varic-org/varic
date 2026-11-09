// Layout primitives re-exported verbatim from Chakra — app code imports these, never @chakra-ui/react.
export {
  Box,
  Flex,
  Grid,
  GridItem,
  Stack,
  HStack,
  VStack,
  Container,
  Span,
  Spacer,
  Separator,
  Wrap,
  WrapItem,
  Image,
} from '@chakra-ui/react'
export type { BoxProps, FlexProps, GridProps, StackProps, ImageProps } from '@chakra-ui/react'

// Escape hatches for the two app design-system shims — NOT for new screens.
// `RawText` is Chakra's unopinionated <p>; the exported <Text> in components/ pins
// textStyle + color, so swapping it under the ~20 legacy pages that import a bare
// <Text> from the shim would restyle all of them. Named apart so both can coexist
// on the barrel.
export { Text as RawText } from '@chakra-ui/react'
export type { TextProps as RawTextProps } from '@chakra-ui/react'

// Tooltip parts + Portal, unwrapped. <Tooltip> in components/ is the styled one and
// what new code should use; these are here for the handful of call sites that build
// a custom tooltip body (PlanPane, composerCard, ConversationSidebar).
export { Portal } from '@chakra-ui/react'
export {
  TooltipRoot,
  TooltipTrigger,
  TooltipContent,
  TooltipPositioner,
  TooltipArrow,
  TooltipArrowTip,
} from '@chakra-ui/react'
