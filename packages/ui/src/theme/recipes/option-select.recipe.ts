import { defineSlotRecipe } from '@chakra-ui/react'

// Layered onto Chakra's COMPOSITE Select (registered as `uiOptionSelect` — the
// `select` key belongs to the native <select> recipe already in this theme, and
// merging the two would style two unrelated controls at once).
//
// Why a second select exists at all: `Select` here is a native <select>, and a
// browser renders <option> as plain OS text — markup inside it is impossible, so
// a two-line option (label + subtext) cannot be built on it. This one is the
// listbox pattern, which is also why it must carry its own focus and highlight
// styling: none of it comes free from the platform.
export const optionSelectSlotRecipe = defineSlotRecipe({
  className: 'ui-option-select',
  slots: [
    'trigger', 'valueText', 'triggerSubtext', 'indicator',
    'content', 'item', 'itemBody', 'itemLabel', 'itemSubtext',
    'itemReason', 'itemEnd', 'group',
  ],
  base: {
    trigger: {
      display: 'flex',
      alignItems: 'flex-start',
      justifyContent: 'space-between',
      gap: '10px',
      w: '100%',
      textAlign: 'start',
      bg: 'bg.surface',
      color: 'fg.default',
      border: '1px solid',
      borderColor: 'border.default',
      borderRadius: 'md',
      px: '12px',
      py: '9px',
      cursor: 'pointer',
      transition: 'border-color 0.12s',
      _hover: { borderColor: 'border.subtle' },
      // Keyboard focus must be visible: this control gets none of the platform's
      // native select affordances.
      _focusVisible: {
        borderColor: 'border.emphasis',
        outline: '2px solid',
        outlineColor: 'accent.solid',
        outlineOffset: '2px',
      },
      _open: { borderColor: 'border.emphasis' },
      _invalid: { borderColor: 'danger.solid' },
      _disabled: { opacity: '0.55', cursor: 'not-allowed' },
    },
    valueText: {
      fontSize: '14px',
      fontWeight: '600',
      display: 'flex',
      alignItems: 'center',
      gap: '7px',
      minW: '0',
    },
    // The trigger's second line TRUNCATES rather than wraps: a model id is long,
    // and a trigger that changes height between choices makes the form jump.
    triggerSubtext: {
      fontSize: '11.5px',
      color: 'fg.muted',
      mt: '2px',
      whiteSpace: 'nowrap',
      overflow: 'hidden',
      textOverflow: 'ellipsis',
      maxW: '100%',
    },
    indicator: { color: 'fg.subtle', fontSize: '11px', mt: '4px', flex: 'none' },
    content: {
      bg: 'bg.surface',
      border: '1px solid',
      borderColor: 'border.default',
      borderRadius: 'lg',
      boxShadow: 'md',
      p: '4px',
      zIndex: 'dropdown',
      outline: 'none',
      maxH: '320px',
      overflowY: 'auto',
    },
    item: {
      display: 'grid',
      gridTemplateColumns: '1fr auto',
      gap: '10px',
      alignItems: 'start',
      borderRadius: '6px',
      px: '10px',
      py: '8px',
      cursor: 'pointer',
      userSelect: 'none',
      _highlighted: { bg: 'bg.hover' },
      _selected: { bg: 'accent.subtle' },
      _disabled: { opacity: '0.6', cursor: 'not-allowed' },
    },
    itemBody: { minW: '0' },
    itemLabel: {
      fontSize: '14px',
      fontWeight: '600',
      color: 'fg.default',
      display: 'flex',
      alignItems: 'center',
      gap: '7px',
    },
    // In the open list there IS room, so the subtext may wrap — the constraint
    // that matters is only on the trigger.
    itemSubtext: { fontSize: '11.5px', color: 'fg.muted', mt: '2px' },
    // A disabled option must say WHY. Styled as a warning, not as muted text,
    // because it is the only route out of a dead end.
    itemReason: { gridColumn: '1 / -1', fontSize: '11.5px', color: 'warning.solid', mt: '3px' },
    itemEnd: { flex: 'none' },
    group: {
      px: '10px',
      py: '6px',
      fontSize: '10.5px',
      fontWeight: '600',
      letterSpacing: '0.09em',
      textTransform: 'uppercase',
      color: 'fg.subtle',
    },
  },
  variants: {
    size: {
      sm: {
        trigger: { px: '10px', py: '7px' },
        valueText: { fontSize: '13px' },
        itemLabel: { fontSize: '13px' },
      },
      md: {},
    },
  },
  defaultVariants: { size: 'md' },
})
