import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { basename, dirname, join, resolve } from 'node:path'

/** The written cases: `id,title,priority[,status]` CSV rows; status=retired rows are left out. */

export type CaseRow = Record<string, string>

export class CatalogError extends Error {}

const REQUIRED = ['id', 'title', 'priority']

export function parseCsv(text: string): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  let cell = ''
  let quoted = false
  for (let i = 0; i < text.length; i++) {
    const c = text[i]
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') cell += text[i++]
      else if (c === '"') quoted = false
      else cell += c
    } else if (c === '"') quoted = true
    else if (c === ',') {
      row.push(cell)
      cell = ''
    } else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++
      row.push(cell)
      rows.push(row)
      row = []
      cell = ''
    } else cell += c
  }
  if (cell || row.length) rows.push([...row, cell])
  return rows.filter((r) => r.some((x) => x.trim()))
}

export function csvLine(cells: unknown[]): string {
  return cells
    .map((v) => {
      const s = String(v ?? '')
      return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
    })
    .join(',')
}

/** Files matching `pattern` (only the last segment may hold `*` / `?`), sorted. */
export function globFiles(pattern: string, root: string): string[] {
  const full = resolve(root, pattern)
  const dir = dirname(full)
  if (!existsSync(dir)) return []
  const re = new RegExp(`^${basename(full).replace(/[.+^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*').replace(/\?/g, '.')}$`)
  return readdirSync(dir)
    .filter((f) => re.test(f))
    .sort()
    .map((f) => join(dir, f))
}

export function loadCatalog(pattern: string | undefined, root: string): Map<string, CaseRow> {
  const rows = new Map<string, CaseRow>()
  if (!pattern) return rows
  for (const path of globFiles(pattern, root)) {
    const [head, ...body] = parseCsv(readFileSync(path, 'utf8'))
    const cols = (head ?? []).map((h) => h.trim())
    const missing = REQUIRED.filter((c) => !cols.includes(c))
    if (missing.length) throw new CatalogError(`${path}: missing column(s) ${missing.join(', ')}`)
    for (const cells of body) {
      const row: CaseRow = Object.fromEntries(cols.map((c, i) => [c, (cells[i] ?? '').trim()]))
      if (!row.id || row.status?.toLowerCase() === 'retired') continue
      rows.set(row.id, row)
    }
  }
  return rows
}
