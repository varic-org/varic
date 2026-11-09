import { defineSlotRecipe } from '@chakra-ui/react'

// Layered onto Chakra's COMBOBOX (registered as `uiSearchSelect` — `combobox` is
// Chakra's own key and merging into it would restyle any future direct use).
//
// Why a THIRD select exists. The family divides by what the control has to do:
//   * `Select`       — native <select>. Smallest, free platform keyboard behaviour.
//                      Correct for a short closed enum (2–5 values you can read at once).
//   * `OptionSelect` — composite listbox. Correct when an option must EXPLAIN itself
//                      (label + subtext), which a native <option> cannot render.
//   * `SearchSelect` — this one. Correct when the list is long enough that FINDING the
//                      value is the hard part: branches, models, projects, repos. It is
//                      the only one of the three with a text input, so it is the only one
//                      where typing narrows the list.
// Picking by list length, not by taste: a filter box over three options is furniture.
//
// The control is styled to read as ONE input, not as an input plus a button. The leading
// icon lives inside that box and is decorative — it names the KIND of value (a branch, a
// model), never the state, so it is never the only thing carrying meaning.
export const searchSelectSlotRecipe = defineSlotRecipe({
  className: 'ui-search-select',
  slots: [
    'control', 'icon', 'input', 'trigger', 'clear',
    'content', 'item', 'itemBody', 'itemLabel', 'itemSubtext', 'itemEnd', 'group', 'empty',
  ],
  base: {
    control: {
      display: 'flex',
      alignItems: 'center',
      gap: '7px',
      w: '100%',
      bg: 'bg.surface',
      border: '1px solid',
      borderColor: 'border.default',
      borderRadius: 'md',
      px: '10px',
      transition: 'border-color 0.12s',
      _hover: { borderColor: 'border.subtle' },
      // The focus ring belongs on the CONTROL, not the inner input: the input has no
      // border of its own, so a ring on it would sit inside a box that looked unfocused.
      _focusWithin: {
        borderColor: 'border.emphasis',
        outline: '2px solid',
        outlineColor: 'accent.solid',
        outlineOffset: '2px',
      },
      _invalid: { borderColor: 'danger.solid' },
      _disabled: { opacity: '0.55', cursor: 'not-allowed' },
    },
    icon: {
      flex: 'none',
      display: 'inline-flex',
      alignItems: 'center',
      color: 'fg.subtle',
      // Decorative: the icon names the kind of value, and every row still reads on its own.
      pointerEvents: 'none',
    },
    // The input is deliberately box-less: no border, no radius, no inline padding, no ring of
    // its own. The CONTROL is the box, and the focus ring lives there (_focusWithin). Chakra's
    // own combobox recipe styles this slot as a self-contained outline input — which is why
    // `unstyled` is set on the Root in SearchSelect.tsx rather than overridden property by
    // property: two boxes and two rings is what that produced.
    input: {
      flex: '1',
      minW: '0',
      bg: 'transparent',
      borderWidth: '0',
      borderRadius: '0',
      outline: 'none',
      color: 'fg.default',
      fontFamily: 'body',
      px: '0',
      py: '9px',
      minH: 'auto',
      _placeholder: { color: 'fg.subtle' },
      _disabled: { cursor: 'not-allowed' },
    },
    trigger: {
      flex: 'none',
      display: 'inline-flex',
      alignItems: 'center',
      color: 'fg.subtle',
      cursor: 'pointer',
      borderRadius: '4px',
      _hover: { color: 'fg.default' },
      _focusVisible: { outline: '2px solid', outlineColor: 'accent.solid', outlineOffset: '1px' },
    },
    clear: {
      flex: 'none',
      display: 'inline-flex',
      alignItems: 'center',
      color: 'fg.subtle',
      cursor: 'pointer',
      borderRadius: '4px',
      _hover: { color: 'fg.default' },
      _focusVisible: { outline: '2px solid', outlineColor: 'accent.solid', outlineOffset: '1px' },
    },
    content: {
      display: 'flex',
      flexDirection: 'column',
      bg: 'bg.surface',
      border: '1px solid',
      borderColor: 'border.default',
      borderRadius: 'lg',
      boxShadow: 'md',
      p: '4px',
      zIndex: 'dropdown',
      outline: 'none',
      maxH: '300px',
      overflowY: 'auto',
      // Match the control rather than the longest row: a popover that grows past its own field
      // reads as detached from it, and a ref list makes that happen constantly.
      w: 'var(--reference-width)',
      // Ported from Chakra's default recipe, which `unstyled` drops. Motion here orients the
      // user (the list belongs to the field below/above it); it is not decoration.
      _open: { animationStyle: 'slide-fade-in', animationDuration: 'fast' },
      _closed: { animationStyle: 'slide-fade-out', animationDuration: '0s' },
    },
    item: {
      display: 'grid',
      gridTemplateColumns: '1fr auto',
      gap: '10px',
      alignItems: 'center',
      borderRadius: '6px',
      px: '10px',
      py: '7px',
      cursor: 'pointer',
      userSelect: 'none',
      _highlighted: { bg: 'bg.hover' },
      _selected: { bg: 'accent.subtle' },
      _disabled: { opacity: '0.6', cursor: 'not-allowed' },
    },
    itemBody: { minW: '0' },
    itemLabel: {
      fontSize: '13.5px',
      color: 'fg.default',
      display: 'flex',
      alignItems: 'center',
      gap: '7px',
      minW: '0',
      // A ref name is long and its TAIL is the distinguishing part, so it truncates
      // rather than wraps and the row height stays constant while filtering.
      whiteSpace: 'nowrap',
      overflow: 'hidden',
      textOverflow: 'ellipsis',
    },
    itemSubtext: { fontSize: '11.5px', color: 'fg.muted', mt: '1px' },
    itemEnd: { flex: 'none', fontSize: '11px', color: 'fg.subtle' },
    group: {
      px: '10px',
      py: '6px',
      fontSize: '10.5px',
      fontWeight: '600',
      letterSpacing: '0.09em',
      textTransform: 'uppercase',
      color: 'fg.subtle',
    },
    // A filter that matches nothing must SAY so. Falling back to an empty popover reads
    // as a broken control, and this one can be empty on every keystroke.
    empty: { px: '10px', py: '12px', fontSize: '12.5px', color: 'fg.muted', textAlign: 'center' },
  },
  variants: {
    size: {
      sm: {
        control: { px: '9px' },
        input: { fontSize: '12.5px', py: '6px' },
        item: { py: '6px' },
        itemLabel: { fontSize: '12.5px' },
      },
      md: {
        input: { fontSize: '13px' },
      },
    },
    /** Ref names, ids and paths read as data — set `mono` and the input plus every row
     *  switch to the mono face, so a branch reads the same in the field as in the list. */
    face: {
      body: {},
      mono: {
        input: { fontFamily: 'mono' },
        itemLabel: { fontFamily: 'mono' },
      },
    },
    /** How much of the list is open at once. `tall` is for a list the user SCANS as well as
     *  searches — repositories, where the name wanted is often only recognised on sight —
     *  so about twelve rows show before it scrolls instead of eight. */
    list: {
      regular: {},
      tall: {
        content: { maxH: '440px' },
      },
    },
  },
  defaultVariants: {
    size: 'md',
    face: 'body',
    list: 'regular',
  },
})
