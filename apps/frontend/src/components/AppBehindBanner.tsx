import { useEffect, useState } from 'react'
import { appBehindServer } from '../utils/appBehindServer'
import { useServerVersion } from '../hooks/useServerVersion'
import { useUpdateApp } from '../hooks/useUpdateApp'
import { HeaderStrip, laterGet, laterSet } from './HeaderStrip'

const LATER = 'varic:app-behind-later'

// Desktop only: the server this app talks to moved to a newer release and the app did not.
// It keeps working within a minor (a newer minor blocks it outright, lib/versiongate.js), but
// what shipped with the server is missing here. The header's Update icon alone went unseen.
// The server's version follows the shell's re-checks, so a deploy while the app is open shows.
export function AppBehindBanner() {
  const [app, setApp] = useState<string | null>(null)
  const server = useServerVersion()
  const [later, setLater] = useState<string | null>(() => laterGet(LATER))
  const { busy, press } = useUpdateApp()

  useEffect(() => {
    let live = true
    window.varic?.appVersion?.().then((v) => { if (live) setApp(v) }).catch(() => {})
    return () => { live = false }
  }, [])

  const banner = appBehindServer(app, server && 'version' in server ? server.version : null)
  if (!banner || banner.key === later) return null
  return (
    <HeaderStrip
      tone="warning"
      text={banner.text}
      onLater={() => { laterSet(LATER, banner.key); setLater(banner.key) }}
      action={window.varic?.installShellUpdate || window.varic?.openDownloadPage ? { label: 'Update', onClick: press, busy } : null}
    />
  )
}
