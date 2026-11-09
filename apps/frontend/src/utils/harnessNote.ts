// A first connect chose the harness (devtools/harness/autopick.py): said once, quietly, whichever
// surface connected -- the app's own requests (services/axios.ts) and the shell's team writes.
import { toaster } from '@varic/ui'

export const HARNESS_SET_HEADER = 'x-varic-harness-set'

export function harnessSetNote(name: string | null | undefined): void {
  if (name) toaster.create({ description: `Harness set to ${name}. Change it in Settings › Harness.`, type: 'info' })
}

export function noteFromHeader(raw: string | null | undefined): void {
  if (!raw) return
  let name = raw
  try { name = decodeURIComponent(raw) } catch { /* sent plain */ }
  harnessSetNote(name)
}
