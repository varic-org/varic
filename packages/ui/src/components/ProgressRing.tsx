import { chakra } from '@chakra-ui/react'

export interface ProgressRingProps {
  /** 0–1; clamped. */
  value: number
  /** px. Default 14. */
  size?: number
  /** Stroke width, px. Default 2. */
  thickness?: number
  /** Semantic colour token or any CSS colour. Default accent.solid. */
  color?: string
  /** Track colour. Default border.default. */
  track?: string
  trackOpacity?: number
  /** Circle radius, px. Default: the stroke's outer edge meets the box. */
  radius?: number
  /** 0–1: a radial tick on the track, a cue that does not rely on colour. */
  notch?: number
  notchColor?: string
  /** A dashed track and no fill: a value that is not known yet. */
  dashed?: boolean
}

const paint = (c: string) => (/^(var\(|#|rgb|hsl|currentColor$|transparent$)/.test(c) ? c : `var(--chakra-colors-${c.replace(/\./g, '-')})`)

/** A circular meter filling clockwise from 12 o'clock. Decorative: the caller names the value. */
export function ProgressRing({ value, size = 14, thickness = 2, color = 'accent.solid', track = 'border.default', trackOpacity,
  radius, notch, notchColor = 'fg.muted', dashed = false }: ProgressRingProps) {
  const c = size / 2
  const r = radius ?? c - thickness / 2
  const len = 2 * Math.PI * r
  const v = Math.max(0, Math.min(1, value))
  const a = 2 * Math.PI * (notch ?? 0)
  const at = (d: number) => ({ x: c + d * Math.sin(a), y: c - d * Math.cos(a) })
  const [n0, n1] = [at(r - thickness / 2 - 1), at(c)]
  return (
    <chakra.svg width={`${size}px`} height={`${size}px`} viewBox={`0 0 ${size} ${size}`} aria-hidden="true" flexShrink={0}
      css={{ '& .ring-fill': { transition: 'stroke-dasharray 200ms ease-out' },
        '@media (prefers-reduced-motion: reduce)': { '& .ring-fill': { transition: 'none' } } }}>
      <circle cx={c} cy={c} r={r} fill="none" stroke={paint(dashed ? notchColor : track)} strokeOpacity={dashed ? undefined : trackOpacity} strokeWidth={thickness}
        strokeDasharray={dashed ? '2 2' : undefined} />
      {!dashed && v > 0 && (
        <circle className="ring-fill" cx={c} cy={c} r={r} fill="none" stroke={paint(color)} strokeWidth={thickness}
          strokeLinecap="round" strokeDasharray={`${len * v} ${len}`} transform={`rotate(-90 ${c} ${c})`} />
      )}
      {!dashed && notch != null && (
        <line x1={n0.x} y1={n0.y} x2={n1.x} y2={n1.y} stroke={paint(notchColor)} strokeWidth={1.5} />
      )}
    </chakra.svg>
  )
}
