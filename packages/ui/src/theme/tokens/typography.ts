import { defineTokens, defineTextStyles } from '@chakra-ui/react'

export const fonts = defineTokens.fonts({
  heading: { value: '"DM Serif Display", Georgia, serif' },
  body: { value: '"DM Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif' },
  mono: { value: '"JetBrains Mono", ui-monospace, monospace' },
})

export const textStyles = defineTextStyles({
  display: {
    value: { fontFamily: 'heading', fontSize: '32px', fontWeight: '400', lineHeight: '1.2' },
  },
  h1: {
    value: { fontFamily: 'heading', fontSize: '24px', fontWeight: '400', lineHeight: '1.25' },
  },
  h2: {
    value: { fontFamily: 'heading', fontSize: '18px', fontWeight: '400', lineHeight: '1.3' },
  },
  h3: {
    value: { fontFamily: 'heading', fontSize: '16px', fontWeight: '600', lineHeight: '1.35' },
  },
  h4: {
    value: { fontFamily: 'body', fontSize: '14px', fontWeight: '600', lineHeight: '1.4' },
  },
  body: {
    value: { fontFamily: 'body', fontSize: '14px', fontWeight: '400', lineHeight: '1.5' },
  },
  bodyLarge: {
    value: { fontFamily: 'body', fontSize: '15px', fontWeight: '400', lineHeight: '1.5' },
  },
  bodySmall: {
    value: { fontFamily: 'body', fontSize: '13px', fontWeight: '400', lineHeight: '1.5' },
  },
  label: {
    value: {
      fontFamily: 'body',
      fontSize: '11px',
      fontWeight: '600',
      letterSpacing: '0.08em',
      textTransform: 'uppercase',
      lineHeight: '1.4',
    },
  },
  caption: {
    value: { fontFamily: 'body', fontSize: '12px', fontWeight: '400', lineHeight: '1.4' },
  },
  code: {
    value: { fontFamily: 'mono', fontSize: '13px', fontWeight: '400', lineHeight: '1.5' },
  },
  codeSmall: {
    value: { fontFamily: 'mono', fontSize: '11px', fontWeight: '400', lineHeight: '1.4' },
  },
})
