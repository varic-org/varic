/**
 * Centralized color palette — change values here to retheme the entire app.
 * All components import from this file instead of hardcoding hex values.
 * Values are CSS custom property references; actual hex values are injected
 * by ThemeProvider onto document.documentElement at runtime.
 */
export const colors = {
  // Backgrounds
  bg:           'var(--color-bg)',
  cardBg:       'var(--color-card-bg)',
  headerBg:     'var(--color-header-bg)',
  sectionBg:    'var(--color-section-bg)',

  // Borders
  border:       'var(--color-border)',
  rowBorder:    'var(--color-row-border)',

  // Interactions
  rowHover:     'var(--color-row-hover)',

  // Text
  text:         'var(--color-text)',
  muted:        'var(--color-muted)',

  // Accent
  accent:       'var(--color-accent)',

  // Risk signals
  riskOn:       'var(--color-risk-on)',
  riskOnLight:  'var(--color-risk-on-light)',
  riskOff:      'var(--color-risk-off)',
  riskOffLight: 'var(--color-risk-off-light)',
  scoreMidLight: 'var(--color-score-mid-light)',

  // Warning / amber (composer-world alias of the @varic/ui warning semantic token; vars are
  // already defined in @varic/ui config.ts compatVars — no design-system change).
  warn:         'var(--color-warn)',
  warnLight:    'var(--color-warn-light)',

  // Regime palette
  regime: {
    STRONG_RISK_ON:      'var(--color-regime-strong-risk-on)',
    FOREIGN_LED_RISK_ON: 'var(--color-regime-foreign-led-risk-on)',
    SUPPORTIVE_DOMESTIC: 'var(--color-regime-supportive-domestic)',
    FRAGILE_RALLY:       'var(--color-regime-fragile-rally)',
    RISK_OFF:            'var(--color-regime-risk-off)',
    NEUTRAL:             'var(--color-regime-neutral)',
    NO_DATA:             'var(--color-regime-no-data)',
  },

  // DevTools status: in_progress
  inProgressBg:   'var(--color-in-progress-bg)',
  inProgressText: 'var(--color-in-progress-text)',

  // DevTools type badges
  typeBadge: {
    backend:   'var(--color-type-badge-backend)',
    frontend:  'var(--color-type-badge-frontend)',
    fullstack: 'var(--color-type-badge-fullstack)',
  },
  typeBadgeBg: {
    backend:   'var(--color-type-badge-bg-backend)',
    frontend:  'var(--color-type-badge-bg-frontend)',
    fullstack: 'var(--color-type-badge-bg-fullstack)',
  },

} as const
