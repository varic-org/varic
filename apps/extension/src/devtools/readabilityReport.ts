import type { SheetSnapshot } from './sheetSnapshot'

/**
 * How much of this page's CSS we were allowed to read, said in a sentence a designer can act
 * on — BEFORE they go and spend ten minutes in DevTools, and again after they press Capture.
 *
 * This exists because the measured rate is 31% (57 of 184 production sheets) and bimodal: 5/5
 * unreadable on stripe.com, 51/85 on linear.app. On stripe.com the DevTools diff reads ZERO
 * rules — a whole-site outage of the primary mechanism, not a degradation. Telling somebody
 * that AFTER they have done the work is telling them too late, so the report is rendered at
 * Start as well as at Capture.
 *
 * The copy is data, not markup, so a test can assert the exact sentence. Copy that drifts is
 * the kind of change nobody catches in a diff.
 */

export type ReadabilityLevel = 'all' | 'partial' | 'none'

export interface ReadabilityReport {
  level: ReadabilityLevel
  total: number
  unreadable: number
  readable: number
  declaration_count: number
  /** The sentence shown at Start. */
  before: string
  /** The sentence shown next to a capture's results. */
  after: string
  hosts: string[]
}

function hostOf(sheet: string): string {
  try {
    return new URL(sheet).host
  } catch {
    return sheet
  }
}

function hostList(hosts: string[]): string {
  if (hosts.length === 1) return hosts[0]
  if (hosts.length === 2) return `${hosts[0]} and ${hosts[1]}`
  return `${hosts.slice(0, -1).join(', ')} and ${hosts[hosts.length - 1]}`
}

export function readabilityOf(snapshot: SheetSnapshot): ReadabilityReport {
  const total = snapshot.sheets.length
  const blocked = snapshot.sheets.filter((sheet) => !sheet.readable)
  const unreadable = blocked.length
  const readable = total - unreadable
  const hosts = [...new Set(blocked.map((sheet) => hostOf(sheet.sheet)))]
  const level: ReadabilityLevel = unreadable === 0 ? 'all' : readable === 0 ? 'none' : 'partial'

  if (level === 'all') {
    return {
      level, total, unreadable, readable, hosts,
      declaration_count: snapshot.declaration_count,
      before: `Baseline taken. All ${total} stylesheets on this page are readable.`,
      after: 'Every stylesheet on this page was readable, so this is the whole picture.',
    }
  }
  if (level === 'none') {
    return {
      level, total, unreadable, readable, hosts,
      declaration_count: snapshot.declaration_count,
      // The loud one. stripe.com lands here, and "nothing changed" would be a lie.
      before:
        `We cannot read any of this page's ${total} stylesheets — ` +
        `${hostList(hosts)} serves them without the header that would let us. ` +
        'Edits to existing rules will be invisible to us here. Editing an ' +
        "element's own style attribute still works, and so do the Pick and Measure tools.",
      after:
        `We could not read a single one of this page's ${total} stylesheets, so we cannot tell ` +
        'you whether a rule changed. This is not "nothing changed" — it is "we were not ' +
        'allowed to look".',
    }
  }
  return {
    level, total, unreadable, readable, hosts,
    declaration_count: snapshot.declaration_count,
    before:
      `Baseline taken. ${unreadable} of ${total} stylesheets could not be read ` +
      `(${hostList(hosts)} serves them without the header that would let us), so edits to ` +
      'rules in those will not show up.',
    after:
      `Read ${readable} of ${total} stylesheets. Anything you changed in the other ` +
      `${unreadable} is not in this list, and we cannot tell you what it was.`,
  }
}
