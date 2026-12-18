// What setup is doing right now (R733), and when its model may change (R732) — decided away
// from React so the node runner executes the real code.
//
// The box posts a snapshot on every beat; this page gets it from the stream (`live_status`
// frames) or the status poll, whichever is newer, and ticks it on from when it arrived.
//
// React-free leaf with type-only imports (plus its sibling leaves).

import { REGISTRY, providerLabel } from '../../../providers/registry'
import { formatSeconds } from './setupCopy'
import { rowCount } from './setupAsks'
import type { ModelGate } from '../Onboarding/onboardingState'
import type { SetupLiveStatus, SetupModelBlock } from '../../../services/devtoolsService/setupTypes'
import type { ThreadState } from './setupThread'

export interface DockSegment {
  key: 'state' | 'command' | 'done' | 'failed' | 'questions' | 'elapsed' | 'left'
  text: string
  /** What goes before it: ' · ' unless it continues the one before (`, 1 failed`). */
  sep: string
  tone: 'default' | 'muted' | 'danger' | 'warning'
  mono?: boolean
  /** The whole text when `text` was cut. */
  title?: string
  /** It changes every second: hidden from assistive tech, which hears `liveAnnouncement`. */
  ticking?: boolean
}

const STATE_WORD: Record<string, string> = { working: 'Running', waiting_for_you: 'Waiting for your answer' }
const CUT = 40

export function stateWord(state?: string): string {
  return STATE_WORD[state ?? ''] ?? 'Running'
}

/** A snapshot the dock can draw: a run working or waiting on the person. */
export function showsLive(snap: SetupLiveStatus | null | undefined): snap is SetupLiveStatus {
  return Boolean(snap && (snap.state === 'working' || snap.state === 'waiting_for_you'))
}

/** The newer of two snapshots (by the server's `at`), or null when neither says anything. */
export function newerLive(a: SetupLiveStatus | null | undefined, b: SetupLiveStatus | null | undefined): SetupLiveStatus | null {
  const ok = (s: SetupLiveStatus | null | undefined) => (s && s.at ? s : null)
  const x = ok(a), y = ok(b)
  if (!x || !y) return x ?? y
  return (y.at ?? 0) > (x.at ?? 0) ? y : x
}

/** The snapshot as it stands `now`, ticked on from `receivedAt`. Time waiting on the person is
 *  not working time, so only a working run spends its budget. */
export function liveNow(snap: SetupLiveStatus, receivedAt: number, now: number): SetupLiveStatus {
  const d = Math.max(0, Math.floor((now - receivedAt) / 1000))
  const working = snap.state === 'working'
  return {
    ...snap,
    elapsed_s: (snap.elapsed_s ?? 0) + d,
    command_s: snap.command ? (snap.command_s ?? 0) + d : snap.command_s,
    left_s: snap.left_s == null ? snap.left_s : working ? Math.max(0, snap.left_s - d) : snap.left_s,
  }
}

/** `{state} · {command} · {done} done[, {failed} failed] · [{n} questions open] · {elapsed} · {left} left` */
export function dockSegments(snap: SetupLiveStatus): DockSegment[] {
  const seg = (key: DockSegment['key'], text: string, more: Partial<DockSegment> = {}): DockSegment =>
    ({ key, text, sep: '\u00a0· ', tone: 'muted', ...more })
  const out = [seg('state', stateWord(snap.state), { tone: 'default' })]
  const command = snap.command ?? ''
  if (command) {
    const cut = command.length > CUT ? `${command.slice(0, CUT - 1)}…` : command
    out.push(seg('command', cut, { tone: 'default', mono: true, ...(cut !== command ? { title: command } : {}) }))
  } else if (snap.state === 'working') {
    out.push(seg('command', 'Thinking', { tone: 'default' }))
  }
  out.push(seg('done', `${snap.done ?? 0} done`))
  if (snap.failed) out.push(seg('failed', `${snap.failed} failed`, { sep: ',\u00a0', tone: 'danger' }))
  const n = snap.questions ?? 0
  if (n) out.push(seg('questions', `${n} question${n === 1 ? '' : 's'} open`))
  out.push(seg('elapsed', formatSeconds(snap.elapsed_s ?? 0), { ticking: true }))
  if (snap.left_s != null) {
    out.push(seg('left', snap.left_s <= 0 ? 'Out of time' : `${formatSeconds(snap.left_s)} left`,
      { ticking: true, tone: snap.left_s < 120 ? 'warning' : 'muted' }))
  }
  return out
}

/** What the status region announces: on a state change, a new step or a new question. */
export function liveAnnouncement(snap: SetupLiveStatus): string {
  const step = snap.command ? ` Step ${(snap.done ?? 0) + (snap.failed ?? 0) + 1}: ${snap.command}.` : ''
  const n = snap.questions ?? 0
  return `${stateWord(snap.state)}.${step}${n ? ` ${n} question${n === 1 ? '' : 's'} open.` : ''}`
}

/** The server answered a status question itself: the question stops being pending and the
 *  reply follows it. The run's phase is not touched — nothing about it changed. */
export function repliedThread(thread: ThreadState, reply: string): ThreadState {
  const messages = thread.messages.map(m => (m.pending ? { ...m, pending: false, status: true } : m))
  return { ...thread, messages: [...messages, { kind: 'said', text: reply, at: rowCount(thread), status: true }] }
}

// ── The setup model (R732) ─────────────────────────────────────────────────────────────

/** Changed only when no run is going: not while it works, waits on an answer or stops. A turn
 *  that ended (`done`, session open) takes it for the next run. */
export function modelLocked({ live, state, stopping }: { live: boolean; state: string; stopping: boolean }): boolean {
  if (stopping) return true
  return live && state !== 'done'
}

export const MODEL_LOCKED = 'Can’t change the model while setup is running. Stop it to switch.'
export const NEXT_RUN = 'Applies to the next run.'
export const MODEL_HINT = 'Setup is a long, multi-step job; more capable models finish it more reliably.'

/** What blocks setup is the shown model's credential; with none shown (no AI, nothing picked),
 *  the project's own gate. */
export function setupModelGate(block: Pick<SetupModelBlock, 'picked' | 'missing'> | undefined, projectGate: ModelGate | null): ModelGate | null {
  if (!block?.picked) return projectGate
  return block.missing ? { title: '', line: block.missing, server: false } : null
}

export function modelAnnounce(name: string, nextRun: boolean): string {
  return `Setup will use ${name}${nextRun ? ' from the next run' : ''}.`
}

/** The server's sentence for a refused change, else ours. */
export function modelFailed(name: string, why = ''): string {
  const failed = why || 'Couldn’t change setup’s model.'
  return name ? `${failed} It still uses ${name}.` : failed
}

/** The providers setup cannot run on here, blocked by name: the picker's gateway rows and
 *  "Use a model ID…" then offer only what the server takes. */
export function notRunnable(runnable: string[]): Record<string, { label: string; blocked: string }> {
  return Object.fromEntries(REGISTRY.filter(p => !runnable.includes(p.id))
    .map(p => [p.id, { label: '', blocked: `Setup can’t run on ${providerLabel(p.id)} here.` }]))
}

/** A save in flight shows its pick while the server still says what it replaced; past that the
 *  server's answer wins -- this tab's save landing, or another tab's pick. */
export function shownModel(mine: { to: string; from: string } | null, picked: string): string {
  return mine && picked === mine.from ? mine.to : picked
}
