/**
 * Color palette for the control panel. Values are CSS custom property
 * references; actual hex is injected by ThemeProvider at runtime.
 * Components route every color through a token here — never hardcode hex.
 */
export const colors = {
  bg:           'var(--color-bg)',
  cardBg:       'var(--color-card-bg)',
  headerBg:     'var(--color-header-bg)',
  sectionBg:    'var(--color-section-bg)',
  border:       'var(--color-border)',
  rowBorder:    'var(--color-row-border)',
  rowHover:     'var(--color-row-hover)',
  text:         'var(--color-text)',
  muted:        'var(--color-muted)',
  accent:       'var(--color-accent)',
  riskOn:       'var(--color-risk-on)',
  riskOnLight:  'var(--color-risk-on-light)',
  riskOff:      'var(--color-risk-off)',
  riskOffLight: 'var(--color-risk-off-light)',
  warn:         'var(--color-warn)',
  warnLight:    'var(--color-warn-light)',
} as const
