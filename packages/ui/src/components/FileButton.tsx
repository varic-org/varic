import { useRef } from 'react'
import type { ChangeEvent } from 'react'
import { Button } from './Button'
import type { ButtonProps } from './Button'

export interface FileButtonProps extends Omit<ButtonProps, 'onClick'> {
  onFiles: (files: File[]) => void
  accept?: string
  multiple?: boolean
}

export function FileButton({
  onFiles,
  accept,
  multiple,
  children,
  ...rest
}: FileButtonProps) {
  const inputRef = useRef<HTMLInputElement>(null)

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const { files } = event.target
    if (files) onFiles(Array.from(files))
    // Reset so re-selecting the same file re-fires onChange.
    event.target.value = ''
  }

  return (
    <>
      <Button onClick={() => inputRef.current?.click()} {...rest}>
        {children}
      </Button>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        onChange={handleChange}
        style={{ display: 'none' }}
      />
    </>
  )
}
