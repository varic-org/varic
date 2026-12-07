// The desktop app on an older release than its server: the server moved (an update, a hosted
// release) and the app did not, so what shipped with the server is missing here. Said under the
// header on every page, not only as an icon in the corner (owner, 2026-12-07). A pre-release or
// an unreadable version on either side says nothing.
//
// Import-free, so test/app_behind_server.test.mjs executes it.

const SEMVER = /^(\d+)\.(\d+)\.(\d+)$/

function parts(v: string | null | undefined): number[] | null {
  const m = typeof v === 'string' ? SEMVER.exec(v.trim()) : null
  return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null
}

export function appBehindServer(
  appVersion: string | null | undefined,
  serverVersion: string | null | undefined,
): { text: string; key: string } | null {
  const a = parts(appVersion)
  const s = parts(serverVersion)
  if (!a || !s) return null
  const behind = a[0] - s[0] || a[1] - s[1] || a[2] - s[2]
  if (behind >= 0) return null
  return {
    text: `This server is v${serverVersion}; this app is v${appVersion}. Update the app to get what is new.`,
    key: `${appVersion}->${serverVersion}`,
  }
}
