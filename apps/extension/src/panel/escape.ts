/**
 * Every string that reaches the panel's innerHTML goes through here first.
 *
 * The panel renders text that came out of the CUSTOMER'S page — element selectors, the text
 * the designer typed, a `data-testid` written by whoever built the site. `<img onerror>` in a
 * class name is a real thing, and the panel runs on the extension's own origin with
 * chrome.* in scope, which is the one place in this extension where an injection is worth
 * something. There is no unescaped path: `changeList.ts` and `siteNotice.ts` build strings and
 * nothing else builds strings.
 */
export function esc(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

/** The mock truncates to 26 characters in `.t2` and 44 in `.t3`; the ellipsis is the mock's. */
export function trunc(value: string, max: number): string {
  return value.length <= max ? value : value.slice(0, max - 1) + '…'
}
