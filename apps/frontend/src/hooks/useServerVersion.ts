import { useEffect, useState } from 'react'
import type { ServerVersion } from '../utils/serverLabel'

// The desktop app's server version, kept current: read on mount, then taken from the shell's
// push whenever its fresh read moves — a server deployed while the app is open, gone offline,
// or back. Never re-read on focus here: the shell's focus re-check is throttled, and with the
// server down every read from the page would be a fetch. Null on the web and until answered.
export function useServerVersion(): ServerVersion | null {
  const [version, setVersion] = useState<ServerVersion | null>(null)
  useEffect(() => {
    let live = true
    window.varic?.serverVersion?.().then((v) => { if (live) setVersion(v) }).catch(() => {})
    const off = window.varic?.onServerVersion?.((v) => { if (live) setVersion(v) })
    return () => {
      live = false
      if (typeof off === 'function') off()
    }
  }, [])
  return version
}
