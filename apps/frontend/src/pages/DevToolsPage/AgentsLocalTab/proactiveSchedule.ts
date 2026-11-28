export type ProactiveMode = 'off' | 'hourly' | '4h' | 'daily' | 'custom'

export const PROACTIVE_MODES: { value: ProactiveMode; label: string; cron?: string }[] = [
  { value: 'off', label: 'Off', cron: '' },
  { value: 'hourly', label: 'Hourly', cron: '0 * * * *' },
  { value: '4h', label: 'Every 4h', cron: '0 */4 * * *' },
  { value: 'daily', label: 'Daily' },
  { value: 'custom', label: 'Custom' },
]

const DAILY = /^(\d{1,2}) (\d{1,2}) \* \* \*$/
const pad = (n: string) => n.padStart(2, '0')

export const normalizeCron = (cron: string) => cron.trim().split(/\s+/).join(' ')
export const browserTz = () => Intl.DateTimeFormat().resolvedOptions().timeZone

export function proactiveMode(cron: string): { mode: ProactiveMode; time?: string } {
  const text = normalizeCron(cron)
  const preset = PROACTIVE_MODES.find(m => m.cron === text)
  if (preset) return { mode: preset.value }
  const daily = DAILY.exec(text)
  if (daily && Number(daily[1]) < 60 && Number(daily[2]) < 24) return { mode: 'daily', time: `${pad(daily[2])}:${pad(daily[1])}` }
  return { mode: 'custom' }
}

export function dailyCron(time: string): string {
  const [hour, minute] = time.split(':').map(Number)
  return `${minute} ${hour} * * *`
}

export function proactiveLabel(cron: string, tz: string): string {
  const { mode, time } = proactiveMode(cron)
  const what = mode === 'hourly' ? 'hourly' : mode === '4h' ? 'every 4 h' : mode === 'daily' ? `daily at ${time}` : `on schedule ${normalizeCron(cron)}`
  const zone = tz || 'UTC'
  return zone === browserTz() ? what : `${what} (${zone})`
}
