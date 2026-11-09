// Test server's decision layer: how a run's rows read, what the verdict says, and whether
// Save may fire. A REACT-FREE LEAF with type-only imports, so node --test runs the real code
// (test/endpoint_checks.test.mjs). Copy is the spec's (10-spec §7) unless marked new.
//
// The SAVE RULE IS THE SERVER'S: `blocking` and `warnings` come from `checks.rollup`, and this
// file only words them. `bucket()` sorts live rows before the roll-up exists, by the same rule.

import type { CheckRecord, CheckRow, CheckRun, CheckWarningKind } from '../../../services/endpointTypes'

export type ChipTone = 'success' | 'danger' | 'warning' | 'neutral'
export type VerdictTone = 'ok' | 'warn' | 'bad' | 'neutral'
export type Bucket = 'block' | 'warn' | 'info' | 'ok'

export const CONNECTION = ['reachable', 'key_accepted', 'model_available', 'wire']
/** Required checks that must positively pass (E3): `checks.engine.MUST_PASS`. */
export const MUST_PASS = ['tool_call', 'agent_path']
export const TIME_RAN_OUT = 'Time ran out'

export const LONG_WAIT =
  'Usually a minute or two. A large model on a laptop can take up to 20 minutes the first ' +
  'time while it loads.'
export const NO_PROBLEMS = 'No problems so far.'
export const STOP_LABEL = 'Stop test'
export const STOPPING_LABEL = 'Stopping…'
/** A run nothing has picked up for a minute: the worker is down or busy (F7). */
export const NOT_PICKED_UP =
  'Nothing has picked up the test yet — the part of Varic that runs tests may be down or busy. ' +
  'Stop it and try again in a minute.'
export const QUEUED_WARN_S = 60

/** The line under the progress bar: the check in hand, or why nothing is. */
export function currentLine(run: CheckRun, current: string | undefined): string {
  if (run.state === 'queued') return run.queued_s >= QUEUED_WARN_S ? NOT_PICKED_UP : 'Starting…'
  if (run.note) return run.note  // "Your server is loading the model…" (E2)
  return current ? `${current}…` : 'Finishing…'
}
export const intro = (total: number) =>
  `Runs ${total} checks on the model above — what chat, agents and workflows need from it.`

const STATUS_LABEL: Record<CheckRow['status'], string> = {
  passed: 'Passed', failed: 'Failed', unsupported: 'Unsupported', inconclusive: 'Inconclusive',
  skipped: 'Skipped',
}

const partial = (row: CheckRow) => row.total !== null && row.passed !== null && row.passed < row.total

/** The chip: label (with "n/3" where multi-case) and tone. Unsupported is amber (Ashwani,
 *  2026-10-18); a failed optional check never warns, so it is neutral. */
export function chip(row: CheckRow): { label: string; tone: ChipTone } {
  const cases = row.total ? ` · ${row.passed ?? 0}/${row.total}` : ''
  const label = STATUS_LABEL[row.status] + (row.status === 'passed' || row.status === 'failed' ? cases : '')
  if (row.status === 'passed') return { label, tone: partial(row) ? 'warning' : 'success' }
  if (row.status === 'failed') {
    const tone = row.tier === 'required' ? 'danger' : row.tier === 'recommended' ? 'warning' : 'neutral'
    return { label, tone }
  }
  if (row.status === 'unsupported' || row.status === 'inconclusive') return { label, tone: 'warning' }
  return { label, tone: 'neutral' }
}

/** Which section a finished row belongs in. The server's `_warning` rule, for live rows. */
export function bucket(row: CheckRow): Bucket {
  if (row.tier === 'optional') return row.status === 'passed' ? 'ok' : 'info'
  if (row.status === 'failed' && row.tier === 'required') return 'block'
  if (row.tier === 'required' && row.status === 'unsupported') return 'block'
  if (row.status === 'skipped' && row.reason === TIME_RAN_OUT) return row.tier === 'required' ? 'block' : 'warn'
  if (row.status === 'skipped') return 'info'
  if (row.status === 'inconclusive') return row.tier === 'required' && MUST_PASS.includes(row.id) ? 'block' : 'warn'
  if (row.status === 'failed') return 'warn'
  if (row.status === 'passed') return partial(row) ? 'warn' : 'ok'
  return 'info'
}

/** Rows merged by id, the newest seq winning, in seq order: idempotent, so a reconnect that
 *  re-reads a page, or a poll racing the stream, changes nothing. */
export function mergeRows(prev: CheckRow[], page: CheckRow[]): CheckRow[] {
  const byId = new Map(prev.map(r => [r.id, r]))
  for (const row of page) {
    const had = byId.get(row.id)
    if (!had || row.seq >= had.seq) byId.set(row.id, row)
  }
  return [...byId.values()].sort((a, b) => a.seq - b.seq)
}

export const lastSeq = (rows: CheckRow[]) => rows.reduce((n, r) => Math.max(n, r.seq), 0)

/** A run page merged onto what the panel already holds: rows by seq, the rest replaced. */
export function mergeRun(prev: CheckRun | null, page: CheckRun): CheckRun {
  return { ...page, rows: mergeRows(prev?.rows ?? [], page.rows) }
}

export const isActive = (run: CheckRun | null) => !!run && (run.state === 'queued' || run.state === 'running')

/** Save (Use this server / Create) fires only on a finished run nothing blocks. */
export function canSave(run: CheckRun | null): boolean {
  return !!run && run.state === 'done' && (run.verdict === 'ready' || run.verdict === 'ready_with_warnings')
}

/** The line over a test of one listed model on the saved connection (My model). */
export function storedTestLine(run: CheckRun | null, model: string, total: number): string {
  if (isActive(run)) return `Testing ${model} — checking ${Math.min((run?.rows.length ?? 0) + 1, total)} of ${total}…`
  return `Tested ${model}`
}

/** The Test button's words for where the run is. */
export function testLabel(run: CheckRun | null, total: number, staleFor = ''): string {
  if (isActive(run)) return `Checking ${Math.min((run?.rows.length ?? 0) + 1, total)} of ${total}…`
  if (staleFor) return `Test again for ${staleFor}`
  return run ? 'Test again' : 'Test server'
}

/** The failing connection row, when the run never got a working connection: the panel
 *  shows that one row and a sentence instead of a grid of skips. */
export function connectionFailure(run: CheckRun): CheckRow | null {
  return run.rows.find(r => CONNECTION.includes(r.id) && r.status === 'failed') ?? null
}

const title = (run: CheckRun, id: string) => run.rows.find(r => r.id === id)?.title ?? id

/** One sentence per cause (spec §7). Clock skips fold into one. */
export function warningSentences(run: CheckRun): string[] {
  const out: string[] = []
  // Counted off the rows, so it says exactly how many read Skipped for the clock (the
  // required ones among them block, and say so in the verdict).
  const skipped = run.rows.filter(r => r.status === 'skipped' && r.reason === TIME_RAN_OUT
    && r.tier !== 'required').length
  const said: Record<CheckWarningKind, (id: string) => string> = {
    unconfirmed: id =>
      `${title(run, id)} couldn't be confirmed — your server didn't answer in time. It may still work.`,
    partial: id => {
      const row = run.rows.find(r => r.id === id)
      return `${title(run, id)}: got ${row?.passed ?? 0} of ${row?.total ?? 3} right, so it may sometimes pick wrong.`
    },
    recommended: id => {
      const reason = run.rows.find(r => r.id === id)?.reason
      return reason ? `${title(run, id)}: ${reason}` : `${title(run, id)} did not pass.`
    },
    time_ran_out: () => `Time ran out before ${skipped} checks; they're marked Skipped.`,
  }
  for (const w of run.warnings) {
    const line = said[w.kind]?.(w.id)
    if (line && !out.includes(line)) out.push(line)
  }
  return out
}

export interface VerdictView {
  tone: VerdictTone
  title: string
  body: string
  /** Rows the Not-ready body names, in order — the panel makes each a jump link. */
  names: { id: string; title: string }[]
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

/** The verdict box for a finished run (null while it runs). */
export function verdictOf(run: CheckRun, total: number): VerdictView | null {
  if (isActive(run)) return null
  if (run.state === 'failed') {
    return { tone: 'neutral', title: 'Not finished.', body: run.error || 'The test did not finish. Test again.', names: [] }
  }
  if (run.verdict === 'stopped' || run.state === 'cancelled') {
    const ran = run.rows.filter(r => !(r.status === 'skipped' && r.reason === 'Stopped')).length
    return {
      tone: 'neutral',
      title: 'Stopped.',
      body: `${ran} of ${total} checks ran before you stopped the test. Test again to finish — you can save once it does.`,
      names: [],
    }
  }
  const failed = connectionFailure(run)
  if (failed) return { tone: 'bad', title: 'Not ready.', body: failed.reason, names: [] }
  if (run.verdict === 'not_ready') {
    const named = (ids: string[]) => ids.map(id => ({ id, title: title(run, id) }))
    const failed = named(run.blocking.filter(id => !run.unfinished.includes(id) && !run.unconfirmed.includes(id)))
    const unfinished = named(run.unfinished)
    const unconfirmed = named(run.unconfirmed)
    const late = [
      unconfirmed.length
        ? `Varic couldn’t confirm ${unconfirmed.map(n => n.title).join(', ')} — your server didn’t answer in time.`
        : '',
      unfinished.length ? `Time ran out before ${unfinished.map(n => n.title).join(', ')}.` : '',
    ].filter(Boolean).join(' ') + (unconfirmed.length || unfinished.length
      ? ' Test again — the model is loaded now, so the second run is usually faster.' : '')
    if (!failed.length) return { tone: 'bad', title: 'Couldn’t confirm.', body: late, names: [] }
    return {
      tone: 'bad',
      title: 'Not ready.',
      body: `${run.tested_model} failed ${plural(failed.length, 'check')} Varic needs: ` +
        `${failed.map(n => n.title).join(', ')}. Pick another model or change your server's ` +
        'settings, then test again.' + (late ? ` ${late}` : ''),
      names: failed,
    }
  }
  const warnings = warningSentences(run)
  if (warnings.length) {
    return { tone: 'warn', title: `Ready, with ${plural(warnings.length, 'warning')}.`, body: `You can save. ${warnings[0]}`, names: [] }
  }
  return { tone: 'ok', title: 'Ready.', body: 'This model passed everything Varic needs.', names: [] }
}

/** "Tested qwen3:8b on localhost:11434 · 1 min 12 s" — or, while running, "Testing …". The
 *  empty-model variant says which model was picked and why (spec §4). */
export function metaLine(run: CheckRun, host: string, seconds: number | null): string {
  const model = run.tested_model
  if (!model) return ''
  if (run.verdict === 'stopped' || run.state === 'cancelled') {
    return `Stopped after ${duration(seconds ?? 0)} — ${model} on ${host}`
  }
  const verb = isActive(run) ? 'Testing' : 'Tested'
  if (!run.requested_model) {
    return `${verb} ${model} — the first model your server lists. Pick another above to test it instead.`
  }
  const took = seconds === null || isActive(run) ? '' : ` · ${duration(seconds)}`
  return `${verb} ${model} on ${host}${took}`
}

export function duration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`
}

export const elapsed = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`

/** The footer that answers "did that spend anything with a vendor?" — now with a count. */
export function provenance(run: CheckRun): string {
  return `Everything stayed on your server — Varic sent it ${run.requests} test requests. ` +
    'Nothing went to a vendor.'
}

/** Rows by section for Variant D: problems first, then everything, by tier. A finished run
 *  is sorted by the SERVER's roll-up (`blocking`, `warnings`); only live rows, before there
 *  is one, are sorted here by the same rule (`bucket`). */
export function sections(run: CheckRun) {
  const { rows } = run
  const passed = rows.filter(r => r.status === 'passed').length
  if (!isActive(run) && run.verdict) {
    const warned = new Set(run.warnings.map(w => w.id))
    return {
      block: rows.filter(r => run.blocking.includes(r.id)),
      warn: rows.filter(r => warned.has(r.id) && !run.blocking.includes(r.id)),
      passed,
    }
  }
  const done = rows.filter(r => r.status !== 'skipped' || r.reason === TIME_RAN_OUT)
  return {
    block: done.filter(r => bucket(r) === 'block'),
    warn: done.filter(r => bucket(r) === 'warn'),
    passed,
  }
}

/** The listed models a person can pick to test: chat models only. */
export const chatModels = (run: CheckRun | null) =>
  run ? run.models.filter(m => !run.embedding_models.includes(m)) : []

/** The model the form names now, when the results are for another one ('' when they are
 *  current). Blank-then-picked is the same model: the run tested the first listed one. */
export function staleFor(run: CheckRun | null, testedModel: string | undefined, chosen: string): string {
  if (!run || isActive(run)) return ''
  const was = (testedModel ?? '').trim()
  const now = chosen.trim()
  if (now === was || (!was && now === run.tested_model)) return ''
  return now || 'the first model your server lists'
}

/** One model's stored Test server result, as My model's list shows it (D2). No record
 *  at all is "Not tested" for every model (E1). */
export function modelChip(
  checks: CheckRecord | Record<string, never>, id: string,
): { label: string; tone: ChipTone; usable: boolean } {
  const models = (checks as Partial<CheckRecord>).models as Record<string, { verdict?: string }> | undefined
  const verdict = models && typeof models === 'object' ? models[id]?.verdict : undefined
  if (verdict === 'ready') return { label: 'Ready', tone: 'success', usable: true }
  if (verdict === 'ready_with_warnings') return { label: 'Ready, with warnings', tone: 'warning', usable: true }
  if (verdict === 'not_ready') return { label: 'Not ready', tone: 'danger', usable: false }
  return { label: 'Not tested', tone: 'neutral', usable: false }
}

/** A listed model's chip once a test of it ENDED here: what that run found, not the result it
 *  replaces -- a server that could not be reached never reads as its older pass. A stopped run
 *  says nothing new. */
export function afterRun(run: CheckRun, stored: ReturnType<typeof modelChip>): ReturnType<typeof modelChip> {
  if (run.state === 'cancelled' || run.verdict === 'stopped') return stored
  if (run.state === 'failed' || connectionFailure(run)) return { label: 'Couldn’t reach it', tone: 'danger', usable: false }
  if (run.verdict === 'not_ready') return { label: 'Not ready', tone: 'danger', usable: false }
  return stored
}

/** What to do with a run id that arrives after its start was sent: follow it, follow it and
 *  stop it (Stop was pressed while the start was in flight), or drop it — cancel it on the
 *  server, unseen — because Cancel, a close, an edit or a newer start came first. */
export type Landing = 'follow' | 'stop' | 'drop'

export function startGate() {
  let gen = 0
  let stopAsked = false
  return {
    begin: () => { stopAsked = false; return ++gen },
    drop: () => { gen++ },
    stop: () => { stopAsked = true },
    current: (token: number) => token === gen,
    land: (token: number): Landing => (token !== gen ? 'drop' : stopAsked ? 'stop' : 'follow'),
  }
}
