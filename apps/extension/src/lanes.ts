/**
 * WHERE THIS BUILD POINTS — the two URLs, in one place.
 *
 * Both are baked at build time by `build.mjs` from ONE lane symbol (see environments.mjs):
 * the API the extension calls, and the app whose pages it opens in a tab. They were declared
 * twice — `DEFAULT_API_BASE` in background/transport.ts, `DEFAULT_APP_BASE` in
 * background/signIn.ts — which was fine while only the worker needed them.
 *
 * The panel needs the APP base now (`See the build ↗` opens the run in the Varic app), and
 * the panel must not import from src/background: that is where the credential lives, and the
 * panel's standing property is that the token never comes near it. Copying the two-line
 * resolution into the panel would have been a third spelling of a value whose whole purpose
 * is that the two halves cannot disagree. So it moves here, above both, and transport.ts and
 * signIn.ts re-export their own names unchanged.
 */
declare const __VARIC_API_BASE__: string
declare const __VARIC_APP_BASE__: string
declare const __VARIC_LANE__: string

export const DEFAULT_API_BASE =
  typeof __VARIC_API_BASE__ === 'string' && __VARIC_API_BASE__ !== ''
    ? __VARIC_API_BASE__
    : 'http://localhost:8001' // no define = not a build (tests); never a deployment

/**
 * Empty means "the same origin serves both", which is what the deployed lanes are. A split
 * local stack — Vite on one port, Django on another — says so with VARIC_APP_BASE.
 */
export const DEFAULT_APP_BASE =
  typeof __VARIC_APP_BASE__ === 'string' && __VARIC_APP_BASE__ !== ''
    ? __VARIC_APP_BASE__
    : DEFAULT_API_BASE

/**
 * The lane's human label — 'LOCAL', 'UAT', or '' for production, straight off
 * `environments.mjs`. Production is deliberately empty: a customer sees no environment chip.
 *
 * SHOWN IN THE PANEL, and that is the whole point. The extension is distributed as a zip
 * people load unpacked, so there is no store version, no auto-update, and nothing else that
 * can answer "which build is this?" when a tester reports something. The lane belongs next to
 * it because a UAT build and a production build differ in the one way that makes a bug report
 * unreproducible — which account database it is talking to.
 */
export const LANE_LABEL = typeof __VARIC_LANE__ === 'string' ? __VARIC_LANE__ : ''
