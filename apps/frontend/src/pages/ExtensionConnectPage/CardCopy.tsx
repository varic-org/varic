import type { ReactNode } from 'react'
import { Text } from '@varic/ui'

// The three text rows of the sign-in-flow card (GetVaricPage, OpenInAppPage), so the four
// states of the connect page spell them once.

export function Heading({ children }: { children: ReactNode }) {
  return (
    <Text fontSize="15px" fontWeight={600} color="fg.default" textAlign="center" mb="8px">
      {children}
    </Text>
  )
}

export function Body({ children }: { children: ReactNode }) {
  return (
    <Text fontSize="13px" lineHeight="1.6" color="fg.muted" textAlign="center" mb="24px">
      {children}
    </Text>
  )
}

export function FinePrint({ children, mt = '16px' }: { children: ReactNode; mt?: string }) {
  return (
    <Text fontSize="12px" lineHeight="1.6" color="fg.muted" textAlign="center" mt={mt} mb={0}>
      {children}
    </Text>
  )
}
