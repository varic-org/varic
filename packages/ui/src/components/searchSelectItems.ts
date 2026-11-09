import type { SearchSelectItem } from './SearchSelect'

/** The rows a query shows: matched on label or value, then the typed text as a row of its own
 *  when `custom` allows a value the list does not hold. */
export function shownItems(items: SearchSelectItem[], query: string,
  contains: (text: string, query: string) => boolean, custom = false): SearchSelectItem[] {
  const q = query.trim()
  if (!q) return items
  const shown = items.filter((i) => contains(i.label, q) || contains(i.value, q))
  return custom && !items.some((i) => i.value === q) ? [...shown, { value: q, label: q, endLabel: 'use this' }] : shown
}
