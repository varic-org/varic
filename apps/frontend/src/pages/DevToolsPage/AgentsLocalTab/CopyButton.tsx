import { useState } from 'react'
import { Button, Text } from '@varic/ui'
import { Copy } from '@varic/ui/icons'
interface CopyButtonProps { text: string; label?: string; variant?: 'ghost' | 'outline' }
export function CopyButton({ text, label = 'Copy', variant = 'ghost' }: CopyButtonProps) {
  const [state, setState] = useState('')
  return <><Button size="sm" variant={variant} h={variant === 'outline' ? 'auto' : undefined} onClick={() => void navigator.clipboard.writeText(text)
    .then(() => setState('Copied')).catch(() => setState('Could not copy'))}><Copy size={14} />{state === 'Copied' ? state : label}</Button>
    {state === 'Could not copy' && <Text role="alert" color="danger.solid">{state}</Text>}</>
}
