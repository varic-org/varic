/**
 * The auth token must never reach the customer's page.
 *
 * The rule that guarantees it is structural: only src/background/ may touch the credential,
 * and no bundle that gets injected into a page may contain a src/background/ module. This
 * file checks the EMITTED BUNDLE via esbuild's metafile, so a stray import fails the build
 * rather than shipping. Reviewing imports by eye is the thing that eventually misses one.
 *
 * It reads the emitted bundle rather than the source import graph on purpose: an import that
 * esbuild tree-shakes away is not in the shipped file and therefore is not a leak. The
 * consequence is that a dead `import { authStatus }` passes — which is correct, and the
 * moment anything actually CALLS it the module lands in the bundle and the build goes red.
 *
 * WHY IT THROWS ON A MISS INSTEAD OF RETURNING []. This is the single structural control
 * over the credential, and until 2026-08-21 its failure mode was SILENT PASS: the entry
 * points were matched by exact string against a hand-maintained list, so writing
 * './src/content/contentScript.ts' instead of 'src/content/contentScript.ts' matched no
 * output, found no leaks, and exited 0 with the token in the page bundle. A guard whose
 * misconfiguration looks identical to success is not a guard. So: spellings are normalized
 * on both sides, and an entry point that matched no output is an ERROR, not an empty result.
 */

/** Any module path under this directory is privileged and page-injected code may not use it. */
export const PRIVILEGED_DIR = 'src/background/'

/**
 * esbuild emits POSIX-ish relative paths; callers may spell the same file './x' or 'x'.
 * @param {string} path
 * @returns {string}
 */
function normalizePath(path) {
  return String(path).replace(/\\/g, '/').replace(/^\.\//, '')
}

/**
 * UNPRIVILEGED, not merely page-injected. This took the content bundle only, which read as
 * "the bundle that runs in the customer's document" — but the property being enforced is
 * "holds no credential", and the PANEL holds none either. So the panel's import of
 * `src/background/tabSessions` passed a guard that had never been pointed at it. Passing the
 * panel's metafile in without naming its entry point changes nothing: the loop below skips
 * every output whose `entryPoint` is not in `wanted`, so the widening has to happen HERE, in
 * the list of what is checked.
 *
 * @param {{ outputs: Record<string, { entryPoint?: string, inputs: Record<string, unknown> }> }} metafile
 * @param {string[]} unprivilegedEntryPoints entryPoint paths whose bundles must hold no credential
 * @returns {{ output: string, input: string }[]} one row per privileged module that leaked
 */
export function privilegedLeaks(metafile, unprivilegedEntryPoints) {
  const wanted = new Set(unprivilegedEntryPoints.map(normalizePath))
  if (wanted.size === 0) {
    throw new Error('bundle guard: no unprivileged entry points to check — nothing was guarded')
  }
  const matched = new Set()
  const leaks = []
  for (const [output, meta] of Object.entries(metafile.outputs)) {
    if (meta.entryPoint === undefined) continue
    const entry = normalizePath(meta.entryPoint)
    if (!wanted.has(entry)) continue
    matched.add(entry)
    for (const input of Object.keys(meta.inputs)) {
      if (normalizePath(input).includes(PRIVILEGED_DIR)) leaks.push({ output, input })
    }
  }
  const unchecked = [...wanted].filter((entry) => !matched.has(entry))
  if (unchecked.length > 0) {
    throw new Error(
      'bundle guard: no emitted bundle has entry point ' +
        unchecked.join(', ') +
        ' — the guard checked nothing for it. Fix the entry-point spelling; do not delete this check.',
    )
  }
  return leaks
}

/**
 * @param {{ output: string, input: string }[]} leaks
 * @returns {string}
 */
export function formatLeaks(leaks) {
  return leaks
    .map((l) => `  ${l.output} pulls in ${l.input} — this bundle holds no credential and may not touch the token`)
    .join('\n')
}
