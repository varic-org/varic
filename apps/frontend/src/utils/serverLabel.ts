// How the app names the Varic server it talks to (the shell's `server()`, apps/desktop/lib/server.js):
// "Varic Cloud" for the production Varic server (the shell says which), the bare host for any other. One helper, so every sentence
// that names the server says the same thing.

export interface ShellServer {
  origin: string
  host: string
  isCloud: boolean
  locked?: boolean
}

/** A server this computer has used (the shell's `servers()`), current first. */
export interface ShellServerRow extends ShellServer {
  current: boolean
  isDefault: boolean
  at: string | null
}

// Not toLocaleDateString: its short months differ by ICU build ("Sep" or "Sept").
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "Last used 12 Oct", or null when the shell does not know when. */
export function lastUsed(at: string | null): string | null {
  const when = at ? new Date(at) : null
  if (!when || Number.isNaN(when.getTime())) return null
  return `Last used ${when.getDate()} ${MONTHS[when.getMonth()]}`
}

/** Forget is offered for a server used before: not the current one, not the build's default
 *  (always listed), not under MDM, and only on a shell that has it. */
export function forgettable(row: ShellServerRow, bridge: { forgetServer?: unknown } | undefined, locked: boolean): boolean {
  return !row.current && !row.isDefault && !locked && typeof bridge?.forgetServer === 'function'
}

/** The server's own version, from the shell: none when it names none, or unreachable. */
export type ServerVersion =
  | { version: string | null; min_app_version: string | null; api_contract: number | null; shell_contract: number | null; runner_contract: number | null }
  | { offline: true }

export function serverLabel(server: Pick<ShellServer, 'host' | 'isCloud'>): string {
  return server.isCloud ? 'Varic Cloud' : server.host
}

/** The title-bar chip: "varic.acme.com · v1.5.2", "Varic Cloud · v1.6.0", "… · offline", or the
 *  name alone while the version is unknown. */
export function serverChip(server: ShellServer, version: ServerVersion | null): { text: string; version: string | null; offline: boolean; label: string } {
  const name = serverLabel(server)
  const offline = !!version && 'offline' in version
  const v = version && 'version' in version ? version.version : null
  const tail = offline ? 'offline' : v ? `v${v}` : null
  return {
    text: name,
    version: tail,
    offline,
    label: `Server ${server.origin}${offline ? ', offline' : v ? `, version ${v}` : ''}`,
  }
}
