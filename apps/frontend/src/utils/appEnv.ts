// Per-project app-env parsing + the reserved-key hint set.
//
// RESERVED_ENV MIRRORS the backend reserved set in
// services/backend/devtools/cage/scrubbed_env.py — the `control` whitelist names
// (PATH/HOME/NODE_ENV/PORT/CI/HTTP_PROXY/… + the NPM_CONFIG_/PLAYWRIGHT_ pointers)
// plus FORBIDDEN_KEYS (varic's own secrets) — keep in sync. This is only a UX HINT:
// the backend cage merges the user layer UNDER control and strips these regardless,
// so a reserved var can never clobber a control var or reintroduce a secret. Architect
// to decide if this should be API-served instead of a hand-mirrored constant.
export const RESERVED_ENV = {
  exact: [
    'PATH', 'HOME', 'TMPDIR', 'LANG', 'LC_ALL', 'NODE_ENV', 'BROWSER', 'PORT', 'CI',
    'VARIC_UX_PREVIEW', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'ESBUILD_BINARY_PATH',
    'COREPACK_HOME', 'ANTHROPIC_API_KEY', 'VARIC_GIT_TOKEN', 'CREDENTIAL_ENCRYPTION_KEY',
    'CELERY_BROKER_URL', 'DJANGO_SECRET_KEY', 'REDIS_PASSWORD', 'POSTGRES_DB',
    'POSTGRES_USER', 'POSTGRES_PASSWORD', 'POSTGRES_HOST', 'POSTGRES_PORT',
  ],
  prefixes: ['PLAYWRIGHT_', 'NPM_CONFIG_', 'VARIC_'],
}

export function isReservedKey(name: string): boolean {
  return RESERVED_ENV.exact.includes(name) || RESERVED_ENV.prefixes.some(p => name.startsWith(p))
}

export const ENV_NAME_RE = /^[A-Za-z_][A-Za-z0-9_]*$/

export type ParsedEnv = {
  env: Record<string, string>
  reserved: string[]
  error: string | null
}

// Parse .env-style text. Blank lines and #-comments are ignored. The FIRST offending
// line sets `error` and parsing stops. `reserved` collects the matched reserved names
// (still parsed into `env` — the caller drops them before saving via toSaveEnv).
export function parseEnv(text: string): ParsedEnv {
  const env: Record<string, string> = {}
  const reserved: string[] = []
  const lines = text.split('\n')

  for (let n = 1; n <= lines.length; n++) {
    const trimmed = lines[n - 1].trim()
    if (trimmed === '' || trimmed.startsWith('#')) continue

    const eq = trimmed.indexOf('=')
    if (eq === -1) {
      return { env, reserved, error: `Line ${n} isn't NAME=value — every line needs an "=" (or start it with # to comment it out).` }
    }

    const key = trimmed.slice(0, eq).trim()
    if (key === '') {
      return { env, reserved, error: 'A line is missing its name before the "=".' }
    }
    if (!ENV_NAME_RE.test(key)) {
      return { env, reserved, error: `"${key}" isn't a valid name — use letters, numbers and underscores, and don't start with a number.` }
    }

    env[key] = trimmed.slice(eq + 1)
    if (isReservedKey(key) && !reserved.includes(key)) reserved.push(key)
  }

  return { env, reserved, error: null }
}

// The set actually sent on Save: reserved keys are dropped (the backend strips them at
// boot anyway; dropping here keeps the stored key list honest — it never lists a name
// that would never be applied).
export function toSaveEnv(parsed: ParsedEnv): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(parsed.env)) {
    if (!isReservedKey(k)) out[k] = v
  }
  return out
}
