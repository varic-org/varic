// The pictures beside the words: a few teammates, and what they do together. Sample names.
import type { ReactNode } from 'react'
import { Box, Flex, Span } from '@varic/ui'
import { Bot, KeyRound } from '@varic/ui/icons'

const TONE = { M: 1, S: 2, D: 3, A: 4 } as const
export type FaceOf = keyof typeof TONE

export function Face({ of, size = 24, children }: { of: FaceOf; size?: number; children?: ReactNode }) {
  return (
    <Flex as="span" aria-hidden="true" align="center" justify="center" flexShrink={0} w={`${size}px`} h={`${size}px`}
      borderRadius="full" bg={`face.${TONE[of]}`} color="face.fg" fontSize={`${Math.round(size * 0.44)}px`} fontWeight={700} lineHeight="1">
      {children ?? of}
    </Flex>
  )
}

export function Faces({ size = 26 }: { size?: number }) {
  return (
    <Flex as="span" aria-hidden="true" flexShrink={0}>
      {(Object.keys(TONE) as FaceOf[]).map((f, i) => (
        <Box as="span" key={f} ml={i ? '-8px' : 0} borderRadius="full" border="2px solid" borderColor="bg.surface">
          <Face of={f} size={size} />
        </Box>
      ))}
    </Flex>
  )
}

const b = (text: string) => <Span fontWeight={700}>{text}</Span>
type Line = [FaceOf | 'bot' | 'key', ReactNode]

/** One picture per popup, in order; the first is the first-launch page's too. */
export const SCENES: { label: string; lines: Line[] }[] = [
  { label: 'Teammates working in one space', lines: [
    ['M', <>{b('Maya')} shared {b('Failed payment retries')}</>],
    ['S', <>{b('Sam')} carried on from Maya’s chat</>],
    ['D', <>{b('Dev')} asked the {b('Release notes')} agent</>]] },
  { label: 'A shared chat', lines: [
    ['A', <>{b('You')} shared {b('Speed up the tests')}</>],
    ['M', <>{b('Maya')} opened it</>],
    ['S', <>{b('Sam')} carried on from your chat</>]] },
  { label: 'One agent used by the team', lines: [
    ['bot', <>{b('Release notes')} agent is ready</>],
    ['D', <>{b('Dev')} What shipped this week?</>],
    ['M', <>{b('Maya')} Draft the customer email</>]] },
  { label: 'One key for the team', lines: [
    ['key', <>{b('Team key')} connected</>],
    ['S', <>{b('Sam')} asked a first question</>],
    ['D', <>{b('Dev')} asked a first question</>]] },
  { label: 'Teammates joining', lines: [
    ['M', <>{b('Maya')} joined</>], ['S', <>{b('Sam')} joined</>], ['D', <>{b('Dev')} joined</>]] },
]

export function Scene({ n }: { n: number }) {
  const { label, lines } = SCENES[n]
  return (
    <Flex role="img" aria-label={label} direction="column" gap="8px" w="330px" maxW="100%">
      {lines.map(([who, line], i) => (
        <Flex key={i} align="center" gap="8px" w="290px" maxW="100%" ml={`${i * 20}px`} px="12px" py="9px"
          bg="bg.surface" color="fg.default" border="1px solid" borderColor="border.default" borderRadius="12px" boxShadow="sm" textStyle="bodySmall">
          {who === 'bot' || who === 'key'
            ? <Face of="A">{who === 'bot' ? <Bot size={14} /> : <KeyRound size={14} />}</Face>
            : <Face of={who} />}
          <Span>{line}</Span>
        </Flex>
      ))}
    </Flex>
  )
}
