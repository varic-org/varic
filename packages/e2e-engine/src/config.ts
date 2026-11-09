import { randomBytes } from 'node:crypto'
import { join } from 'node:path'
import { defineConfig, type PlaywrightTestConfig } from '@playwright/test'

/** Everything a project declares. Paths are relative to the config file. */
export interface E2EOptions {
  name: string
  boot?: {
    command?: string[]
    /** Regex on a boot stdout line; named groups `baseURL` and `state` (a JSON file path). */
    ready?: string
    /** Polled until it answers when there is no `ready`; also the default baseURL. */
    url?: string
    timeoutS?: number
    stopGraceS?: number
  }
  adapter?: string
  cases?: string
  fakeModel?: { scripts?: string; rules?: string; responder?: string[] }
  lanes?: { real?: { requires?: string[] } }
  /** `command`: the CLI the note-writing helpers (write-cases, triage) pipe to. `paths`: a PR
   * gets new tests from the AI writer only when it touches one of these path prefixes (repo
   * relative). `context`: files (relative to this config) the writer and fixer read first. */
  ai?: { command?: string[]; paths?: string[]; context?: string[] }
  drafts?: string
  testDir?: string
  retries?: number
  workers?: number
  /** Per-test timeout in seconds. */
  timeoutS?: number
  /** Run once before any worker boots (e.g. build the UI every boot then shares). `{out}` in
   * `command` and `env` values is the run's out folder; `env` is exported to every boot. It is
   * skipped when every `env` name is already set. `cwd` is relative to the config file. */
  prepare?: { command: string[]; cwd?: string; env?: Record<string, string> }
}

/** What reaches the fixtures and the reporter (JSON-safe). */
export interface E2EUse extends E2EOptions {
  lane: Lane
  runId: string
  /** The run's output folder, absolute or relative to the config file. */
  out: string
}

export type Lane = 'fake' | 'real'

export class LaneError extends Error {}

export const REAL_REQUIRES = ['E2E_REAL_BASE_URL', 'E2E_REAL_API_KEY', 'E2E_REAL_MODEL']

/** `--project real` / `--project=real` on the command line, if any. */
export function argvLane(argv: string[]): string | undefined {
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--project') return argv[i + 1]
    if (argv[i].startsWith('--project=')) return argv[i].slice('--project='.length)
  }
  return undefined
}

export function resolveLane(opts: E2EOptions, env: NodeJS.ProcessEnv = process.env, argv: string[] = []): Lane {
  const lane = env.E2E_LANE || argvLane(argv) || 'fake'
  if (lane !== 'fake' && lane !== 'real') throw new LaneError(`E2E_LANE must be fake or real, not ${lane}`)
  if (lane === 'real') {
    const missing = (opts.lanes?.real?.requires ?? REAL_REQUIRES).filter((k) => !env[k])
    if (missing.length) throw new LaneError(`real lane needs ${missing.join(', ')}`)
  }
  return lane
}

/** The model the app should talk to on this lane. */
export function laneModel(lane: Lane, fakeUrl: string, env: NodeJS.ProcessEnv = process.env) {
  if (lane === 'real') {
    return { url: env.E2E_REAL_BASE_URL!, key: env.E2E_REAL_API_KEY!, name: env.E2E_REAL_MODEL! }
  }
  return { url: fakeUrl, key: 'fake-key', name: 'fake-model' }
}

function stamp(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  const day = `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}`
  return `${day}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}-${randomBytes(2).toString('hex')}`
}

export const REPORTER = join(__dirname, 'reporter.ts')
export const PREPARE = join(__dirname, 'prepare.ts')

/** Playwright loads the config in the runner and again in every worker: the run id, out folder
 * and lane ride in the env so all of them agree. The lane is a Playwright project (`fake` or
 * `real`, chosen by `--project` or E2E_LANE); only the chosen one exists, so a bare run never
 * reaches the paid lane and the real project's own `@real` grep holds under any CLI `--grep`. */
export function defineE2EConfig(
  opts: E2EOptions,
  env: NodeJS.ProcessEnv = process.env,
  argv: string[] = process.argv,
): PlaywrightTestConfig {
  const lane = resolveLane(opts, env, argv)
  env.E2E_LANE = lane
  env.E2E_RUN_ID ||= stamp()
  const runId = env.E2E_RUN_ID
  const out = env.E2E_OUT || `.out/${runId}`
  const use: E2EUse = { ...opts, lane, runId, out }
  const workers = env.E2E_WORKERS ? Number(env.E2E_WORKERS) : (opts.workers ?? 2)
  return defineConfig({
    testDir: opts.testDir ?? './specs',
    retries: opts.retries ?? (env.CI ? 2 : 0),
    workers,
    timeout: (opts.timeoutS ?? 120) * 1000,
    outputDir: `${out}/artifacts`,
    forbidOnly: !!env.CI,
    globalSetup: opts.prepare ? PREPARE : undefined,
    reporter: [['list'], ['html', { open: 'never', outputFolder: `${out}/html` }], [REPORTER, use]],
    use: { trace: 'retain-on-failure', screenshot: 'only-on-failure', e2e: use } as any,
    projects: [{ name: lane, grep: lane === 'real' ? /@real/ : undefined }],
  })
}
