// "Where do I find this?" — the disclosure under one credential field.
//
// CLOSED BY DEFAULT, ALWAYS. A form that arrives with four open explanations is a form nobody
// reads, and the user who already has their token in the clipboard is the common case. It is
// one line of muted type until somebody asks.
//
// RENDERED ONLY WHERE THERE IS A GUIDE. A field with no `help` draws nothing at all — not a
// disabled link, not an empty expander. Its ABSENCE reads as "nothing to say here"; a control
// that opens onto nothing reads as a gap somebody forgot to fill.
import { useId, useState } from 'react'
import { Box, Button, Flex, Link, Text } from '@varic/ui'
import { ChevronDown, ChevronRight, ExternalLink } from '@varic/ui/icons'
import type { FieldHelp as FieldHelpDef } from './catalog'

export interface FieldHelpProps {
  help: FieldHelpDef
  /** The field this explains, for the button's accessible name — a screen reader hearing
   *  "Where do I find this?" four times on one form learns nothing about which is which. */
  label: string
}

export function FieldHelp({ help, label }: FieldHelpProps) {
  const [open, setOpen] = useState(false)
  const panelId = useId()

  return (
    <Box mt="6px">
      <Button
        variant="plain"
        onClick={() => setOpen(o => !o)}
        aria-expanded={open}
        // ONLY WHEN THE PANEL EXISTS. `aria-controls` naming an id that is not in the document
        // is worse than omitting it: a screen reader that follows the reference lands nowhere,
        // and `aria-expanded` already carries the state on its own.
        aria-controls={open ? panelId : undefined}
        aria-label={`Where do I find the ${label}?`}
        display="inline-flex"
        alignItems="center"
        gap="4px"
        textStyle="caption"
        color="fg.muted"
        px="0"
        _hover={{ color: 'fg.default' }}
      >
        <Box lineHeight="0" aria-hidden="true">
          {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        </Box>
        Where do I find this?
      </Button>
      {open && (
        <Box id={panelId} mt="6px" pl="17px">
          <Flex direction="column" gap="5px">
            {/* Keyed by index deliberately: the list is static, never reordered and never
                filtered, and keying on the TEXT collides the day two steps start the same. */}
            {help.steps.map((step, i) => (
              <Flex key={i} gap="7px" align="baseline">
                <Text textStyle="caption" color="fg.muted" flexShrink="0" minW="12px">
                  {i + 1}.
                </Text>
                <Text textStyle="caption" color="fg.muted" lineHeight="1.55">{step}</Text>
              </Flex>
            ))}
          </Flex>
          {/* The VENDOR's own page, never one of ours: a doc we host is a doc that goes stale
              on a schedule nobody owns. `<Link>` from the design system and not a raw `<a>` —
              ESLint forbids the element, and the wrapper is what carries the focus ring the
              palette gate checks. `rel="noreferrer noopener"` because this leaves the app. */}
          <Link
            href={help.docsUrl}
            target="_blank"
            rel="noreferrer noopener"
            display="inline-flex"
            alignItems="center"
            gap="5px"
            mt="8px"
            textStyle="caption"
            color="accent.solid"
          >
            {help.docsLabel}
            <Box lineHeight="0" aria-hidden="true"><ExternalLink size={12} /></Box>
          </Link>
        </Box>
      )}
    </Box>
  )
}
