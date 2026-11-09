import { Box, Flex, Text, Button, Image } from '@varic/ui'
import { FileText, X } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import type { AttachStripArgs } from './composerArgs'

// ─── The attachment strip ─────────────────────────────────────────────────────
// The pending-attachment chips and the inline cap/error line (F12). A plain render
// FUNCTION for the same reason as the control row: no new component boundary.
//
// It returns the ORIGINAL conditional expression. The only two bytes that changed are
// the JSX braces that made it a child of the composer, which became a `return`.

function renderAttachStrip({
  showAttach,
  attachPolicy,
  attachments,
  onRemoveAttachment,
  attachError,
  setAttachError,
}: AttachStripArgs) {
  return (
      /* Attachment chips + inline cap/error feedback (F12) + the capability note */
      showAttach && (attachments.length > 0 || attachError || attachPolicy.note) && (
        <Box mb="8px">
          {attachments.length > 0 && (
            <Flex gap="8px" wrap="wrap" mb={attachError || attachPolicy.note ? '6px' : '0'}>
              {attachments.map(a => (
                <Flex
                  key={a.id}
                  align="center"
                  gap="6px"
                  bg={colors.sectionBg}
                  border={`1px solid ${colors.border}`}
                  borderRadius="8px"
                  px="6px"
                  py="4px"
                  maxW="200px"
                >
                  {a.kind === 'image' && a.objectUrl ? (
                    <Image
                      src={a.objectUrl}
                      alt={a.name}
                      w="32px"
                      h="32px"
                      borderRadius="5px"
                      objectFit="cover"
                      flexShrink={0}
                      display="block"
                    />
                  ) : (
                    <Flex
                      w="32px"
                      h="32px"
                      borderRadius="5px"
                      bg={colors.cardBg}
                      align="center"
                      justify="center"
                      flexShrink={0}
                    >
                      <FileText size={15} color={colors.muted} />
                    </Flex>
                  )}
                  <Text
                    fontFamily="body"
                    fontSize="11px"
                    color={colors.text}
                    whiteSpace="nowrap"
                    overflow="hidden"
                    textOverflow="ellipsis"
                  >
                    {a.name}
                  </Text>
                  <Button
                    variant="plain"
                    onClick={() => onRemoveAttachment(a.id)}
                    aria-label={`Remove ${a.name}`}
                    w="16px"
                    h="16px"
                    minW="16px"
                    p={0}
                    borderRadius="4px"
                    color={colors.muted}
                    cursor="pointer"
                    display="flex"
                    alignItems="center"
                    justifyContent="center"
                    flexShrink={0}
                    _hover={{ color: colors.riskOff, bg: colors.rowHover }}
                  >
                    <X size={12} />
                  </Button>
                </Flex>
              ))}
            </Flex>
          )}
          {/* WHY THE PAPERCLIP OFFERS LESS THAN IT USED TO. The control is not disabled
              and not hidden — this model reads text files perfectly well, and both
              non-Claude runners fold them straight into the prompt. It is the IMAGE half
              that the catalog says this row cannot take, so the fact is stated once, in
              the picker's voice, next to the control it explains. A note, not an error:
              nothing has gone wrong until someone tries. */}
          {attachPolicy.note && !attachError && (
            <Text fontFamily="body" fontSize="12px" color={colors.muted} lineHeight="1.4">
              {attachPolicy.note}
            </Text>
          )}
          {attachError && (
            <Flex align="center" gap="6px">
              <Text fontFamily="body" fontSize="12px" color={colors.riskOff} lineHeight="1.4">
                {attachError}
              </Text>
              <Button
                variant="plain"
                onClick={() => setAttachError(null)}
                color={colors.muted}
                cursor="pointer"
                fontSize="12px"
                px="2px"
                flexShrink={0}
                aria-label="Dismiss attachment error"
              >
                <X size={12} />
              </Button>
            </Flex>
          )}
        </Box>
      )
  )
}

export { renderAttachStrip }
