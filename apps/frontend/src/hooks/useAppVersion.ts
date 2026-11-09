import { useEffect, useState } from 'react'

// The app version to display in the UI.
//   - Web:     the build-time __APP_VERSION__ (the shell version at build time).
//   - Desktop: window.varic.appVersion() — the ACTUAL installed .dmg version — overrides it.
// Returns null only when neither is available (an old shell with no appVersion IPC and no
// build constant), so callers can hide the label rather than show a bogus version.
export function useAppVersion(): string | null {
  const build = typeof __APP_VERSION__ !== 'undefined' && __APP_VERSION__ !== '0.0.0' ? __APP_VERSION__ : null
  const [version, setVersion] = useState<string | null>(build)
  useEffect(() => {
    window.varic?.appVersion?.()
      .then((v) => { if (v) setVersion(v) })
      .catch(() => {})
  }, [])
  return version
}
