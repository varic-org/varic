import { useCallback, useState } from 'react'
import { updateApp } from '../utils/updateApp'

const isOk = (r: unknown) => !!r && typeof r === 'object' && (r as { ok?: boolean }).ok === true

// Update pressed: busy until the shell answers. Answered ok, the app is quitting to install and
// stays busy; it could not install here (the download page opened) or failed: pressable again.
export function useUpdateApp(): { busy: boolean; press: () => void } {
  const [busy, setBusy] = useState(false)
  const press = useCallback(() => {
    setBusy(true)
    updateApp().then((r) => { if (!isOk(r)) setBusy(false) }, () => setBusy(false))
  }, [])
  return { busy, press }
}
