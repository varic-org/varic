import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

/**
 * PersonaMark — the face of one agent.
 *
 * The product has a cast (sherlock maps, codezilla writes, bughunter breaks…) and
 * every surface that names one used to render it as bare lowercase text. A mark
 * makes the crew legible at a glance and gives the UI its one piece of character.
 *
 * Deliberately NOT palette-aware: a persona's colour is its identity, so it stays
 * put when the appearance palette changes — the same way a person's avatar does.
 * Contrast is safe in both modes because every glyph is white on a mid-tone disc.
 *
 * Restraint is the whole design: marks appear where a persona is actually named
 * (the harness crew, a run's author, an empty state). They are not decoration for
 * dense rows.
 */
export const PERSONAS = [
  'sherlock',
  'codezilla',
  'bughunter',
  'architect',
  'auditor',
  'designer',
  'bossbaby',
] as const

export type PersonaName = (typeof PERSONAS)[number]

interface PersonaArt {
  /** [from, to] of the disc gradient. */
  gradient: [string, string]
  /** One-line reminder of what this persona is for — used as the default title. */
  role: string
  glyph: JSX.Element
}

const STROKE = {
  fill: 'none',
  stroke: '#fff',
  strokeWidth: 2,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
}

const ART: Record<PersonaName, PersonaArt> = {
  // A magnifier: sherlock looks before anyone touches anything.
  sherlock: {
    gradient: ['#6E62E5', '#4E43C8'],
    role: 'Maps the codebase before work starts',
    glyph: (
      <>
        <circle cx="11" cy="11" r="3.6" {...STROKE} strokeWidth={1.9} />
        <path d="m13.9 13.9 3.4 3.4" {...STROKE} />
      </>
    ),
  },
  // Code brackets: the implementer.
  codezilla: {
    gradient: ['#2BB48A', '#188A66'],
    role: 'Writes the change',
    glyph: <path d="M9.6 8 6 12l3.6 4M14.4 8 18 12l-3.6 4" {...STROKE} />,
  },
  // A bug, drawn as one: body, antennae, three pairs of legs. An earlier version
  // used a circle with radiating ticks and read as a gear — the whole point of a
  // mark is that it is recognisable at 20px without the label.
  bughunter: {
    gradient: ['#E0447C', '#B92A5F'],
    role: 'Breaks it on purpose — tests and edge cases',
    glyph: (
      <>
        <path d="M9.6 7.8 8.2 5.9M14.4 7.8l1.4-1.9" {...STROKE} strokeWidth={1.6} />
        <ellipse cx="12" cy="13" rx="3.5" ry="4.6" {...STROKE} strokeWidth={1.8} />
        <path d="M8.5 11.2H6.3M8.5 14H6.1M9.2 16.4l-1.7 1.5" {...STROKE} strokeWidth={1.6} />
        <path d="M15.5 11.2h2.2M15.5 14h2.4M14.8 16.4l1.7 1.5" {...STROKE} strokeWidth={1.6} />
      </>
    ),
  },
  // A pair of compasses: structure and long-term shape.
  architect: {
    gradient: ['#5C6577', '#3E4657'],
    role: 'Reads the architecture',
    glyph: (
      <>
        <circle cx="12" cy="8.4" r="1.6" fill="#fff" />
        <path d="M12 10.4 7.6 17.4M12 10.4 16.4 17.4M9.2 14.8a5 5 0 0 0 5.6 0" {...STROKE} strokeWidth={1.8} />
      </>
    ),
  },
  // A shield with a check: the rulebook is a guarantee, not a suggestion.
  auditor: {
    gradient: ['#A8823F', '#84642A'],
    role: 'Scans the repo and writes its rulebook',
    glyph: (
      <>
        <path d="M12 6.2 17 8.2v3.9c0 3-2 4.8-5 5.9-3-1.1-5-2.9-5-5.9V8.2Z" {...STROKE} strokeWidth={1.8} />
        <path d="m9.9 12 1.6 1.6 3-3.2" {...STROKE} strokeWidth={1.7} />
      </>
    ),
  },
  // A pen nib: taste, applied before code.
  designer: {
    gradient: ['#3E97D6', '#2273AE'],
    role: 'Specs the screen before it is built',
    glyph: (
      <>
        <path d="M12.2 6.4 15.6 9.8 10 15.4l-3.5.4.4-3.5Z" {...STROKE} strokeWidth={1.8} />
        <path d="m13.3 8.8 1.6 1.6" {...STROKE} strokeWidth={1.6} />
      </>
    ),
  },
  // A crown. It was drawn as a rising chart and read as a crown anyway, and the
  // crown is the better fit — this persona decides, it doesn't report.
  bossbaby: {
    gradient: ['#F5A623', '#E07B12'],
    role: 'Decides what to build and why',
    glyph: <path d="M7 15V9.6l3 2.6 2-4 2 4 3-2.6V15Z" fill="#fff" />,
  },
}

const Svg = chakra('svg')

export interface PersonaMarkProps extends Omit<HTMLChakraProps<'svg'>, 'name'> {
  name: PersonaName
  /** Edge length in px. 20 in a row, 24 in a header, 40+ in an empty state. */
  size?: number
  /** Marks next to their own name are decorative; standing alone they need a label. */
  label?: string
}

export const PersonaMark = forwardRef<SVGSVGElement, PersonaMarkProps>(
  function PersonaMark({ name, size = 20, label, ...rest }, ref) {
    const art = ART[name]
    // The gradient id must be unique per persona but stable across renders — two
    // marks for the same persona can share one definition, two different ones
    // must not, and a random id would break snapshot-style comparisons.
    const gradientId = `persona-${name}`
    const decorative = !label
    return (
      <Svg
        ref={ref}
        viewBox="0 0 24 24"
        width={`${size}px`}
        height={`${size}px`}
        flexShrink={0}
        display="inline-block"
        verticalAlign="middle"
        role={decorative ? undefined : 'img'}
        aria-hidden={decorative || undefined}
        aria-label={label}
        {...rest}
      >
        {!decorative && <title>{label}</title>}
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor={art.gradient[0]} />
            <stop offset="1" stopColor={art.gradient[1]} />
          </linearGradient>
        </defs>
        <rect x="1" y="1" width="22" height="22" rx="7" fill={`url(#${gradientId})`} />
        {art.glyph}
      </Svg>
    )
  },
)

/** What each persona is for — so a caller can label a mark without re-deriving it. */
export function personaRole(name: PersonaName): string {
  return ART[name].role
}
