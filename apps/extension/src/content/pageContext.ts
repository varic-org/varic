import type { Environment, PageContext } from '../types/packet'

/** Read the page-level half of the envelope. Pure DOM reads; no capture UI. */
export function collectPageContext(doc: Document = document): PageContext {
  const url = new URL(doc.location.href)
  const query: Record<string, string> = {}
  url.searchParams.forEach((value, key) => {
    query[key] = value
  })
  return {
    url: url.href,
    // THE ROUTE KEY, not a label. `extension_ingest.split_routes` groups a packet's entries
    // by this, so it decides what counts as "another page" — the 202's `routes[]`, the
    // resolver's per-page loop, and the `MARKED ON:` line all follow it.
    //
    // `url.pathname` alone drops the fragment, so on a hash-routed SPA (`#/pricing`,
    // `#/demo`) every screen reported `/` and three pages collapsed into one route group.
    //
    // A HASH ROUTE AND AN ANCHOR ARE NOT THE SAME THING and the leading slash is the only
    // thing that separates them. `#/pricing` is a route; `#pricing` is a jump link on one
    // page. Guessing wrong is bad both ways: fold every anchor in and a single page splits
    // into five routes; fold none in and a whole class of app reports one page for its
    // entire site. `#/` is the convention every hash router emits, so that is the test.
    path: url.hash.startsWith('#/') ? url.pathname + url.hash : url.pathname,
    query,
    title: doc.title,
    referrer: doc.referrer,
    lang: doc.documentElement.lang || navigator.language,
  }
}

export function collectEnvironment(view: Window = window): Environment {
  return {
    viewport: { w: view.innerWidth, h: view.innerHeight },
    dpr: view.devicePixelRatio,
    // Browser zoom is not directly readable; this ratio is the standard approximation and
    // is 1 at 100%. Recorded rather than corrected for — see Environment.units.
    zoom: view.outerWidth > 0 ? view.innerWidth / view.outerWidth : 1,
    units: 'css-px',
    color_scheme: view.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light',
    prefers_reduced_motion: view.matchMedia('(prefers-reduced-motion: reduce)').matches,
    user_agent: navigator.userAgent,
    captured_at: new Date().toISOString(),
  }
}
