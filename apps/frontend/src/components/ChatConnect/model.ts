// What every chat app's connection rules share. A leaf with no imports, so tests run it as it is.

/** A pasted value's live verdict. */
export type Check = { tone: 'hint' | 'ok' | 'bad'; text: string }
export type Badge = { label: string; tone: 'neutral' | 'success' | 'danger' }
/** An Integrations row's sentence colour, by its tone. */
export const ROW_COLOR = { muted: 'fg.muted', ok: 'success.solid', bad: 'danger.solid' } as const
/** A trigger form's "Uses …" line. */
export type TriggerUse = { tone: 'ok' | 'warn' | 'bad'; title: string; sub: string; link?: string }
