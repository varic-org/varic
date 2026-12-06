import { useState } from 'react'
import { useColorMode } from '../color-mode'
import type { ColorMode } from '../color-mode'

export interface LogoProps {
  height?: number
  /**
   * Which lockup to show before next-themes has resolved a mode. The app that boots
   * dark (control panel) must not flash the navy wordmark on its dark header; the
   * app that boots light (frontend) must not flash the white one.
   */
  fallbackMode?: ColorMode
}

/**
 * Brand logo that fits any background. The wordmark is dark navy — invisible on
 * dark surfaces — so in dark mode we swap to the white-wordmark lockup. The mark
 * is the brand indigo in both (`brand.solid`: #5E5CE6 on light, lifted to #7D7AFF
 * on dark), whichever palette is picked. If the dark asset is missing, we fall
 * back to the light lockup (via onError) so the logo never renders broken.
 *   light → /varic-logo.png       (indigo mark + navy wordmark)
 *   dark  → /varic-logo-dark.png  (lifted indigo mark + white wordmark)
 * The pair is repainted by infra/scripts/gen_brand_rasters.py.
 * Both apps serve the pair from their own public/.
 */
export function Logo({ height = 28, fallbackMode = 'light' }: LogoProps) {
  const { colorMode } = useColorMode()
  const [darkFailed, setDarkFailed] = useState(false)
  const useDark = (colorMode ?? fallbackMode) === 'dark' && !darkFailed
  return (
    <img
      src={useDark ? '/varic-logo-dark.png' : '/varic-logo.png'}
      alt="varic"
      style={{ height, display: 'block' }}
      onError={useDark ? () => setDarkFailed(true) : undefined}
    />
  )
}
