/**
 * `patch` as the diff parser needs it: with a file header. `git diff` writes one; GitHub's
 * per-file `patch` starts at the first `@@`, and the parser throws on that.
 */
export function withFileHeader(patch: string): string {
  if (!patch.startsWith('@@')) return patch
  const added = patch.startsWith('@@ -0,0 ')
  const deleted = /^@@ -\S+ \+0,0 @@/.test(patch)
  return [
    'diff --git a/file b/file',
    ...(added ? ['new file mode 100644'] : deleted ? ['deleted file mode 100644'] : []),
    `--- ${added ? '/dev/null' : 'a/file'}`,
    `+++ ${deleted ? '/dev/null' : 'b/file'}`,
    patch,
  ].join('\n')
}
