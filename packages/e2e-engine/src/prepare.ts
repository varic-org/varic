import { spawnSync } from 'node:child_process'
import { dirname, isAbsolute, resolve } from 'node:path'
import type { FullConfig } from '@playwright/test'
import type { E2EUse } from './config.ts'

/** globalSetup: the config's `prepare` command, once, before any worker boots. Its `env` is set
 * on this process, which every worker (and so every boot) inherits. */
export function runPrepare(e2e: E2EUse, root: string, env: NodeJS.ProcessEnv = process.env): boolean {
  const p = e2e.prepare
  if (!p) return false
  const names = Object.keys(p.env ?? {})
  if (names.length && names.every((n) => env[n])) return false
  const out = isAbsolute(e2e.out) ? e2e.out : resolve(root, e2e.out)
  const fill = (s: string) => s.split('{out}').join(out)
  const r = spawnSync(p.command[0], p.command.slice(1).map(fill), {
    cwd: resolve(root, p.cwd ?? '.'),
    env,
    stdio: 'inherit',
  })
  if (r.status !== 0) throw new Error(`prepare ${p.command.join(' ')} failed (${r.error?.message ?? `exit ${r.status}`})`)
  for (const [k, v] of Object.entries(p.env ?? {})) env[k] = fill(v)
  return true
}

export default function prepare(config: FullConfig): void {
  const e2e = (config.projects[0]?.use as { e2e?: E2EUse }).e2e
  if (e2e) runPrepare(e2e, config.configFile ? dirname(config.configFile) : process.cwd())
}
