/** Credential-looking env vars and how their values are kept out of anything that leaves the
 * process (events, results, summaries, AI prompts). */

export const SECRET_NAME = /KEY|TOKEN|SECRET|PASSWORD|^E2E_REAL_/i
export const REDACTED = '«redacted»'
export const ERROR_CAP = 4096

function secretValues(env: NodeJS.ProcessEnv): string[] {
  return Object.entries(env)
    .filter(([k, v]) => SECRET_NAME.test(k) && v && v.length >= 4 && v !== 'fake-key')
    .map(([, v]) => v!)
    .sort((a, b) => b.length - a.length)
}

/** `text` with every credential-looking env var's value replaced by «redacted». */
export function redact(text: string, env: NodeJS.ProcessEnv = process.env): string {
  for (const v of secretValues(env)) text = text.split(v).join(REDACTED)
  return text
}

/** Every string inside `value`, redacted (a copy). */
export function redactDeep<T>(value: T, env: NodeJS.ProcessEnv = process.env): T {
  if (typeof value === 'string') return redact(value, env) as T
  if (Array.isArray(value)) return value.map((v) => redactDeep(v, env)) as T
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, redactDeep(v, env)])) as T
  }
  return value
}

/** Error text for a document: capped at 4 kB (the full text stays in the artifacts). */
export function capError(text: string): string {
  return text.length > ERROR_CAP ? text.slice(0, ERROR_CAP) + `\n… (${text.length - ERROR_CAP} more chars in the artifacts)` : text
}
