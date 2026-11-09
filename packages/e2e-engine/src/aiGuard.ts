/** Reading what the model wrote, and the checks a spec it wrote must pass before it is run:
 * the AI may write and repair tests, never weaken one to make it pass. */

export interface SpecFile {
  name: string
  body: string
}

/** Every ```ts block that names `file=<name>.spec.ts` on its info line; a model that forgets
 * the name still counts when the block is a spec (imports e2e-engine): it is `spec-<n>.spec.ts`. */
export function extractFiles(text: string): SpecFile[] {
  const out: SpecFile[] = []
  for (const m of text.matchAll(/```(?:ts|typescript)([^\n]*)\n([\s\S]*?)```/g)) {
    const named = /\bfile=([^\s`]+)/.exec(m[1])?.[1]
    const body = m[2].replace(/\s+$/, '') + '\n'
    if (named) out.push({ name: named, body })
    else if (/from\s+['"]e2e-engine['"]/.test(body)) out.push({ name: `spec-${out.length + 1}.spec.ts`, body })
  }
  return out
}

export type Verdict = 'stale' | 'bug' | 'unsure'

/** `VERDICT: stale|bug|unsure` and `REASON: …`; anything unreadable is `unsure`. */
export function extractVerdict(text: string): { verdict: Verdict; reason: string } {
  const v = /VERDICT:\s*\**\s*(stale|bug|unsure)/i.exec(text)?.[1]?.toLowerCase() as Verdict | undefined
  const reason = /REASON:\s*\**\s*(.+)/i.exec(text)?.[1]?.trim() ?? ''
  return { verdict: v ?? 'unsure', reason: reason || (v ? '' : 'the model gave no verdict') }
}

/** A file name the writer may create: a new `.spec.ts` straight in the specs folder. */
export function safeSpecName(name: string): string | undefined {
  const base = name.split(/[\\/]/).pop() ?? ''
  const slug = base.replace(/\.spec\.ts$/, '').toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-+|-+$/g, '')
  return slug ? `ai-${slug.replace(/^ai-/, '')}.spec.ts` : undefined
}

const BANNED: [RegExp, string][] = [
  [/\.(skip|only|fixme|fail)\s*\(/, 'skips, focuses or expects failure (.skip/.only/.fixme/.fail)'],
  [/waitForTimeout\s*\(/, 'sleeps (waitForTimeout) instead of waiting for something'],
  [/\.locator\s*\(|\$\$?\s*\(/, 'selects by CSS/XPath (.locator / $) instead of role, label or text'],
  [/\bcatch\b/, 'catches errors (a caught error can hide a failure)'],
]

/** Why this spec may not be run, or [] when it may. */
export function specProblems(body: string): string[] {
  const out: string[] = []
  if (!/from\s+['"]e2e-engine['"]/.test(body)) out.push(`does not import test/expect from 'e2e-engine'`)
  if (!/type:\s*['"]case['"]/.test(body)) out.push(`names no written case (annotation: { type: 'case', description: '<ID>' })`)
  if (expectCount(body) === 0) out.push('checks nothing (no expect)')
  for (const [re, why] of BANNED) if (re.test(body)) out.push(why)
  return out
}

/** How many checks a spec makes: `expect(` calls, `expect.poll` included. */
export function expectCount(body: string): number {
  return (body.match(/\bexpect(?:\.poll)?\s*\(/g) ?? []).length
}

function literals(body: string): Set<string> {
  const out = new Set<string>()
  for (const m of body.matchAll(/(['"`])((?:\\.|(?!\1)[^\\\n])+)\1/g)) out.add(m[2])
  for (const m of body.matchAll(/\/((?:\\.|[^/\n\\])+)\/[gimsuy]*/g)) out.add(m[1])
  return out
}

/** The lines a diff adds, as one text. */
export function addedText(diff: string): string {
  return diff
    .split('\n')
    .filter((l) => l.startsWith('+') && !l.startsWith('+++'))
    .map((l) => l.slice(1))
    .join('\n')
}

/** Text a repaired spec now expects that neither the old spec nor the PR's added lines contain:
 * the fixer may follow a change the PR made, never invent what "right" looks like. */
export function inventedText(oldBody: string, newBody: string, diff: string): string[] {
  const before = literals(oldBody)
  const added = addedText(diff)
  return [...literals(newBody)].filter((s) => !before.has(s) && s.length >= 3 && !added.includes(s.replace(/\\(.)/g, '$1')))
}
