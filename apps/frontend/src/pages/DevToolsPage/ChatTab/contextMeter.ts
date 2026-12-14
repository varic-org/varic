import type { ChatContext, ContextAction } from '../../../services/devtoolsService/chatTypes'

export type RingState = 'hidden' | 'normal' | 'near' | 'pending' | 'unknown' | 'full'

const trim = (s: string) => s.replace(/\.?0+$/, '')

/** 950 · 8.4k · 108k · 1.05M */
export function fmtK(n: number): string {
  if (n < 1000) return `${Math.round(n)}`
  if (n < 10_000) return `${trim((n / 1000).toFixed(1))}k`
  if (Math.round(n / 1000) < 1000) return `${Math.round(n / 1000)}k`
  return `${trim((n / 1_000_000).toFixed(2))}M`
}

export function ringState(ctx: ChatContext | null | undefined, action: ContextAction = 'none'): RingState {
  if (!ctx) return 'hidden'
  if (ctx.compressed_pending) return 'pending'
  if (!ctx.used) return 'hidden'
  if (action === 'compress') return 'full'
  if (!ctx.window) return 'unknown'
  return ctx.used >= 0.8 * ctx.threshold ? 'near' : 'normal'
}

export const ringPct = (ctx: ChatContext) => (ctx.window ? Math.round(Math.min(1, ctx.used / ctx.window) * 100) : 0)

/** The trigger's visible label; '' for none. */
export function ringLabel(ctx: ChatContext, state: RingState): string {
  if (state === 'full') return 'Full'
  if (state === 'unknown') return fmtK(ctx.used)
  if (state === 'normal' || state === 'near') return `${ringPct(ctx)}%`
  return ''
}

export function ringAriaLabel(ctx: ChatContext, state: RingState): string {
  const of = `${fmtK(ctx.used)} of ${fmtK(ctx.window ?? 0)}`
  if (state === 'pending') return 'Context compressed, updates after next reply'
  if (state === 'unknown') return `${fmtK(ctx.used)} context used, window unknown`
  if (state === 'full') return `Context full, ${ctx.window ? of : `${fmtK(ctx.used)} used`}, compresses when you send`
  const minimal = ctx.compress_block === 'minimal' && ctx.used >= ctx.threshold
  const tail = state !== 'near' ? '' : minimal ? ', already as small as it can be on this model' : ', compresses soon'
  return `Context ${ringPct(ctx)}% used, ${of}${tail}`
}

/** Why Compress now cannot run; '' when it can. */
export function compressBlock(ctx: ChatContext, streaming: boolean): string {
  if (streaming) return 'Wait for the reply to finish'
  if (ctx.compressed_pending) return 'Already compressed'
  if (!ctx.can_compress) return ctx.compress_block === 'minimal' ? 'Already as small as it can be on this model' : 'Too short to compress'
  return ''
}

/** The popover's warning line for a near or full ring; '' for none. */
export function stateLine(ctx: ChatContext, state: RingState): string {
  if (state !== 'near' && state !== 'full') return ''
  if (ctx.compress_block === 'minimal' && ctx.used >= ctx.threshold) {
    return 'This model’s window is nearly filled by the chat’s instructions — a larger model gives more room'
  }
  return state === 'near' ? 'Compresses soon' : 'Compresses when you send'
}

const COMPRESS_FAILED = 'Couldn’t compress. Try again.'

/** The server's own sentence for a refused compress when it is a plain one, else the generic line. */
export function compressRefusal(detail: unknown): string {
  return typeof detail === 'string' && detail.trim() && detail.length <= 120 && !/token|[{}<]/i.test(detail) ? detail.trim() : COMPRESS_FAILED
}

interface Side { name: string; window: number | null }
const side = (s: Side) => (s.window ? `${s.name} (${fmtK(s.window)})` : s.name)

/** The one line under the mode row once the picker moves off the conversation's model. */
export function preSendNote(action: ContextAction | null, from: Side, to: Side): { tone: 'warning' | 'muted'; text: string } | null {
  if (action === 'compress') return { tone: 'warning', text: `${side(from)} → ${side(to)}: this chat will be compressed when you send` }
  if (action === 'restore') return { tone: 'muted', text: 'Full history will be restored on next send' }
  return null
}
