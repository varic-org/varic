import type { ReactNode } from 'react'
import { ChakraProvider } from '@chakra-ui/react'
import { system } from './theme/system'
import { ColorModeProvider } from './color-mode'
import { Toaster } from './components/Toast'

export interface UIProviderProps {
  children: ReactNode
  // Per-app: 'varic-theme' (frontend) / 'varic-control-theme' (control-panel).
  storageKey?: string
  defaultTheme?: 'light' | 'dark'
}

export function UIProvider({
  children,
  storageKey = 'varic-theme',
  defaultTheme = 'light',
}: UIProviderProps) {
  return (
    <ChakraProvider value={system}>
      <ColorModeProvider
        storageKey={storageKey}
        defaultTheme={defaultTheme}
        enableSystem={false}
      >
        {children}
        {/* MOUNTED ONCE, HERE. Every screen raises a toast by calling `toaster`; none of
            them has to place a renderer, and none can place a second one in a different
            corner — which is exactly how the app ended up with four. */}
        <Toaster />
      </ColorModeProvider>
    </ChakraProvider>
  )
}
