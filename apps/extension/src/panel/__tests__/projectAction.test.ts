import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createProjectPicker } from '../projectAction'
import type { ProjectPicker, ProjectPickerDeps } from '../projectAction'
import type { SiteState } from '../siteNotice'

/**
 * The picker's state machine, driven on a stub `chrome.runtime.sendMessage`.
 *
 * IT TOUCHES `chrome` AND NOTHING ELSE, which is the whole reason it is a separate module
 * from projectSheet.ts — `vitest.config.ts` runs the `node` environment with no renderer, so
 * everything asserted here would be covered by a real-Chrome e2e or by nothing at all.
 */

const UNCONNECTED: SiteState = { kind: 'unconnected', host: 'acme.com', origin: 'https://acme.com' }
const OTHER: SiteState = { kind: 'unconnected', host: 'beta.com', origin: 'https://beta.com' }
const CONNECTED: SiteState = {
  kind: 'connected',
  repo: 'acme/web',
  project: 'Web app',
  branch: 'main',
  host: 'acme.com',
}

const TWO = [
  { id: 1, name: 'Web app', repo: 'acme/web' },
  { id: 2, name: 'Docs', repo: 'acme/docs' },
]

let sent: { kind: string; [k: string]: unknown }[] = []
let reply: (msg: { kind: string }) => unknown
let repaints = 0
let statuses: string[] = []
let left: string[] = []
let recheckAs: SiteState = CONNECTED

function deps(): ProjectPickerDeps {
  return {
    recheck: async () => recheckAs,
    status: (line) => {
      statuses.push(line)
    },
    leave: async (kind) => {
      left.push(kind)
      return `left:${kind}`
    },
  }
}

function make(): ProjectPicker {
  return createProjectPicker(() => {
    repaints += 1
  }, deps())
}

/** Open the sheet on `state` and let the list land. */
async function opened(state: SiteState = UNCONNECTED): Promise<ProjectPicker> {
  const picker = make()
  picker.at(state)
  await picker.act('connect')
  await Promise.resolve()
  await Promise.resolve()
  picker.at(state)
  return picker
}

beforeEach(() => {
  sent = []
  repaints = 0
  statuses = []
  left = []
  recheckAs = CONNECTED
  reply = (msg) => (msg.kind === 'projects' ? { ok: true, projects: TWO } : { ok: true })
  ;(globalThis as { chrome?: unknown }).chrome = {
    runtime: {
      sendMessage: vi.fn(async (msg: { kind: string }) => {
        sent.push(msg as { kind: string })
        return reply(msg)
      }),
    },
  }
})

describe('opening and closing', () => {
  it('is closed until Connect is pressed, and asks for nothing before then', () => {
    const picker = make()
    expect(picker.at(UNCONNECTED).list.kind).toBe('closed')
    expect(sent).toHaveLength(0)
  })

  it('opens on Connect, showing loading before the list lands', async () => {
    const picker = make()
    picker.at(UNCONNECTED)
    void picker.act('connect')
    expect(picker.at(UNCONNECTED).list.kind).toBe('loading')
  })

  it('lands the list', async () => {
    const picker = await opened()
    expect(picker.at(UNCONNECTED).list).toEqual({ kind: 'ready', projects: TWO })
  })

  it('Connect toggles it shut again', async () => {
    const picker = await opened()
    await picker.act('connect')
    expect(picker.at(UNCONNECTED).list.kind).toBe('closed')
  })

  it('repaints on the press, or a second open would draw nothing', async () => {
    const picker = await opened()
    const before = repaints
    await picker.act('connect')
    expect(repaints).toBeGreaterThan(before)
  })

  it('re-reads the list on every open — the Create control makes projects', async () => {
    const picker = await opened()
    await picker.act('connect')
    await picker.act('connect')
    await Promise.resolve()
    expect(sent.filter((m) => m.kind === 'projects')).toHaveLength(2)
  })

  it('a failed list is a claim about us, never an empty account', async () => {
    reply = () => ({ ok: false, error: 'http_500', detail: 'Varic is down.' })
    const picker = await opened()
    expect(picker.at(UNCONNECTED).list).toEqual({ kind: 'failed', detail: 'Varic is down.' })
  })

  it('a thrown sendMessage is a failure, not a crash', async () => {
    reply = () => {
      throw new Error('worker asleep')
    }
    const picker = await opened()
    expect(picker.at(UNCONNECTED).list.kind).toBe('failed')
  })
})

describe('the sheet belongs to one site', () => {
  it('shuts when the site stops being unconnected', async () => {
    const picker = await opened()
    expect(picker.at(CONNECTED).list.kind).toBe('closed')
    // And stays shut when the state comes back — no project is in question any more.
    expect(picker.at(UNCONNECTED).list.kind).toBe('closed')
  })

  it('shuts on a sign-out, which is what makes an account key unnecessary', async () => {
    const picker = await opened()
    expect(picker.at({ kind: 'signed-out' }).list.kind).toBe('closed')
  })

  it('shuts and drops the list when the origin changes under an open sheet', async () => {
    const picker = await opened()
    expect(picker.at(OTHER).list.kind).toBe('closed')
  })

  it('a superseded list reply never fills the sheet it was told to drop', async () => {
    const gate: { release?: (v: unknown) => void } = {}
    reply = () => new Promise((res) => (gate.release = res))
    const picker = make()
    picker.at(UNCONNECTED)
    void picker.act('connect')
    // The designer switches tabs while the first load is still out.
    picker.at(OTHER)
    gate.release?.({ ok: true, projects: TWO })
    await Promise.resolve()
    await Promise.resolve()
    expect(picker.at(OTHER).list.kind).not.toBe('ready')
  })
})

describe('the confirm step', () => {
  it('a row press SENDS NOTHING — it asks', async () => {
    const picker = await opened()
    const before = sent.length
    const line = await picker.act('project:2')
    expect(sent).toHaveLength(before)
    // The question is in the dropdown, so no status line is written for it.
    expect(line).toBe('')
    expect(picker.at(UNCONNECTED).attach).toEqual({
      kind: 'confirming',
      project: { id: 2, name: 'Docs', repo: 'acme/docs' },
    })
  })

  it('Cancel sends nothing and puts the list back', async () => {
    const picker = await opened()
    await picker.act('project:2')
    const before = sent.length
    expect(await picker.act('project:cancel')).toBe('')
    expect(sent).toHaveLength(before)
    expect(picker.at(UNCONNECTED).attach).toEqual({ kind: 'idle' })
  })

  it('confirming with nothing pending writes nothing — an out-of-order act is inert', async () => {
    const picker = await opened()
    const before = sent.length
    expect(await picker.act('project:confirm')).toBe('')
    expect(sent).toHaveLength(before)
  })

  it('the confirm starts from the EXACT origin, never a guessed pattern', async () => {
    const picker = await opened()
    await picker.act('project:2')
    expect(picker.at(UNCONNECTED).confirmOrigin).toBe('https://acme.com')
  })

  it('sends the pattern the designer typed, not the origin it opened with', async () => {
    const picker = await opened()
    await picker.act('project:2')
    picker.at(UNCONNECTED).onConfirmOrigin('https://*.acme.com')
    await picker.act('project:confirm')
    expect(sent.at(-1)).toEqual({
      kind: 'attach-origin',
      project_id: 2,
      origin: 'https://*.acme.com',
    })
  })

  it('trims it, and falls back to the origin when it is emptied', async () => {
    const picker = await opened()
    await picker.act('project:2')
    picker.at(UNCONNECTED).onConfirmOrigin('   ')
    await picker.act('project:confirm')
    expect(sent.at(-1)?.origin).toBe('https://acme.com')
  })

  it('does not repaint on every keystroke — the modal is written once', async () => {
    const picker = await opened()
    await picker.act('project:2')
    const before = repaints
    picker.at(UNCONNECTED).onConfirmOrigin('https://*.acme.com')
    // A repaint would rewrite the modal and take the caret with it.
    expect(repaints).toBe(before)
  })

  it('the confirm names the project that was pressed, not the first in the list', async () => {
    const picker = await opened()
    await picker.act('project:2')
    const attach = picker.at(UNCONNECTED).attach
    expect(attach.kind === 'confirming' && attach.project.name).toBe('Docs')
  })
})

describe('attaching', () => {
  it('sends the origin and the pressed project, and says so on the status line', async () => {
    const picker = await opened()
    await picker.act('project:2')
    const line = await picker.act('project:confirm')
    expect(sent.at(-1)).toEqual({
      kind: 'attach-origin',
      project_id: 2,
      origin: 'https://acme.com',
    })
    expect(statuses).toContain('Connecting acme.com to Docs…')
    expect(line).toBe('acme.com now builds into Docs.')
  })

  it('closes the sheet on success', async () => {
    const picker = await opened()
    await picker.act('project:1')
    await picker.act('project:confirm')
    expect(picker.at(UNCONNECTED).list.kind).toBe('closed')
  })

  it('asks the server rather than asserting the site is connected', async () => {
    const picker = await opened()
    await picker.act('project:1')
    await picker.act('project:confirm')
    // The 201 is not the confirmation — `recheck` is.
    expect(recheckAs).toBe(CONNECTED)
  })

  it('says a 201 the recheck did not confirm, rather than claiming connected', async () => {
    recheckAs = { kind: 'unknown' }
    const picker = await opened()
    await picker.act('project:1')
    const line = await picker.act('project:confirm')
    expect(line).toContain("hasn't confirmed it yet")
  })

  it('a 409 keeps the sheet OPEN and blocks every row', async () => {
    reply = (msg) =>
      msg.kind === 'projects'
        ? { ok: true, projects: TWO }
        : { ok: false, taken: true, detail: 'already claimed by your project “X”.', mine: true }
    const picker = await opened()
    await picker.act('project:1')
    const line = await picker.act('project:confirm')
    const pick = picker.at(UNCONNECTED)
    expect(pick.list.kind).toBe('ready')
    expect(pick.attach).toEqual({
      kind: 'claimed',
      detail: 'already claimed by your project “X”.',
      mine: true,
    })
    // The same sentence goes to the status line, so it survives the sheet closing.
    expect(line).toBe('already claimed by your project “X”.')
  })

  it('carries the server’s holder flag through untouched', async () => {
    reply = (msg) =>
      msg.kind === 'projects'
        ? { ok: true, projects: TWO }
        : { ok: false, taken: true, detail: 'another Varic workspace.', mine: false }
    const picker = await opened()
    await picker.act('project:1')
    await picker.act('project:confirm')
    const attach = picker.at(UNCONNECTED).attach
    expect(attach.kind === 'claimed' && attach.mine).toBe(false)
  })

  it('refuses a second press after a 409 — the origin is claimed, not the row', async () => {
    reply = (msg) =>
      msg.kind === 'projects'
        ? { ok: true, projects: TWO }
        : { ok: false, taken: true, detail: 'taken', mine: false }
    const picker = await opened()
    await picker.act('project:1')
    await picker.act('project:confirm')
    const before = sent.length
    await picker.act('project:2')
    expect(sent).toHaveLength(before)
  })

  it('a non-409 failure leaves the rows live so a retry is a press', async () => {
    reply = (msg) =>
      msg.kind === 'projects'
        ? { ok: true, projects: TWO }
        : { ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }
    const picker = await opened()
    await picker.act('project:1')
    await picker.act('project:confirm')
    expect(picker.at(UNCONNECTED).attach).toEqual({
      kind: 'failed',
      detail: 'Could not reach Varic.',
    })
    // Pressing a row again re-opens the confirm, and THAT sends. Two presses, as designed.
    const before = sent.length
    await picker.act('project:2')
    await picker.act('project:confirm')
    expect(sent.length).toBeGreaterThan(before)
  })

  it('a row for a project the list no longer holds attaches nothing', async () => {
    const picker = await opened()
    const before = sent.length
    expect(await picker.act('project:999')).toBe('')
    expect(sent).toHaveLength(before)
  })

  it('a reply landing after the sheet closed still reaches the status line', async () => {
    const gate: { release?: (v: unknown) => void } = {}
    reply = (msg) =>
      msg.kind === 'projects'
        ? { ok: true, projects: TWO }
        : new Promise((res) => (gate.release = res))
    const picker = await opened()
    await picker.act('project:1')
    const pending = picker.act('project:confirm')
    await picker.act('connect') // Escape, mid-request
    gate.release?.({ ok: false, error: 'http_500', detail: 'Varic is down.' })
    expect(await pending).toBe('Varic is down.')
  })
})

describe('the acts that leave', () => {
  it('hands Create and Release to the site lookup, which owns the url', async () => {
    const picker = await opened()
    expect(await picker.act('project:new')).toBe('left:project:new')
    expect(await picker.act('project:release')).toBe('left:project:release')
    expect(left).toEqual(['project:new', 'project:release'])
  })

  it('returns null for an act belonging to another module, so the chain continues', async () => {
    const picker = await opened()
    expect(await picker.act('branch:main')).toBeNull()
    expect(await picker.act('back')).toBeNull()
  })
})

describe('the filter', () => {
  it('rides on the pick and repaints synchronously, since the sheet holds no state', async () => {
    const picker = await opened()
    const before = repaints
    picker.at(UNCONNECTED).onFilter('doc')
    expect(repaints).toBeGreaterThan(before)
    expect(picker.at(UNCONNECTED).filter).toBe('doc')
  })

  it('never goes to the server — the loaded list is the whole answer', async () => {
    const picker = await opened()
    const before = sent.length
    picker.at(UNCONNECTED).onFilter('doc')
    await Promise.resolve()
    expect(sent).toHaveLength(before)
  })
})
