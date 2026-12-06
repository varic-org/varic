import React from 'react'
import { Box, Flex, Text } from '@varic/ui'
import { CircleAlert } from '@varic/ui/icons'
import { shapeMissText } from './shapeMiss'
import { modelIdLabel } from '../../../components/ModelPicker/gateway'
import type { ShapeMiss } from './shapeMiss'

// The row a Plan/Review turn renders WHERE ITS CARD WOULD HAVE BEEN when the reply
// carried no parsable fence.
//
// Deliberately the trace's CapNoticeRow in every dimension that carries meaning — the
// 12px glyph, the 7px gap, codeSmall on fg.muted — because it is the same kind of thing:
// a structured aside about how the turn went, not a result and not a failure. Two
// differences, both on purpose:
//
//   The GLYPH IS MUTED, not warning-toned. Nothing went wrong: the answer is above and is
//   complete. A warning triangle here would tell the user to distrust an answer that is
//   fine, which is the same misread (the model is worse) this notice exists to prevent.
//
//   It sits in PlanCard's slot (`mb="24px"`, the turn column) rather than inside the
//   trace, because it answers "where is my card?" — a question about the answer, not
//   about a step.
//
// The server's own `reason` rides as the title: carried, never shouted. It is a
// machine-ish token ('no_fence'), so it belongs where a curious reader can find it and
// nowhere a first-time reader has to parse it.
interface ShapeMissNoticeProps {
  miss: ShapeMiss
}

export const ShapeMissNotice = React.memo(function ShapeMissNotice({ miss }: ShapeMissNoticeProps) {
  return (
    <Flex justify="flex-start" mb="24px">
      <Flex align="center" gap="7px" minW={0} title={miss.reason || undefined}>
        <Box as="span" display="inline-flex" color="fg.muted" flexShrink={0} aria-hidden="true">
          <CircleAlert size={12} />
        </Box>
        <Text textStyle="codeSmall" color="fg.muted" minW={0}>{shapeMissText({ ...miss, model: modelIdLabel(miss.model) })}</Text>
      </Flex>
    </Flex>
  )
})
