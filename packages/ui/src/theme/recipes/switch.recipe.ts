import { defineSlotRecipe } from '@chakra-ui/react'

// Registered as `uiSwitch` — the bare `switch` key would merge with Chakra's own
// switch recipe. Applied via css= like uiPopover/uiMenu. Hollow = off, filled = on,
// the same vocabulary as the ReasoningDial notches it sits under.
export const switchSlotRecipe = defineSlotRecipe({
  className: 'ui-switch',
  slots: ['root', 'input', 'label', 'control', 'thumb'],
  base: {
    root: {
      position: 'relative',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'space-between',
      gap: '12px',
      width: '100%',
      minHeight: '24px',
      cursor: 'pointer',
      _disabled: { opacity: '0.5', cursor: 'not-allowed' },
    },
    // The real control, kept FOCUSABLE (never display:none / visibility:hidden) and
    // out of flow so it costs the row no space. It is laid invisibly over the whole row
    // and above the track, so a pointer lands on the input itself: a 1px input under
    // the thumb could only be reached through the label, and the thumb intercepted a
    // direct click. `.peer` is the hook the control's _peerFocusVisible reads — the
    // ring must land on the track, not on an invisible box.
    input: {
      position: 'absolute',
      inset: '0',
      width: '100%',
      height: '100%',
      margin: '0',
      opacity: '0',
      zIndex: '1',
      cursor: 'inherit',
    },
    label: {
      flex: '1',
      minWidth: '0',
      cursor: 'inherit',
    },
    control: {
      display: 'inline-flex',
      alignItems: 'center',
      flexShrink: '0',
      width: '36px',
      height: '20px',
      // 1px padding + 1px border = the spec's 2px inset, and under border-box that
      // leaves a 32×16 content box: exactly thumb (16) + travel (16) wide and thumb
      // tall. With padding:2px the content box was 30×14 and the 16px thumb hung 2px
      // out the right-hand end of the track — the bug in the screenshot. Every number
      // in the spec survives; only where the 2px comes from changed.
      padding: '1px',
      borderRadius: 'full',
      bg: 'transparent',
      borderWidth: '1px',
      borderColor: 'fg.muted',
      transition: 'background 0.15s, border-color 0.15s',
      '@media (prefers-reduced-motion: reduce)': {
        transition: 'none',
      },
      _checked: {
        bg: 'accent.solid',
        borderColor: 'accent.solid',
      },
      // The focus lives on the hidden input, so the ring is claimed from it rather
      // than from the track, which can never be focused itself.
      _peerFocusVisible: {
        outline: '2px solid',
        outlineColor: 'focusRing',
        outlineOffset: '2px',
      },
    },
    thumb: {
      width: '16px',
      height: '16px',
      borderRadius: 'full',
      bg: 'fg.muted',
      transform: 'translateX(0)',
      transition: 'background 0.15s, transform 0.15s',
      '@media (prefers-reduced-motion: reduce)': {
        transition: 'none',
      },
      _checked: {
        bg: 'fg.onAccent',
        transform: 'translateX(16px)',
      },
    },
  },
})
