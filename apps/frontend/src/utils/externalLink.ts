// Does a link leave the app? Import-free, so it runs under `node --test`
// (test/markdown_link.test.mjs). The React half is design-system/components/MarkdownLink.tsx.

/** True when `href` is an address on another origin (or another scheme) than the page it is
 *  drawn on. A relative link, a fragment, and the page's own origin are inside the app. The
 *  PARSED origin is compared, never a prefix: `http://127.0.0.1:5000@evil.example/` is
 *  evil.example. */
export function leavesApp(href: string | undefined, origin: string): boolean {
  if (!href) return false
  try {
    return new URL(href, `${origin}/`).origin !== origin
  } catch {
    return false
  }
}
