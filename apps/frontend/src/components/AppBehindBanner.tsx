import { useEffect, useState } from 'react'
import { appBehindServer } from '../utils/appBehindServer'
import { updateApp } from '../utils/updateApp'
import { HeaderStrip, laterGet, laterSet } from './HeaderStrip'

const LATER = 'varic:app-behind-later'

// Desktop only: the server this app talks to moved to a newer release and the app did not.
// It keeps working within a minor (a newer minor blocks it outright, lib/versiongate.js), but
// what shipped with the server is missing here. The header's Update icon alone went unseen.
export function AppBehindBanner() {
  const [banner, setBanner] = useState<ReturnType<typeof appBehindServer>>(null)
  const [later, setLater] = useState<string | null>(() => laterGet(LATER))

  useEffect(() => {
    const bridge = window.varic
    if (!bridge?.appVersion || !bridge.serverVersion) return
    let live = true
    Promise.all([bridge.appVersion(), bridge.serverVersion()])
      .then(([app, server]) => {
        const v = server && 'version' in server ? server.version : null
        if (live) setBanner(appBehindServer(app, v))
      })
      .catch(() => {})
    return () => { live = false }
  }, [])

  if (!banner || banner.key === later) return null
  return (
    <HeaderStrip
      tone="warning"
      text={banner.text}
      onLater={() => { laterSet(LATER, banner.key); setLater(banner.key) }}
      action={window.varic?.installShellUpdate || window.varic?.openDownloadPage ? { label: 'Update', onClick: updateApp } : null}
    />
  )
}
