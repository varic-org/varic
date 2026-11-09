// A server's own download page (/download, pages/ServerDownloadPage.tsx): the desktop app that
// works with THIS server, for each platform, from Varic's release feed.
//
// The feed is `desktopReleases` in /config.js (40-varic-site.sh writes it from
// VARIC_DESKTOP_RELEASES_URL, which the image bakes): its releases.json lists every version ever
// published, newest first, each platform's file under v/<version>/ (apps/desktop/lib/releases.js).
// An app works with a server of its own major.minor (apps/desktop/lib/versiongate.js), so each
// platform gets the newest release of that line that has a build for it. Where none does, or
// the list cannot be read, the link is the feed's "Other versions" page at this server's version,
// which says what there is.

/** apps/desktop/lib/releases.js PLATFORMS, in the order the page lists them. */
export const PLATFORMS: ReadonlyArray<{ key: string; label: string }> = [
  { key: 'macos-arm64', label: 'macOS (Apple Silicon)' },
  { key: 'macos-x64', label: 'macOS (Intel)' },
  { key: 'windows-x64', label: 'Windows (x64)' },
  { key: 'linux-x64', label: 'Linux (x64 AppImage)' },
  { key: 'linux-arm64', label: 'Linux (arm64 AppImage)' },
]

export interface Download {
  key: string
  label: string
  url: string
  /** The release linked, or null when the link is the "Other versions" page. */
  version: string | null
  sizeMb: number | null
}

const FEED = /^https:\/\/[A-Za-z0-9.-]+(?::\d{1,5})?(?:\/[A-Za-z0-9._~/-]*)?$/
const SAFE_PATH = /^v\/[0-9A-Za-z.+-]+\/[0-9A-Za-z._+-]+$/

/** The release feed this server names, https only; null when it names none. */
export function releasesBase(config = typeof window !== 'undefined' ? window.__VARIC_CONFIG__ : undefined): string | null {
  const v = config?.desktopReleases
  return typeof v === 'string' && FEED.test(v) ? v.replace(/\/+$/, '') : null
}

/** `0.2` for `0.2.47` (or `0.2.47-rc.1`), null when it is not a version. */
export function appLine(version: string | null | undefined): string | null {
  const m = /^(\d+)\.(\d+)(?:\.\d+)?(?:[-+][0-9A-Za-z.+-]*)?$/.exec(version ?? '')
  return m ? `${m[1]}.${m[2]}` : null
}

export function versionsUrl(base: string, serverVersion: string, platform?: string): string {
  const q = new URLSearchParams({ v: serverVersion, ...(platform ? { platform } : {}) })
  return `${base}/versions.html?${q}`
}

/** One link per platform for a server on `serverVersion`, from a parsed releases.json (anything
 *  else, null included, reads as an empty list). */
export function downloads(index: unknown, serverVersion: string, base: string): Download[] {
  const line = appLine(serverVersion)
  const releases = index && typeof index === 'object' && Array.isArray((index as { releases?: unknown }).releases)
    ? ((index as { releases: unknown[] }).releases)
    : []
  const sameLine = releases.filter(
    (r): r is { version: string; files?: Record<string, unknown> } =>
      !!r && typeof r === 'object' && typeof (r as { version?: unknown }).version === 'string' && appLine((r as { version: string }).version) === line,
  )
  return PLATFORMS.map(({ key, label }) => {
    for (const r of line ? sameLine : []) {
      const f = r.files && Object.prototype.hasOwnProperty.call(r.files, key) ? (r.files[key] as { path?: unknown; size?: unknown }) : null
      if (!f || typeof f.path !== 'string' || !SAFE_PATH.test(f.path)) continue
      const sizeMb = Number.isFinite(f.size) ? Math.round((f.size as number) / 1e6) : null
      return { key, label, url: `${base}/${f.path}`, version: r.version, sizeMb }
    }
    return { key, label, url: versionsUrl(base, serverVersion, key), version: null, sizeMb: null }
  })
}
