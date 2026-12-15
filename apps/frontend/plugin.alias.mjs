/**
 * Where `@plugin` points: a plugin checkout's frontend entry when VARIC_PLUGIN_PATH names one,
 * the in-tree stub otherwise. Shared by vite.config.js and its test, so the rule is written once.
 *
 *   $VARIC_PLUGIN_PATH/frontend/src/index.ts   — default-exports a PluginModule (src/plugin/types.ts)
 *
 * Set and wrong fails the build naming the path, the same contract as the backend half
 * (services/backend/config/plugins.py): a configured plugin never silently builds without it.
 */
import { existsSync } from 'node:fs'
import { resolve } from 'node:path'

export const ENV = 'VARIC_PLUGIN_PATH'

/**
 * @param {string} appDir  apps/frontend, absolute
 * @param {Record<string, string | undefined>} env
 * @returns {string} absolute path the alias resolves to
 */
export function pluginEntry(appDir, env = process.env) {
  const raw = (env[ENV] || '').trim()
  if (!raw) return resolve(appDir, 'src/plugin/stub.ts')
  const entry = resolve(raw, 'frontend/src/index.ts')
  if (!existsSync(entry)) {
    throw new Error(`${ENV}=${raw} is set but ${entry} does not exist. Unset ${ENV} to build without a plugin.`)
  }
  return entry
}
