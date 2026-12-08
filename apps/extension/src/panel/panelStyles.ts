import { SERVER_CSS } from './serverSheet'
import { CHROME_CSS } from './panelChromeStyles'
import { LIST_CSS } from './panelListStyles'
import { PICKER_CSS } from './panelPickerStyles'
import { PANEL_TOKENS } from './panelTokens'

/**
 * The panel's whole stylesheet, as one string injected into a `<style>` at load.
 *
 * NOT a `.css` file next to the HTML: build.mjs bundles exactly the three entry points the
 * manifest names, and a fourth asset to copy is a fourth thing that can be forgotten in a
 * release. Keeping it in TS also means the token values come from `ui/tokens.ts`, which is
 * what `tokens.test.ts` pins to the mock.
 *
 * THIS DOCSTRING USED TO CONTAIN THE `.ph` AND `.auth` RULES. An unterminated comment opened
 * here at line 5 and closed after them, so the only styling the account button ever had was
 * inside a comment: it shipped as an unstyled browser-default control — light grey, full
 * email, no ellipsis — in a dark panel. Nothing failed, because a CSS rule that is never
 * emitted looks exactly like a CSS rule that is never needed. The rules are real now and live
 * in panelChromeStyles.ts with everything else, re-tinted to the panel's own tokens: the
 * commented-out pair used `#0f766e` and `#d8dce2`, which belong to another product's palette
 * and would have failed contrast on `--panel` had they ever rendered.
 */
// PICKER_CSS AFTER CHROME_CSS, not before: the picker's menu reuses `.bs` and overrides
// several of its rules, and a few of those overrides tie on specificity and are settled
// by source order.
export const PANEL_CSS = [PANEL_TOKENS, CHROME_CSS, PICKER_CSS, LIST_CSS, SERVER_CSS].join('\n')
