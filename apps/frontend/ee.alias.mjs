/**
 * Where `@ee` points: the private checkout's frontend entry when VARIC_EE_PATH names one,
 * the in-tree community stub otherwise. Shared by vite.config.js and its test, so the rule
 * is written once.
 *
 *   $VARIC_EE_PATH/frontend/src/index.ts   — default-exports an EeModule (src/ee/types.ts)
 *
 * Set and wrong fails the build naming the path, the same contract as the backend half
 * (services/backend/config/ee.py): a configured edition never silently builds as community.
 */
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'

export const ENV = 'VARIC_EE_PATH'

/**
 * @param {string} appDir  apps/frontend, absolute
 * @param {Record<string, string | undefined>} env
 * @returns {string} absolute path the alias resolves to
 */
export function eeEntry(appDir, env = process.env) {
  const raw = (env[ENV] || '').trim()
  if (!raw) return resolve(appDir, 'src/ee/stub.ts')
  const entry = resolve(raw, 'frontend/src/index.ts')
  if (!existsSync(entry)) {
    throw new Error(`${ENV}=${raw} is set but ${entry} does not exist. Unset ${ENV} to build the community edition.`)
  }
  return entry
}
