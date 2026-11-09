import { defineConfig } from '@chakra-ui/react'
import { colors } from './tokens/colors'
import { fonts, textStyles } from './tokens/typography'
import { radii } from './tokens/radii'
import { shadows } from './tokens/shadows'
import { zIndex } from './tokens/zindex'
import { buttonRecipe } from './recipes/button.recipe'
import { inputRecipe } from './recipes/input.recipe'
import { textareaRecipe } from './recipes/textarea.recipe'
import { selectRecipe } from './recipes/select.recipe'
import { badgeRecipe } from './recipes/badge.recipe'
import { fieldSlotRecipe } from './recipes/field.recipe'
import { modalSlotRecipe } from './recipes/modal.recipe'
import { menuSlotRecipe } from './recipes/menu.recipe'
import { popoverSlotRecipe } from './recipes/popover.recipe'
import { optionSelectSlotRecipe } from './recipes/option-select.recipe'
import { searchSelectSlotRecipe } from './recipes/search-select.recipe'
import { segmentedControlSlotRecipe } from './recipes/segmented-control.recipe'
import { choiceCardsSlotRecipe } from './recipes/choice-cards.recipe'
import { switchSlotRecipe } from './recipes/switch.recipe'

// COMPAT BRIDGE: the old design-system exposed `colors.*` as raw `var(--color-*)` strings,
// concatenated into CSS by ~20 pages. We keep those vars alive, but now their VALUES come
// from the Chakra semantic tokens (which carry _light/_dark) instead of the hand-rolled
// ThemeContext. next-themes flips .class on <html>; Chakra's _dark resolves; the vars follow.
const compatVars = {
  '--color-bg': '{colors.bg.canvas}',
  '--color-card-bg': '{colors.bg.surface}',
  '--color-header-bg': '{colors.bg.muted}',
  '--color-section-bg': '{colors.bg.subtle}',
  '--color-border': '{colors.border.default}',
  '--color-row-border': '{colors.border.subtle}',
  '--color-row-hover': '{colors.bg.hover}',
  '--color-text': '{colors.fg.default}',
  '--color-muted': '{colors.fg.muted}',
  '--color-accent': '{colors.accent.solid}',
  '--color-risk-on': '{colors.success.solid}',
  '--color-risk-on-light': '{colors.success.subtle}',
  '--color-risk-off': '{colors.danger.solid}',
  '--color-risk-off-light': '{colors.danger.subtle}',
  '--color-score-mid-light': '{colors.scoreMid.subtle}',
  '--color-warn': '{colors.warning.solid}',
  '--color-warn-light': '{colors.warning.subtle}',
  '--color-in-progress-bg': '{colors.status.inProgress.subtle}',
  '--color-in-progress-text': '{colors.status.inProgress.solid}',
  '--color-type-badge-backend': '{colors.type.backend.solid}',
  '--color-type-badge-frontend': '{colors.type.frontend.solid}',
  '--color-type-badge-fullstack': '{colors.type.fullstack.solid}',
  '--color-type-badge-bg-backend': '{colors.type.backend.subtle}',
  '--color-type-badge-bg-frontend': '{colors.type.frontend.subtle}',
  '--color-type-badge-bg-fullstack': '{colors.type.fullstack.subtle}',
}

export const config = defineConfig({
  cssVarsRoot: ':where(html)',
  // The PALETTE axis (see tokens/colors.ts). next-themes owns light/dark via a
  // class on <html>; the palette rides alongside it as `data-palette`, so the two
  // are independent and every combination is expressible.
  //
  // These flatten to `:root[data-palette=iris]` (0,2,0) and
  // `:root[data-palette=iris].dark` (0,3,0), which outrank the built-in
  // `:root,.light` and `.dark` selectors (both 0,1,0) on SPECIFICITY rather than
  // on source order — dropping `:root` here would leave iris-light tied with
  // `:root` and correct only by emission order, which nothing guarantees.
  // Classic stays the fallback for any root with no `data-palette` at all.
  // Verified end-to-end by packages/ui/scripts/check-palettes.ts.
  conditions: {
    irisLight: '&:root[data-palette=iris]',
    irisDark: '&:root[data-palette=iris].dark, &:root[data-palette=iris][data-theme=dark]',
  },
  theme: {
    tokens: {
      fonts,
      radii,
      zIndex,
    },
    semanticTokens: {
      colors,
      shadows,
    },
    textStyles,
    // The paper grain on the app's GROUND (page, rail, full-pane tab grounds) — never on a
    // surface. Fixed attachment pins every tile to the viewport, so grounds meet with no seam.
    // The image is the app's `--varic-grain`; an app that defines none gets no grain.
    layerStyles: {
      ground: {
        value: { bgImage: 'var(--varic-grain)', bgSize: '124px 124px', bgAttachment: 'fixed' },
      },
    },
    recipes: {
      button: buttonRecipe,
      input: inputRecipe,
      textarea: textareaRecipe,
      select: selectRecipe,
      badge: badgeRecipe,
    },
    slotRecipes: {
      field: fieldSlotRecipe,
      modal: modalSlotRecipe,
      // `menu` would merge with Chakra's default menu recipe — register under uiMenu.
      uiMenu: menuSlotRecipe,
      // Same rule: `popover` is Chakra's own key — register under uiPopover.
      uiPopover: popoverSlotRecipe,
      // `select` is taken by the NATIVE <select> recipe — this styles the
      // composite listbox that can render a subtext, which that one cannot.
      uiOptionSelect: optionSelectSlotRecipe,
      // Same rule again: `combobox` is Chakra's own key. This is the type-to-filter
      // member of the select family (long lists — branches, models, repos).
      uiSearchSelect: searchSelectSlotRecipe,
      segmentedControl: segmentedControlSlotRecipe,
      // A radiogroup of explained choices; `radioCard` is Chakra's own key.
      uiChoiceCards: choiceCardsSlotRecipe,
      // Same rule as uiMenu/uiPopover: `switch` is Chakra's own key.
      uiSwitch: switchSlotRecipe,
    },
  },
  globalCss: {
    html: compatVars,
    body: {
      bg: 'bg.canvas',
      color: 'fg.default',
      fontFamily: 'body',
      fontSize: '15px',
      WebkitFontSmoothing: 'antialiased',
    },
  } as Parameters<typeof defineConfig>[0]['globalCss'],
})
