// How many times the desktop shell said the hosted workspace changed (`cloud-changed`: a team-pass
// push, a switch, a sign-in or out) since the page loaded. The page is never reloaded for it, and
// the local workspace keeps one id across hosted workspaces, so a read keyed on that id depends on
// this too or it never runs again (R622). Import-free: test/workspace_reread.test.mjs executes it.

interface Bridge { onCloudChanged?: (cb: () => void) => () => void }

export function cloudEpoch(bridge: Bridge | undefined) {
  let n = 0
  const subs = new Set<() => void>()
  bridge?.onCloudChanged?.(() => { n += 1; for (const s of [...subs]) s() })
  return {
    get: () => n,
    subscribe: (cb: () => void) => { subs.add(cb); return () => { subs.delete(cb) } },
  }
}
