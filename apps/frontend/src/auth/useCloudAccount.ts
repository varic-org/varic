import { useEffect, useState } from 'react'
import type { CloudAccount } from '../utils/cloudAccount'

/** Is this the desktop app's own page, where the signed-in account is the shell's? */
export const hasCloudAccount = (): boolean => typeof window !== 'undefined' && !!window.varic?.cloudAccount

/** The Varic server account the desktop app is signed in with; null anywhere else. Offline it
 *  names only the last active workspace. Re-read when the shell says the hosted side changed. */
export function useCloudAccount(): CloudAccount | null {
  const [account, setAccount] = useState<CloudAccount | null>(null)
  useEffect(() => {
    const bridge = window.varic
    if (!bridge?.cloudAccount) return
    let live = true
    const read = () => { bridge.cloudAccount().then(a => { if (live) setAccount(a) }).catch(() => {}) }
    read()
    const off = bridge.onCloudChanged?.(read)
    return () => { live = false; off?.() }
  }, [])
  return account
}
