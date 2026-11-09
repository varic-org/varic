import { createContext, useContext, useId } from 'react'
import type { ReactNode } from 'react'
import { chakra, useSlotRecipe } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

interface FieldCtx {
  id: string
  invalid: boolean
  describedBy?: string
}
const Ctx = createContext<FieldCtx | null>(null)

// Child controls (Input/Select/Textarea) call this to auto-wire id/aria.
export function useFieldControl() {
  const ctx = useContext(Ctx)
  if (!ctx) return {}
  return {
    id: ctx.id,
    'aria-invalid': ctx.invalid || undefined,
    'aria-describedby': ctx.describedBy,
  }
}

export interface FieldProps extends Omit<HTMLChakraProps<'div'>, 'label'> {
  label?: ReactNode
  required?: boolean
  helperText?: ReactNode
  errorText?: ReactNode
  invalid?: boolean
  children: ReactNode
}

export function Field({
  label,
  required,
  helperText,
  errorText,
  invalid = false,
  children,
  ...rest
}: FieldProps) {
  const recipe = useSlotRecipe({ key: 'field' })
  const styles = recipe()
  const id = useId()
  const msgId = `${id}-msg`
  const showError = invalid && !!errorText
  const describedBy = helperText || errorText ? msgId : undefined

  return (
    <Ctx.Provider value={{ id, invalid, describedBy }}>
      <chakra.div css={styles.root} {...rest}>
        {label && (
          <chakra.label css={styles.label} htmlFor={id}>
            {label}
            {required && (
              <chakra.span css={styles.requiredIndicator} aria-hidden="true">
                *
              </chakra.span>
            )}
          </chakra.label>
        )}
        {children}
        {showError ? (
          <chakra.span id={msgId} css={styles.errorText} role="alert">
            {errorText}
          </chakra.span>
        ) : (
          helperText && (
            <chakra.span id={msgId} css={styles.helperText}>
              {helperText}
            </chakra.span>
          )
        )}
      </chakra.div>
    </Ctx.Provider>
  )
}
