// The model providers' own marks, keyed by registry id: THE one place a provider's icon comes
// from (cards, the connect dialog). Each is the vendor's official artwork, ONE path, in its
// brand tint with a dark-mode twin, every one at the same size -- no vendor louder than another.
// Colour shows unless the credential was refused (`muted`): a refused key stays ink.
// Claude uses the shared `VendorMark` ('anthropic'), whose archival copy lives in @varic/ui.
// My model is a server the user runs: the server glyph, never a vendor's.
import { Box, VendorMark } from '@varic/ui'
import { Server } from '@varic/ui/icons'
import { providerLabel } from './registry'

interface Mark { viewBox: string; path: string; tint: { base: string; _dark: string } }

const MARKS: Record<string, Mark> = {
  // OpenAI "Blossom" logomark — OAI_OpenAI-Blossom_Black.svg from
  // https://cdn.openai.com/brand/openai-logos.zip (linked from https://openai.com/brand/),
  // retrieved 2026-09-25. Unmodified path; the viewBox is cropped to the mark (the file pads it
  // ~25% on each side). The mark is ink by design.
  openai: { viewBox: '176 176 364 364', tint: { base: '#151310', _dark: '#ECECE7' },
    path: 'M508.749 317.399C516.777 287.314 508.991 253.884 485.389 230.282C461.788 206.681 428.36 198.895 398.273 206.923C376.231 184.928 343.39 174.956 311.148 183.596C278.906 192.234 255.45 217.292 247.36 247.361C217.291 255.451 192.233 278.91 183.595 311.149C174.957 343.391 184.927 376.232 206.924 398.274C198.896 428.359 206.683 461.789 230.284 485.391C253.885 508.992 287.313 516.779 317.401 508.75C339.442 530.745 372.286 540.717 404.525 532.079C436.767 523.441 460.223 498.384 468.313 468.315C498.383 460.224 523.44 436.766 532.078 404.526C540.716 372.285 530.747 339.443 508.749 317.402V317.399ZM470.899 244.776C486.892 260.77 493.488 282.601 490.687 303.412L415.577 260.046C412.411 258.218 408.509 258.218 405.345 260.046L317.401 310.82V277.526C317.401 275.191 318.652 273.005 320.676 271.837L387.644 233.174C414.178 218.353 448.346 222.223 470.901 244.776H470.899ZM357.837 311.144L398.275 334.491V381.185L357.837 404.532L317.398 381.185V334.491L357.837 311.144ZM264.776 269.693C265.207 239.305 285.644 211.649 316.453 203.393C338.3 197.54 360.505 202.744 377.127 215.573L302.014 258.937C298.848 260.764 296.898 264.144 296.898 267.798V369.346L268.065 352.699C266.043 351.531 264.776 349.353 264.776 347.017V269.691V269.693ZM203.391 316.454C209.244 294.608 224.854 277.978 244.276 269.999V356.73C244.276 360.384 246.226 363.763 249.392 365.591L337.337 416.365L308.503 433.013C306.481 434.181 303.961 434.188 301.939 433.02L234.971 394.357C208.868 378.789 195.138 347.261 203.391 316.454ZM244.775 470.9C228.781 454.906 222.186 433.075 224.986 412.264L300.096 455.63C303.263 457.457 307.164 457.457 310.328 455.63L398.273 404.856V438.149C398.273 440.485 397.022 442.671 394.997 443.839L328.029 482.502C301.495 497.322 267.327 493.452 244.772 470.9H244.775ZM450.897 445.982C450.466 476.371 430.029 504.027 399.22 512.283C377.373 518.136 355.168 512.932 338.547 500.102L413.659 456.738C416.826 454.911 418.775 451.532 418.775 447.877V346.329L447.609 362.977C449.631 364.145 450.897 366.323 450.897 368.659V445.985V445.982ZM512.282 399.221C506.429 421.068 490.819 437.697 471.397 445.676V358.946C471.397 355.292 469.448 351.912 466.281 350.085L378.336 299.311L407.17 282.663C409.192 281.495 411.712 281.487 413.734 282.655L480.702 321.318C506.805 336.887 520.536 368.415 512.282 399.221Z' },
  // Gemini sparkle — Google's own asset, https://www.gstatic.com/lamda/images/gemini_sparkle_v002_d4735304ff6292a690345.svg,
  // retrieved 2026-09-25. Unmodified path; its gradient becomes one blue from the middle stop.
  google: { viewBox: '0 0 28 28', tint: { base: '#3F6FC4', _dark: '#7FA6E8' },
    path: 'M14 28C14 26.0633 13.6267 24.2433 12.88 22.54C12.1567 20.8367 11.165 19.355 9.905 18.095C8.645 16.835 7.16333 15.8433 5.46 15.12C3.75667 14.3733 1.93667 14 0 14C1.93667 14 3.75667 13.6383 5.46 12.915C7.16333 12.1683 8.645 11.165 9.905 9.905C11.165 8.645 12.1567 7.16333 12.88 5.46C13.6267 3.75667 14 1.93667 14 0C14 1.93667 14.3617 3.75667 15.085 5.46C15.8317 7.16333 16.835 8.645 18.095 9.905C19.355 11.165 20.8367 12.1683 22.54 12.915C24.2433 13.6383 26.0633 14 28 14C26.0633 14 24.2433 14.3733 22.54 15.12C20.8367 15.8433 19.355 16.835 18.095 18.095C16.835 19.355 15.8317 20.8367 15.085 22.54C14.3617 24.2433 14 26.0633 14 28Z' },
  // OpenRouter glyph (ink) — https://openrouter.ai/brand/logos/transparent/glyph/svg/glyph-ink.svg
  // from https://openrouter.ai/brand, retrieved 2026-09-25. Unmodified path.
  openrouter: { viewBox: '0 0 1024 730', tint: { base: '#03080A', _dark: '#ECECE7' },
    path: 'M795.893 0C915.776 0 1012.95 97.9963 1012.95 218.88C1012.95 339.764 915.776 437.76 795.893 437.76L1011.2 654.869C1038.55 682.447 1019.18 729.6 980.504 729.6H361.77C161.97 729.6 0 566.273 0 364.8C0 163.327 161.97 0 361.77 0L795.893 0ZM361.77 145.92C241.89 145.92 144.708 243.916 144.708 364.8C144.708 485.684 241.89 583.68 361.77 583.68C481.649 583.68 578.831 485.684 578.831 364.8C578.831 243.916 481.649 145.92 361.77 145.92Z' },
}

export function ProviderMark({ id, size = 20, muted = false }: { id: string; size?: number; muted?: boolean }) {
  const mark = MARKS[id]
  const label = `${providerLabel(id)} logo`
  if (id === 'endpoint') {
    return <Box display="grid" placeItems="center" color="fg.default" role="img" aria-label={label}><Server size={size - 4} /></Box>
  }
  if (!mark) return <VendorMark id={id} size={size} tone={muted ? 'default' : 'brand'} label={label} />
  return <Box display="grid" placeItems="center" color={muted ? 'fg.default' : mark.tint} role="img" aria-label={label}>
    <svg viewBox={mark.viewBox} width={size} height={size} aria-hidden="true"><path d={mark.path} fill="currentColor" fillRule="evenodd" /></svg>
  </Box>
}
