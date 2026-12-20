import { defineSemanticTokens } from '@chakra-ui/react'

// TWO AXES, not one: color MODE (light/dark, next-themes class on <html>) and
// PALETTE (classic/iris, `data-palette` on <html> — see palette.tsx). Every
// semantic token therefore carries four values. App code never sees any of
// this: it keeps referencing `accent.solid`, `bg.canvas`, `fg.default`.
//
// classic = "Gallery Warm" (blessed 2026-07-12 via the palette lab): stark white
// surfaces with warm ink and warm hairlines; elevation runs the right way
// (surfaces never darker than the canvas). Deep green accent clears 4.5:1 as
// text on white.
//
// iris = the 2026-08-11 identity direction (default for new users): cool
// near-neutral surfaces with navy-indigo ink and an indigo-violet accent, and a
// genuinely neutral-deep dark mode instead of the green-on-graphite look every
// AI-built app ships. Mock: docs/mocks/appearance-identity-mock.html.
type Palette = {
  bg: string
  cardBg: string
  headerBg: string
  sectionBg: string
  border: string
  rowBorder: string
  rowHover: string
  text: string
  muted: string
  accent: string
  accentSubtle: string
  /** Text/icon color that sits ON accent.solid. Palette+mode aware: iris dark's
      accent is light enough that off-white fails contrast and ink is required. */
  onAccent: string
  riskOn: string
  riskOnLight: string
  riskOff: string
  riskOffLight: string
  scoreMidLight: string
  warn: string
  warnLight: string
  inProgressBg: string
  inProgressText: string
  typeBackend: string
  typeFrontend: string
  typeFullstack: string
  typeBackendBg: string
  typeFrontendBg: string
  typeFullstackBg: string
  /** A SERVER THE USER RUNS — the model picker's fourth provider dot (2026-09-14).
      `type`'s fourth tone rather than a reuse: the three that exist are already spoken
      for by Claude (fullstack), ChatGPT (backend) and Gemini (frontend), and a fourth
      provider painted in a third provider's colour is the `type.design.solid` incident
      with better manners — there the missing token painted a transparent square, here a
      borrowed one would paint a confident lie. Teal, from the connect-pane mock, and it
      is the one hue no other provider holds. */
  typeServer: string
  typeServerBg: string
  /** A GATEWAY: one key for many vendors' models, billed by the gateway — the picker's fifth
      provider dot. Its own tone for the reason `typeServer` has one: a model reached through
      a gateway is billed to another account than the same model under its maker, and a
      borrowed vendor colour would say otherwise. Rose, the one hue no other provider holds. */
  typeGateway: string
  typeGatewayBg: string
  /** CHAT MODE tones (2026-08-16). Plan is blue, Review is orange, and neither is
      the accent: before this, an armed Plan and an armed Review painted the composer
      with the SAME colour, so the one signal that says which mode is on said nothing.

      Their own family, not a borrowed one. `warning` was the obvious shortcut for
      Review and is the exact mistake this repo has paid for repeatedly (the Badge
      accent tone, Local/Cloud, "Tickets created") — a semantic token spent on a
      non-semantic meaning leaves the next reader unable to tell whether an orange
      chip means "review" or "something is wrong". `warning` keeps meaning warning.

      Modelled on the `type*` badge family above: a set of sibling tones that are not
      statuses. Each carries `Fg` because the armed pill is a SOLID fill with a label,
      an icon and a ✕ on it — the same reason `onAccent` exists.

      BOTH ARE WARM, on purpose. The light palette is "Gallery
      Warm" — warm off-white paper, warm hairlines, warm neutrals — so an electric blue
      or a safety orange reads as pasted in from a different app, which is the exact
      sameness the palette work exists to answer. Plan is dusty denim/slate (h 216-220°,
      s 37-51%), Review is terracotta/burnt amber (h 16-23°, s 52-65%): moderate
      saturation, some red in both, "ink on warm paper" rather than notification badge.

      They sit ~197-204° apart at matched lightness, so the pair reads apart on hue
      alone — which is also the one axis red/green colour blindness leaves intact
      (ΔE 66-72 between them in every palette).

      IRIS IS THE HARD CASE. Its accent is already a warm blue's neighbour (#5E5CE6 /
      #7D7AFF, hue 241°), so plan cannot separate from it on hue without going cold.
      It separates on saturation and value instead — deep muted slate against bright
      vivid periwinkle, ΔE 46-55. Fleeing to cyan would have widened the hue gap and
      lost the palette. */
  planSolid: string
  planSubtle: string
  planFg: string
  reviewSolid: string
  reviewSubtle: string
  reviewFg: string
  /** rgba for the focus ring — was hard-coded green in shadows.ts. */
  focusRing: string
}

const CLASSIC_LIGHT: Palette = {
  bg: '#FFFFFF',
  cardBg: '#FFFFFF',
  headerBg: '#FFFFFF',
  sectionBg: '#FAF9F6',
  border: '#E6E3DC',
  rowBorder: '#F0EEE8',
  rowHover: '#F5F3EE',
  text: '#151310',
  muted: '#5D5850',
  accent: '#3D7A58',
  // light subtle is green-tinted (not the neutral hover gray): active/selected
  // states carry the brand — part of the Gallery Warm bless.
  accentSubtle: '#EAF2EC',
  onAccent: '#F4F5F6',
  riskOn: '#1B7F4A',
  riskOnLight: '#E4F2EB',
  riskOff: '#C9322A',
  riskOffLight: '#F9E9E8',
  scoreMidLight: '#F3ECD9',
  // 5.0:1 on warnLight and 5.8:1 on white. The old #B8801F was 2.97:1 on its own
  // subtle ground — it failed 4.5:1 AND the 3:1 non-text floor, in the palette that
  // ships as the default. The other three palettes already pass.
  warn: '#8A5D00',
  warnLight: '#F6EFD9',
  inProgressBg: '#EDF4EF',
  inProgressText: '#2E6B4A',
  typeBackend: '#1F6A9A',
  typeFrontend: '#7830A0',
  typeFullstack: '#1D7A62',
  typeBackendBg: '#E4EFF8',
  typeFrontendBg: '#F0E6F7',
  typeFullstackBg: '#E1F3EE',
  typeServer: '#0E7490',
  typeServerBg: '#E0F0F4',
  typeGateway: '#B4326E',
  typeGatewayBg: '#F9E6EE',
  // WARM blue — dusty denim/slate (h 220°, s 37%), not azure and not a notification
  // badge. Gallery Warm is warm off-white paper with warm hairlines and a muted green
  // accent; a cyan-leaning blue sits outside that world and reads as pasted in from
  // another app. Low saturation and a deep value make it "ink on warm paper", which is
  // the same discipline #3D7A58 follows. 7.28:1 on white, 6.56:1 on the user bubble.
  planSolid: '#3E5687',
  planSubtle: '#ECEEF6',
  planFg: '#F4F5F6', // 6.67:1 on planSolid
  // WARM orange — terracotta (h 16°, s 52%), not safety orange and not yellow.
  // Deliberately NOT `warn` (#B8801F): 22° of hue and 19pts of saturation apart, ΔE 33
  // — brick against gold. A user must never read Review as a warning, which is also why
  // this is its own token instead of the borrowed one. 5.52:1 on white, 4.98:1 on the bubble.
  reviewSolid: '#A45134',
  reviewSubtle: '#F7EAE3',
  reviewFg: '#F4F5F6', // 5.06:1 on reviewSolid
  focusRing: 'rgba(78,139,110,0.35)',
}

const CLASSIC_DARK: Palette = {
  bg: '#0F1113',
  cardBg: '#181B1E',
  headerBg: '#13161A',
  sectionBg: '#1C1F23',
  border: '#2B2F35',
  rowBorder: '#222629',
  rowHover: '#232830',
  text: '#E4E6E9',
  muted: '#7C8390',
  accent: '#4A9470',
  accentSubtle: '#232830',
  onAccent: '#F4F5F6',
  riskOn: '#2D9452',
  riskOnLight: '#0D2418',
  riskOff: '#D94F47',
  riskOffLight: '#2A1010',
  scoreMidLight: '#241E0A',
  warn: '#D6A12E',
  warnLight: '#241B08',
  inProgressBg: '#0E2018',
  inProgressText: '#4A9470',
  typeBackend: '#6DB8E8',
  typeFrontend: '#C47EE0',
  typeFullstack: '#4ECBAA',
  typeBackendBg: '#0B1C2C',
  typeFrontendBg: '#1A0D28',
  typeFullstackBg: '#081E1A',
  typeServer: '#5EEAD4',
  typeServerBg: '#062226',
  typeGateway: '#F08CB8',
  typeGatewayBg: '#2B0F1C',
  // Lifted to read on graphite, the way `accent` goes #3D7A58 → #4A9470 — but warm
  // tones go MUDDY in dark if you lift value and drop saturation together, so these
  // lift value and hold saturation (s 41% / 61%, l 64% / 62%). Same hues as light.
  // 5.88:1 on the card, 5.04:1 on the user bubble (#232830).
  planSolid: '#7D97C9',
  planSubtle: '#1B2030',
  // INK, not off-white — the same trap iris-dark's onAccent documents: #F4F5F6 on this
  // blue is 2.2:1 and fails. Deep warm navy gets 6.04:1.
  planFg: '#101828',
  reviewSolid: '#D98C64', // burnt amber; 6.49:1 on the card, 5.56:1 on the bubble
  reviewSubtle: '#2C1C13',
  reviewFg: '#2A150A', // 6.52:1 — ink again, for the same reason
  focusRing: 'rgba(74,148,112,0.40)',
}

const IRIS_LIGHT: Palette = {
  bg: '#FDFDFE', // near white (2026-10-15): with the paper grain the ground read grey
  cardBg: '#FFFFFF',
  headerBg: '#F6F7FA',
  sectionBg: '#F4F5F9',
  border: '#E2E4EC',
  rowBorder: '#ECEDF3',
  rowHover: '#EDEEF4',
  text: '#171A2C', // 14.9:1 on #FAFAFC
  muted: '#5F6584', // 6.0:1 on #FAFAFC
  accent: '#5E5CE6', // 5.7:1 as text on #FAFAFC
  accentSubtle: '#EEEEFC',
  onAccent: '#FFFFFF', // 5.9:1 on #5E5CE6
  riskOn: '#1E8A56',
  riskOnLight: '#E5F5EC',
  riskOff: '#D33338',
  riskOffLight: '#FDECEC',
  scoreMidLight: '#FBF1DC',
  warn: '#8F6400',
  warnLight: '#FBF1DC',
  inProgressBg: '#EEEEFC',
  inProgressText: '#5250D4',
  typeBackend: '#1F6A9A',
  typeFrontend: '#7830A0',
  typeFullstack: '#1D7A62',
  typeBackendBg: '#E4EFF8',
  typeFrontendBg: '#F0E6F7',
  typeFullstackBg: '#E1F3EE',
  typeServer: '#0E7490',
  typeServerBg: '#E0F0F4',
  typeGateway: '#B4326E',
  typeGatewayBg: '#F9E6EE',
  // The one palette where a WARM blue is genuinely at risk: the accent is already a
  // warm blue's neighbour (#5E5CE6 indigo-violet, hue 241°), so the two cannot be told
  // apart on hue. They are told apart on SATURATION AND VALUE instead — this is a deep
  // muted denim (s 43%, l 36%) against a bright vivid periwinkle (s 73%, l 63%). ΔE 55:
  // dark slate beside a violet button is not read as a shade of it. Going cold to widen
  // the hue gap was the other option and is exactly the alien-blue that was rejected.
  // 7.75:1 on the card, 6.69:1 on the user bubble (#EDEEF4).
  planSolid: '#345383',
  planSubtle: '#E9EDF6',
  planFg: '#FFFFFF', // 7.75:1
  // Cooler-canvas twin of classic's terracotta, deepened for iris's near-white ground.
  // Still ΔE 28 from this palette's `warn` (#8F6400) — brick against mustard.
  // 5.81:1 on the card, 5.02:1 on the bubble.
  reviewSolid: '#9E4F2E',
  reviewSubtle: '#F7E9E1',
  reviewFg: '#FFFFFF', // 5.81:1
  focusRing: 'rgba(94,92,230,0.32)',
}

const IRIS_DARK: Palette = {
  bg: '#0F1017',
  cardBg: '#151621',
  headerBg: '#12131B',
  sectionBg: '#13141D',
  border: '#272939',
  rowBorder: '#1F2130',
  rowHover: '#1E2030',
  text: '#EDEEF5', // 15.6:1 on #0F1017
  muted: '#8E93AE', // 6.2:1 on #0F1017
  accent: '#7D7AFF', // 6.6:1 as text on #0F1017
  accentSubtle: '#26264A',
  // Ink, not off-white: white on #7D7AFF is ~2.6:1 and fails. 7.4:1 this way.
  onAccent: '#101040',
  riskOn: '#3DD68C',
  riskOnLight: '#11311F',
  riskOff: '#FF6369',
  riskOffLight: '#3C1A1C',
  scoreMidLight: '#3A2E12',
  warn: '#F0C000',
  warnLight: '#3A2E12',
  inProgressBg: '#26264A',
  inProgressText: '#9C9AFF',
  typeBackend: '#6DB8E8',
  typeFrontend: '#C47EE0',
  typeFullstack: '#4ECBAA',
  typeBackendBg: '#0B1C2C',
  typeFrontendBg: '#1A0D28',
  typeFullstackBg: '#081E1A',
  typeServer: '#5EEAD4',
  typeServerBg: '#062226',
  typeGateway: '#F08CB8',
  typeGatewayBg: '#2B0F1C',
  // Same problem as iris-light and the same answer: a dusty STEEL blue (s 51%) beside
  // an electric periwinkle accent (s 100%). ΔE 46 — the saturation gap carries it, so
  // the blue can stay warm instead of fleeing to cyan. 6.36:1 on the card, 5.70:1 on
  // the user bubble (#1E2030).
  planSolid: '#7C9AD4',
  planSubtle: '#1A2338',
  planFg: '#0C1526', // 6.46:1 — ink, as iris-dark's accent already requires
  reviewSolid: '#DE9264', // burnt amber, not neon; 7.19:1 on the card, 6.44:1 on the bubble
  reviewSubtle: '#332114',
  reviewFg: '#2B1408', // 6.96:1
  focusRing: 'rgba(125,122,255,0.40)',
}

// The four-value emitter. `_irisLight`/`_irisDark` are custom conditions declared
// in theme/config.ts; their selectors outrank the base/_dark ones on specificity,
// so classic stays the fallback for any root without a `data-palette`.
const quad = (key: keyof Palette) => ({
  value: {
    _light: CLASSIC_LIGHT[key],
    _dark: CLASSIC_DARK[key],
    _irisLight: IRIS_LIGHT[key],
    _irisDark: IRIS_DARK[key],
  },
})

const sameInDark = (key: keyof Palette) => ({
  value: { _light: CLASSIC_LIGHT[key], _dark: CLASSIC_LIGHT[key], _irisLight: IRIS_LIGHT[key], _irisDark: IRIS_LIGHT[key] },
})

const fixed = (light: string, dark: string) => ({ value: { _light: light, _dark: dark } })

export const colors = defineSemanticTokens.colors({
  // Backgrounds
  bg: {
    canvas: quad('bg'),
    surface: quad('cardBg'),
    subtle: quad('sectionBg'),
    muted: quad('headerBg'),
    hover: quad('rowHover'),
    input: quad('bg'),
  },
  // Borders
  border: {
    default: quad('border'),
    subtle: quad('rowBorder'),
    emphasis: quad('accent'),
  },
  // Foreground
  fg: {
    default: quad('text'),
    muted: quad('muted'),
    subtle: quad('muted'),
    onAccent: quad('onAccent'),
  },
  // Brand / status — solid + subtle
  accent: {
    solid: quad('accent'),
    subtle: quad('accentSubtle'),
    fg: quad('onAccent'),
  },
  success: {
    solid: quad('riskOn'),
    subtle: quad('riskOnLight'),
  },
  danger: {
    solid: quad('riskOff'),
    subtle: quad('riskOffLight'),
  },
  warning: {
    solid: quad('warn'),
    subtle: quad('warnLight'),
  },
  info: {
    solid: fixed('#7C9EE8', '#7C9EE8'),
    subtle: fixed('#7C9EE822', '#7C9EE822'),
  },
  // THE BRAND — the mark and the loader. Not the accent, and not on the palette axis: the
  // logo is indigo whichever palette was picked (the owner's call, 2026-12-05), so Classic's
  // green accent sits beside an indigo mark. `fixed`, so both palettes resolve the same
  // pair: the first for a light ground, the second for a dark one. The rasters carry the
  // same two values (infra/scripts/gen_brand_rasters.py).
  brand: {
    solid: fixed('#5E5CE6', '#7D7AFF'),
  },
  // Where a workspace lives, the header's Local / Cloud label: a filled pill, its text in
  // `bg.canvas` (4.5:1 or better in both modes). Not on the palette axis: the pair is learned.
  place: {
    local: fixed('#0A8748', '#3DD68C'),
    cloud: fixed('#1A6FE8', '#5AA9FF'),
  },
  // Domain Badge tones
  status: {
    inProgress: {
      solid: quad('inProgressText'),
      subtle: quad('inProgressBg'),
    },
  },
  type: {
    backend: {
      solid: quad('typeBackend'),
      subtle: quad('typeBackendBg'),
    },
    frontend: {
      solid: quad('typeFrontend'),
      subtle: quad('typeFrontendBg'),
    },
    fullstack: {
      solid: quad('typeFullstack'),
      subtle: quad('typeFullstackBg'),
    },
    server: {
      solid: quad('typeServer'),
      subtle: quad('typeServerBg'),
    },
    gateway: {
      solid: quad('typeGateway'),
      subtle: quad('typeGatewayBg'),
    },
  },
  // Chat mode tones — `type`'s neighbour and its precedent: a family of sibling tones
  // that are not statuses. See the Palette fields for why Review does not reuse
  // `warning`. `fg` is the text/icon colour ON `solid` (the armed pill is a filled
  // chip), mirroring `accent.fg`.
  mode: {
    plan: {
      solid: quad('planSolid'),
      subtle: quad('planSubtle'),
      fg: quad('planFg'),
    },
    review: {
      solid: quad('reviewSolid'),
      subtle: quad('reviewSubtle'),
      fg: quad('reviewFg'),
    },
  },
  // CHART SERIES — the categorical family for a chart with more than one colour (the chat
  // answer's pie). One light set and one dark set serve both palettes. VALUES AND ORDER
  // ARE VALIDATOR-GATED (dataviz `validate_palette.js`: neighbouring slots stay apart
  // under colour blindness). Changing a hex or the order means re-validating on every
  // surface it is drawn on, plus the wrap pair — a pie's last slice touches slice 1.
  // Slot i paints series i: never cycle, never reorder.
  chart: {
    series: {
      1: fixed('#2A78D6', '#3987E5'),
      2: fixed('#EB6834', '#D95926'),
      3: fixed('#08A974', '#199E70'),
      4: fixed('#C88805', '#C98500'),
      5: fixed('#DE729B', '#D55181'),
      6: fixed('#008300', '#008300'),
    },
  },
  // SAMPLE FACES — the teammates drawn in the invitations to bring a team. White initials on
  // all four, in both modes.
  face: {
    1: fixed('#B4326E', '#B4326E'),
    2: fixed('#0E7490', '#0E7490'),
    3: fixed('#B45309', '#B45309'),
    4: fixed('#5E5CE6', '#5E5CE6'),
    fg: fixed('#FFFFFF', '#FFFFFF'),
  },
  // FILLED BUTTONS — light text in both modes, so each is filled with its light-mode colour:
  // dark's own accent and danger are tuned to be read as text, too light to carry white.
  button: {
    solid: sameInDark('accent'),
    danger: sameInDark('riskOff'),
    fg: sameInDark('onAccent'),
  },
  // Interaction
  focusRing: quad('accent'),
  // The focus RING's rgba — consumed by shadows.focus so the ring stops being
  // hard-coded green. Not a color you paint with; it only feeds that shadow.
  focusRingAlpha: quad('focusRing'),
  overlay: fixed('rgba(0,0,0,0.6)', 'rgba(0,0,0,0.6)'),
  // The one score token that had no semantic home before.
  scoreMid: { subtle: quad('scoreMidLight') },
})

// Raw maps exported for the compat shim (CSS-var emission). CLASSIC ONLY — the
// palette axis lives in CSS custom properties, so anything reading these hexes
// in JS would be blind to the user's palette choice. No consumer today; if one
// appears, it should read the CSS var instead.
export const rawColors = { light: CLASSIC_LIGHT, dark: CLASSIC_DARK, onAccent: CLASSIC_LIGHT.onAccent }

// `chart.series.1…6` as CSS-variable strings, in slot order, for a renderer that takes a
// colour as a plain prop (an SVG `fill`) rather than a style prop. check-palettes pins
// each name to the variable the theme really emits.
export const chartSeries = [1, 2, 3, 4, 5, 6].map(n => `var(--chakra-colors-chart-series-${n})`)
