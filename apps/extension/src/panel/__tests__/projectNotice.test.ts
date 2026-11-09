import { describe, expect, it } from 'vitest'
import {
  CREATE_ACT,
  RELEASE_ACT,
  confirmFrame,
  cursorAt,
  projectAct,
  projectInAct,
  sheetFrame,
  sheetRows,
} from '../projectNotice'
import type { AttachState, ProjectPick, ProjectRow } from '../projectNotice'

const P = (id: number, name: string, repo = ''): ProjectRow => ({ id, name, repo })

function pick(over: Partial<ProjectPick> = {}): ProjectPick {
  return {
    list: { kind: 'ready', projects: [P(1, 'Web app', 'acme/web-app')] },
    attach: { kind: 'idle' },
    origin: 'https://acme.com',
    confirmOrigin: 'https://acme.com',
    onConfirmOrigin: () => undefined,
    filter: '',
    onFilter: () => undefined,
    ...over,
  }
}

describe('the act wire format', () => {
  it('round-trips an id', () => {
    expect(projectInAct(projectAct(42))).toBe(42)
  })

  it('does not read the two sentinels as a project', () => {
    // THE WHOLE REASON FOR THE DIGITS-ONLY TEST. They share the `project:` prefix on purpose,
    // and a project called `new` must not be what `project:new` means.
    expect(projectInAct(CREATE_ACT)).toBeNull()
    expect(projectInAct(RELEASE_ACT)).toBeNull()
  })

  it('ignores another module’s act', () => {
    expect(projectInAct('branch:main')).toBeNull()
    expect(projectInAct('connect')).toBeNull()
  })

  it('refuses a non-numeric id rather than coercing it', () => {
    expect(projectInAct('project:1e3')).toBeNull()
    expect(projectInAct('project:')).toBeNull()
    expect(projectInAct('project:-1')).toBeNull()
  })
})

describe('the frame', () => {
  it('is stripped to a menu — no heading, no close control, no origin line', () => {
    // All three were inherited from the bottom sheet and made it read as an anchored panel
    // rather than a dropdown. The origin now lives in the confirm modal, which is the moment
    // it matters: nothing is written from this list, a row press only asks.
    const html = sheetFrame('https://acme.com')
    expect(html).not.toContain('psTitle')
    expect(html).not.toContain('psClose')
    expect(html).not.toContain('ps-sub')
  })

  it('is still just the two controls and the rows box', () => {
    const html = sheetFrame('https://acme.com')
    expect(html).toContain('id="psNew"')
    expect(html).toContain('id="psFilter"')
    expect(html).toContain('id="psRows"')
  })

  it('puts the Create control outside the rows container', () => {
    // If it were inside #psRows it would be an option, and type-then-Enter on a filter that
    // matched nothing would open a browser tab.
    const html = sheetFrame('https://acme.com')
    const create = html.indexOf('id="psNew"')
    const rows = html.indexOf('id="psRows"')
    expect(create).toBeGreaterThan(-1)
    expect(create).toBeLessThan(rows)
  })

  it('puts the Create control above the filter', () => {
    const html = sheetFrame('https://acme.com')
    expect(html.indexOf('id="psNew"')).toBeLessThan(html.indexOf('id="psFilter"'))
  })

  it('is a MENU, not a modal — no dialog role and no dimmed backdrop', () => {
    const html = sheetFrame('https://acme.com')
    // Both were the bottom sheet's semantics, inherited from the branch picker. A dropdown
    // anchored to its own button is a combobox and its listbox; `aria-modal` would claim the
    // panel behind it is inert, which it is not.
    expect(html).not.toContain('role="dialog"')
    expect(html).not.toContain('aria-modal')
    // The outside-press layer is still there, but transparent — a catcher, not a scrim.
    expect(html).toContain('ps-catch')
    expect(html).not.toContain('bs-scrim')
  })

  it('still keeps the list out of the aria-live header — combobox + listbox', () => {
    const html = sheetFrame('https://acme.com')
    expect(html).toContain('role="combobox"')
    expect(html).toContain('aria-controls="psRows"')
  })
})

describe('the rows', () => {
  it('draws nothing at all when closed', () => {
    expect(sheetRows(pick({ list: { kind: 'closed' } }))).toBe('')
  })

  it('says it is reading rather than showing an empty list', () => {
    expect(sheetRows(pick({ list: { kind: 'loading' } }))).toContain('Reading your projects')
  })

  it('keeps a failure a claim about us, and says the marks survive', () => {
    const html = sheetRows(pick({ list: { kind: 'failed', detail: 'Could not reach Varic.' } }))
    expect(html).toContain('Could not reach Varic.')
    expect(html).toContain('the marks are kept')
    // NEVER "you have no projects" — that is a claim about the account.
    expect(html).not.toContain("don't have a project")
  })

  it('an empty ready IS an answer, and points at the Create control', () => {
    const html = sheetRows(pick({ list: { kind: 'ready', projects: [] } }))
    expect(html).toContain("don't have a project yet")
  })

  it('names the repo so two projects with one name are still distinguishable', () => {
    const html = sheetRows(
      pick({
        list: {
          kind: 'ready',
          projects: [P(1, 'Marketing site', 'acme/eu'), P(2, 'Marketing site', 'acme/us')],
        },
      }),
    )
    expect(html).toContain('acme/eu')
    expect(html).toContain('acme/us')
    expect(html).toContain('data-site-act="project:1"')
    expect(html).toContain('data-site-act="project:2"')
  })

  it('says so rather than hiding a project that has no repo', () => {
    const html = sheetRows(pick({ list: { kind: 'ready', projects: [P(7, 'Local only')] } }))
    expect(html).toContain('no repo')
    expect(html).toContain('data-site-act="project:7"')
  })

  it('filters on the name and on the repo', () => {
    const list = {
      kind: 'ready' as const,
      projects: [P(1, 'Web app', 'acme/web'), P(2, 'Docs', 'acme/handbook')],
    }
    expect(sheetRows(pick({ list, filter: 'docs' }))).toContain('project:2')
    expect(sheetRows(pick({ list, filter: 'docs' }))).not.toContain('project:1"')
    expect(sheetRows(pick({ list, filter: 'handbook' }))).toContain('project:2')
  })

  it('a filter that matches nothing offers the two ways out, without a positional word', () => {
    const html = sheetRows(pick({ filter: 'zzz' }))
    expect(html).toContain('No project matches “zzz”')
    expect(html).toContain('Create a project, or clear the filter')
    expect(html).not.toContain('above')
  })

  it('escapes what was typed back into the no-match sentence', () => {
    expect(sheetRows(pick({ filter: '<img src=x>' }))).not.toContain('<img src=x>')
  })

  it('never draws aria-current — an unconnected site has no project in use', () => {
    expect(sheetRows(pick())).not.toContain('aria-current')
  })
})

describe('while an attach is in flight', () => {
  const sending: AttachState = { kind: 'sending', projectId: 1 }
  const two = {
    kind: 'ready' as const,
    projects: [P(1, 'Web app', 'acme/web'), P(2, 'Docs', 'acme/docs')],
  }

  it('the pressed row is busy and lit, its neighbours merely disabled', () => {
    const html = sheetRows(pick({ list: two, attach: sending }))
    expect(html).toContain('aria-busy="true"')
    expect(html).toContain('<span class="spin q">')
    // The one that is working must not look like the ones that are unavailable.
    const rows = html.split('<button').filter((s) => s.includes('bp-row'))
    expect(rows[0]).toContain('aria-busy="true"')
    expect(rows[1]).toContain('aria-disabled="true"')
    expect(rows[1]).not.toContain('aria-busy')
  })
})

describe('the failure block', () => {
  it('a 409 on the caller’s own project offers the release, and kills every row', () => {
    const html = sheetRows(
      pick({
        attach: {
          kind: 'claimed',
          detail: 'https://acme.com is already claimed by your project “Web app”.',
          mine: true,
        },
      }),
    )
    expect(html).toContain('role="alert"')
    expect(html).toContain('already claimed by your project')
    expect(html).toContain('Until then no project here can take it.')
    expect(html).toContain(`data-site-act="${RELEASE_ACT}"`)
    expect(html).toContain('aria-disabled="true"')
  })

  it('a 409 from an invisible workspace names the contradiction and offers NO control', () => {
    const html = sheetRows(
      pick({
        attach: {
          kind: 'claimed',
          detail: 'https://acme.com is already claimed by another Varic workspace.',
          mine: false,
        },
      }),
    )
    expect(html).toContain('It is not one of the projects below')
    // A release the designer cannot perform is a dead end wearing a button.
    expect(html).not.toContain(RELEASE_ACT)
    expect(html).toContain('aria-disabled="true"')
  })

  it('any other failure leaves the rows live, because pressing again IS the retry', () => {
    const html = sheetRows(pick({ attach: { kind: 'failed', detail: 'Could not reach Varic.' } }))
    expect(html).toContain('Nothing changed. Press a project to try again.')
    expect(html).not.toContain('aria-disabled="true"')
  })

  it('escapes a server sentence rather than trusting it', () => {
    const html = sheetRows(
      pick({ attach: { kind: 'claimed', detail: '<script>x</script>', mine: false } }),
    )
    expect(html).not.toContain('<script>')
  })

  it('the block is drawn above the rows, so it cannot be scrolled past unnoticed', () => {
    const html = sheetRows(pick({ attach: { kind: 'failed', detail: 'nope' } }))
    expect(html.indexOf('ps-err')).toBeLessThan(html.indexOf('bp-row'))
  })
})

describe('the keyboard cursor', () => {
  it('an unanchored cursor is the top match', () => {
    expect(cursorAt([7, 8, 9], -1)).toBe(0)
  })

  it('follows the project it was on across a re-render', () => {
    expect(cursorAt([7, 8, 9], 9)).toBe(2)
    expect(cursorAt([9, 7, 8], 9)).toBe(0)
  })

  it('falls back to the top when the anchored project is filtered away', () => {
    expect(cursorAt([7, 8], 9)).toBe(0)
  })
})


describe('the confirm modal', () => {
  const project = P(1, 'Web app', 'acme/web-app')

  it('is a REAL dialog, with a scrim — unlike the menu', () => {
    const html = confirmFrame('https://acme.com', project)
    // Honest here in a way it never was for the menu: while this is up there genuinely is
    // nothing else to do.
    expect(html).toContain('role="dialog"')
    expect(html).toContain('aria-modal="true"')
    expect(html).toContain('ps-scrim')
  })

  it('names BOTH halves of the write — the origin and the project', () => {
    const html = confirmFrame('https://acme.com', project)
    expect(html).toContain('acme.com')
    expect(html).toContain('Web app')
  })

  it('puts the origin in an EDITABLE field, pre-filled with the exact one', () => {
    // The safe thing is the default; a wildcard is a deliberate edit.
    const html = confirmFrame('https://acme.com', project)
    expect(html).toContain('id="psOrigin"')
    expect(html).toContain('value="https://acme.com"')
  })

  it('says how to widen it, since one deploy is rarely one origin', () => {
    const html = confirmFrame('https://acme.com', project)
    expect(html).toContain('https://*.example.com')
  })

  it('renders a pattern the designer already typed, not the origin it started from', () => {
    expect(confirmFrame('https://*.example.com', project)).toContain('value="https://*.example.com"')
  })

  it('escapes a value that carries markup, since it is echoed into an attribute', () => {
    const html = confirmFrame('https://a" onfocus="x', project)
    expect(html).not.toContain('onfocus="x"')
  })

  it('carries the repo, because two projects may share a name', () => {
    expect(confirmFrame('https://acme.com', project)).toContain('acme/web-app')
  })

  it('says plainly what cannot be undone from here', () => {
    const html = confirmFrame('https://acme.com', project)
    expect(html).toContain('can connect')
    expect(html).toContain('not disconnect')
  })

  it('offers exactly two acts, with Cancel first in the DOM so Tab reaches it first', () => {
    const html = confirmFrame('https://acme.com', project)
    expect(html).toContain('data-site-act="project:cancel"')
    expect(html).toContain('data-site-act="project:confirm"')
    expect(html.indexOf('project:cancel')).toBeLessThan(html.indexOf('project:confirm'))
  })

  it('escapes a project name that carries markup', () => {
    expect(confirmFrame('https://acme.com', P(2, '<script>x</script>', ''))).not.toContain(
      '<script>',
    )
  })

  it('escapes an origin that carries markup', () => {
    expect(confirmFrame('https://a"><script>x</script>.com', project)).not.toContain('<script>')
  })

  it('falls back to a phrase when the project has no name', () => {
    expect(confirmFrame('https://acme.com', P(3, '', ''))).toContain('this project')
  })

  it('the menu draws nothing at all while it is up — the modal replaced the host', () => {
    expect(sheetRows(pick({ attach: { kind: 'confirming', project } }))).toBe('')
  })

  it('is not reachable as a project id — the two acts are sentinels', () => {
    expect(projectInAct('project:confirm')).toBeNull()
    expect(projectInAct('project:cancel')).toBeNull()
  })
})
