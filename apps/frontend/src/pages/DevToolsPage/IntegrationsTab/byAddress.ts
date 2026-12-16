// ADD BY ADDRESS — the shape a row gets when a project gives varic a server's URL.
//
// A REACT-FREE LEAF. The two answers here are invisible when they are wrong: the stored shape
// is the one the owned client reads back, and a warning that fires on the wrong address is
// either noise on every row or silence on the one that matters.
//
// Nothing here says the protocol's name: the door, the group's line and the form do
// (`groups.ts`, `ByAddressForm.tsx`), and `mcp_word.test.mjs` keeps it out of everything
// else.
//
// Run: npm test -w apps/frontend  (test/by_address.test.mjs)

/** The `Connection.integration` a by-address row is written under.
 *
 *  `Connection.integration` is a bare `CharField` with NO `choices` on either plane, which is
 *  what makes a customer's own server a ROW rather than a release. The registry has no entry
 *  for this key, so `checkable()` correctly answers false and the row reads *"Saved — no check
 *  for this one"* — the honest sentence, already written.
 *
 *  NO FAKE CHECKER. Release 2's check is a real handshake; a token-shaped fake now would be a
 *  wrong mental model to unwind on rows customers had already saved. */
export const BY_ADDRESS_ID = 'http'

/**
 * The stored shape, decided NOW while no customer data exists — `{transport, url, headers}`,
 * plus `preset` on a row Browse saved from one.
 *
 * Release 1's form fills only the plain-HTTP case, and `transport` looks like a field with one
 * possible value. It is not: Release 2's first-class case is a server spoken to over SSE or
 * streamable HTTP, and the narrow shape (a bare `url`) would mean rewriting records real
 * customers had already saved. The cost of carrying it now is one key nobody reads yet.
 *
 * `headers` is a dict and not a list of pairs because that is what every client library takes,
 * and it is where an `Authorization` line goes — which is why the form stores it as a SECRET
 * and this function never sees a value it should not.
 */
export function byAddressConfig(
  url: string, preset = '',
): { transport: string; url: string; preset?: string } {
  const out: { transport: string; url: string; preset?: string } = { transport: transportFor(url), url: url.trim() }
  // `preset` is written ONLY when there is one — a row a person typed the address of has no
  // preset key at all, so `secret_keys`-style readers never meet an empty string. It is the
  // id of the fact sheet the address came from (one file per preset under
  // `services/integrations/`, the same package that serves the catalog): the
  // row wears that mark, and Browse says Connected for it. Nothing downstream dials any
  // differently for it — the owned client reads `url` and the `headers` secret, as ever.
  if (preset) out.preset = preset
  return out
}

/**
 * `http` or `sse`, INFERRED — because nobody knows their transport and a picker would ask
 * them to classify a string a vendor handed them.
 *
 * Those are the two a run can dial. The connector takes a URL, so an address that is not one
 * cannot be reached at all — a package or a command (`npx -y some-server`,
 * `uvx some-package`) is a server varic would have to RUN rather than call, and varic runs
 * only the ones it hosts itself (MongoDB, under Databases), never a command typed here.
 * `addressProblem` is what says so on the form; this function only classifies what is dialable.
 */
export function transportFor(url: string): string {
  const u = url.trim().toLowerCase()
  // `/sse` is the convention every hosted server that speaks it uses for its endpoint.
  return u.endsWith('/sse') || u.includes('/sse?') ? 'sse' : 'http'
}

/**
 * The sentence for an address a run could never reach, or ''.
 *
 * Refused on the FORM rather than at run time, because at run time it is one line in a
 * report on a diagnosis that is already weaker for missing the source — and by then the
 * person who pasted it has gone. The vendor's own install snippet is usually a command, so
 * pasting one is the likely mistake rather than an exotic one.
 */
export function addressProblem(url: string): string {
  const u = url.trim()
  if (!u) return ''
  if (/^https?:\/\//i.test(u)) return ''
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(u)) {
    return 'varic can reach a server over https, and this address names another protocol.'
  }
  return (
    'That looks like a command to run a server rather than an address to call one. '
    + 'varic connects to a server that is already running, so paste its https address.'
  )
}

/** Parse the header box: one `Name: value` per line. Blank lines and a missing colon are
 *  skipped rather than rejected — a header box is a place people paste, and refusing the whole
 *  form over a stray line is a worse answer than ignoring it. */
export function parseHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const line of String(text || '').split('\n')) {
    const at = line.indexOf(':')
    if (at <= 0) continue
    const key = line.slice(0, at).trim()
    const value = line.slice(at + 1).trim()
    if (key && value) out[key] = value
  }
  return out
}

/**
 * An address this project's runs will not be able to reach — or ''.
 *
 * `runsOnThisMachine` is `Project.execution_mode === 'local'`, and it is DELIBERATELY NOT the
 * tab's `isLocal` prop. That prop is `isLocalDesktopRunner(mode)` — it also
 * requires the Electron bridge — because the credential it governs is a subscription sign-in
 * that only the shell can perform. This question is different: it asks WHERE THE RUN HAPPENS.
 * A local project opened in an ordinary browser against the app's backend is a supported case
 * (it is what the browser E2E harness drives), and there `isLocal` is false while the runs are on this very machine — so keying
 * the warning on it would tell a user that `localhost` is unreachable from the one place it
 * certainly is. Found by driving it, not by reading it.
 */
export function addressWarning(url: string, runsOnThisMachine: boolean): string {
  const value = String(url || '').trim()
  if (!value) return ''
  let host = ''
  try {
    host = new URL(value).hostname.toLowerCase()
  } catch {
    return ''
  }
  // `[::1]` WITH THE BRACKETS: `URL.hostname` keeps them on an IPv6 literal, so a bare
  // '::1' comparison silently never matches and the one address most likely to be typed by
  // somebody testing locally slips through unwarned.
  const onThisMachine = host === 'localhost' || host === '127.0.0.1' || host === '[::1]'
    || host === '::1' || host === '0.0.0.0' || host.endsWith('.local')
  // A WARNING, not a block: the backend is the one that refuses (`connection_scope.refused_address`)
  // and its sentence is shown verbatim on Save. This only says so before the press.
  if (onThisMachine && !runsOnThisMachine) {
    return 'This address is on your own machine, which the Varic server cannot reach, so it '
      + 'will not be saved here. Use a public https address, or run this on your own machine.'
  }
  return ''
}

/** Whether Save asks the server first if it wants a sign-in: only a typed address with no
 *  headers, where the form can offer Connect instead. A preset knows its own way in, and
 *  headers are the person saying how they will authenticate. */
export function probesBeforeSave(hasPreset: boolean, headers: string, canConnect: boolean): boolean {
  return !hasPreset && !headers.trim() && canConnect
}
