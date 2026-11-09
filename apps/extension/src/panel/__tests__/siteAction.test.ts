import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { connectUrl, createSiteLookup } from '../siteAction'
import type { SiteResult } from '../../types/messages'
import type { SitePoint } from '../siteAction'

/**
 * R205 — a wrong name is worse than no name — as a state machine.
 *
 * Every failure this pins is a TIMING failure: a reply landing after the designer has moved
 * on, an account changing under a cached answer, a re-check that flickers the name it already
 * had. A browser would show you each of these about once a week, in a form that looks like
 * "the panel was briefly odd" rather than like a defect. So the whole lookup is driven from
 * Node with the message hop stubbed, and nothing here needs a renderer.
 */
const APP = 'https://app.varic.ai'
const OK: SiteResult = {
  ok: true,
  project_id: 4,
  project_name: 'Acme Marketing',
  github_repo: 'acme/web-app',
  default_branch: 'develop',
}
const NOT_FOUND: SiteResult = {
  ok: false,
  error: 'http_404',
  detail: 'No project is connected to this site.',
}
const DEAD: SiteResult = { ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }

let sendMessage: ReturnType<typeof vi.fn>
let create: ReturnType<typeof vi.fn>
let update: ReturnType<typeof vi.fn>

/** The local idiom: replace `chrome` wholesale, restore nothing but the absence of it. */
beforeEach(() => {
  sendMessage = vi.fn().mockResolvedValue(OK)
  create = vi.fn().mockResolvedValue({ id: 2 })
  update = vi.fn().mockResolvedValue({ id: 1 })
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    runtime: { sendMessage },
    tabs: { create, update },
  }
})

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

const flush = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0))

function at(over: Partial<SitePoint> = {}): SitePoint {
  return {
    account: 'des@acme.com',
    origin: 'https://acme.com',
    marksOrigin: '',
    marks: 0,
    ...over,
  }
}

describe('asking which project a site builds into', () => {
  it('notices a site that has JUST been connected, without closing the panel', () => {
    // REPORTED FROM A REAL SESSION: "i clicked connect added url.. came back to extension..
    // it still say connect". The cache remembered the 404 and `point()` answered from it
    // without asking again, so the one answer the designer was actively fixing was the one
    // that could never change. `connected` is still cached — a claimed origin stays claimed,
    // and that is what stops the name flickering on every panel focus.
    return (async () => {
      sendMessage.mockResolvedValue(NOT_FOUND)
      const site = createSiteLookup(() => undefined, APP)
      site.point(at())
      await flush()
      expect(site.state().kind).toBe('unconnected')
      const asked = sendMessage.mock.calls.length

      // They claim the origin in the web app and come back: same account, same origin, so
      // the key has not moved — this is exactly the repaint that used to answer from cache.
      sendMessage.mockResolvedValue(OK)
      site.point(at())
      await flush()
      expect(sendMessage.mock.calls.length).toBeGreaterThan(asked)
      expect(site.state()).toMatchObject({ kind: 'connected', repo: 'acme/web-app' })
    })()
  })

  it('does not re-ask a site it has already resolved', () => {
    return (async () => {
      const site = createSiteLookup(() => undefined, APP)
      site.point(at())
      await flush()
      const asked = sendMessage.mock.calls.length
      site.point(at())
      await flush()
      expect(sendMessage.mock.calls.length).toBe(asked)
    })()
  })

  it('sends the ORIGIN, scheme and all — never the host+path route', async () => {
    // THE TRAP THIS WHOLE FIELD EXISTS FOR. The panel's other spelling of "where am I" is
    // `acme.com/pricing`, and the backend's normalizer bails on a string with no scheme and
    // hands it straight back — so it matches no claimed origin, and every correctly connected
    // site reports as unconnected forever with nothing anywhere saying why.
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    expect(sendMessage).toHaveBeenCalledWith({ kind: 'site', origin: 'https://acme.com' })
  })

  it('paints the repository and the project default branch', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    expect(site.state()).toEqual({
      kind: 'connected',
      repo: 'acme/web-app',
      project: 'Acme Marketing',
      branch: 'develop',
      host: 'acme.com',
    })
  })

  it('is checking — never a name — in the frame the request goes out in', () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    expect(site.state()).toEqual({ kind: 'checking' })
  })

  it('reads a 404 as unconnected and everything else as not-found-out', async () => {
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at())
    await flush()
    expect(site.state().kind).toBe('unconnected')

    const other = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(DEAD)
    other.point(at())
    await flush()
    expect(other.state().kind).toBe('unknown')
  })

  it('treats a rejected message hop as not-found-out, not as no project', async () => {
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockRejectedValue(new Error('worker asleep'))
    site.point(at())
    await flush()
    expect(site.state().kind).toBe('unknown')
  })

  it('repaints when the answer lands, because the caller drew before it did', async () => {
    const repaint = vi.fn()
    const site = createSiteLookup(repaint, APP)
    site.point(at())
    expect(repaint).not.toHaveBeenCalled()
    await flush()
    expect(repaint).toHaveBeenCalled()
  })
})

describe('what is cached, and under what key', () => {
  it('keeps the name across a repeat of the same question and asks nothing', async () => {
    // This is what stops the header flickering every time the panel takes focus — which is
    // every time the designer clicks it.
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    site.point(at())
    expect(site.state().kind).toBe('connected')
    expect(sendMessage).toHaveBeenCalledTimes(1)
  })

  it('blanks the line in the same frame the ORIGIN changes, before anything is sent', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    sendMessage.mockClear()
    site.point(at({ origin: 'https://other.example' }))
    // SYNCHRONOUSLY. A repaint between here and the reply must not show acme's project
    // beside other.example's marks.
    expect(site.state()).toEqual({ kind: 'checking' })
    expect(sendMessage).toHaveBeenCalledWith({ kind: 'site', origin: 'https://other.example' })
  })

  it('blanks the line in the same frame the ACCOUNT changes', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    site.point(at({ account: 'someone.else@acme.com' }))
    expect(site.state()).toEqual({ kind: 'checking' })
  })

  it('drops the whole cache on sign-out, so the next account inherits no names', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    site.point(at({ account: undefined }))
    expect(site.state()).toEqual({ kind: 'signed-out' })
    sendMessage.mockClear()
    // Signing back in on the same origin ASKS AGAIN. A name that survived a sign-out looks
    // live while belonging to nobody.
    site.point(at())
    expect(site.state()).toEqual({ kind: 'checking' })
    expect(sendMessage).toHaveBeenCalledTimes(1)
  })

  it('never falls back to a last-known name when a check fails', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    sendMessage.mockResolvedValue(DEAD)
    site.point(at({ origin: 'https://other.example' }))
    await flush()
    expect(site.state()).toEqual({ kind: 'unknown' })
    // And the failure is not itself cached: the copy promises another try, so it takes one.
    sendMessage.mockClear()
    site.point(at({ origin: 'https://other.example' }))
    await flush()
    expect(sendMessage).toHaveBeenCalledTimes(1)
  })

  it('discards a reply whose key the designer has already left', async () => {
    // LAST WRITE BY KEY, NOT BY ARRIVAL. Two checks can be in flight across a fast tab
    // switch, and the slower one is not the older one.
    const site = createSiteLookup(() => undefined, APP)
    let releaseFirst = (_: SiteResult) => undefined as void
    sendMessage.mockImplementationOnce(
      () => new Promise<SiteResult>((resolve) => (releaseFirst = resolve)),
    )
    site.point(at())
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at({ origin: 'https://other.example' }))
    await flush()
    expect(site.state().kind).toBe('unconnected')
    releaseFirst(OK)
    await flush()
    // acme's answer must not paint over other.example, which is what the designer is on.
    expect(site.state().kind).toBe('unconnected')
  })
})

describe('states that outrank the lookup', () => {
  it('says so, and asks nothing, when signed out', () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at({ account: undefined }))
    expect(site.state()).toEqual({ kind: 'signed-out' })
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it('says so, and asks nothing, on a tab Varic cannot run on', () => {
    // No content script means no origin, and an empty origin must never be sent as a
    // question — the server would answer about nothing at all.
    const site = createSiteLookup(() => undefined, APP)
    site.point(at({ origin: '' }))
    expect(site.state()).toEqual({ kind: 'blocked' })
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it('reports marks made on another site, whatever this site resolves to', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at({ origin: 'https://other.example', marksOrigin: 'https://acme.com', marks: 3 }))
    await flush()
    expect(site.state()).toEqual({
      kind: 'moved',
      from: 'acme.com',
      fromUrl: 'https://acme.com',
      to: 'other.example',
      marks: 3,
      dest: null,
    })
  })

  it('names the destination when it already asked about that origin, and never re-asks', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    await flush()
    sendMessage.mockClear().mockResolvedValue(NOT_FOUND)
    site.point(at({ origin: 'https://other.example', marksOrigin: 'https://acme.com', marks: 1 }))
    await flush()
    const state = site.state()
    expect(state.kind === 'moved' && state.dest).toEqual({ repo: 'acme/web-app' })
    // One request, for the site in front of the designer — not a second for the one behind.
    expect(sendMessage).toHaveBeenCalledTimes(1)
  })

  it('is not moved when the marks are from here, nor when there are none', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at({ marksOrigin: 'https://acme.com', marks: 2 }))
    await flush()
    expect(site.state().kind).toBe('connected')
    site.point(at({ marksOrigin: 'https://elsewhere.example', marks: 0 }))
    expect(site.state().kind).toBe('connected')
  })
})

/**
 * THE CATCH-ALL, and the reason a raw server sentence showed up instead of a card.
 *
 * `checking` and `unknown` both leave Build live on purpose — the server is authoritative and
 * a slow lookup must never wedge the button — so the packet goes out and the refusal is the
 * first anyone hears that the origin belongs to no project. That refusal is proof, and it is
 * the one piece of proof no timing can lose.
 */
describe('a 404 from the build itself', () => {
  it('records unconnected after a lookup that FAILED, and repaints', async () => {
    const repaint = vi.fn()
    const site = createSiteLookup(repaint, APP)
    sendMessage.mockResolvedValue(DEAD)
    site.point(at())
    await flush()
    expect(site.state().kind).toBe('unknown')
    repaint.mockClear()
    site.markUnconnected()
    expect(site.state()).toEqual({
      kind: 'unconnected',
      host: 'acme.com',
      origin: 'https://acme.com',
    })
    expect(repaint).toHaveBeenCalled()
  })

  it('records it from `checking` too — the lookup need never have answered at all', () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    expect(site.state()).toEqual({ kind: 'checking' })
    site.markUnconnected()
    expect(site.state().kind).toBe('unconnected')
  })

  it('survives the re-point that the build\'s own `finally` does', () => {
    // refreshList() runs in `finally` and re-points the lookup. Held only in `base`, the red
    // card would blank back to `checking` one frame after appearing — which is why the answer
    // goes in the cache, and why nothing is asked a second time.
    const site = createSiteLookup(() => undefined, APP)
    site.point(at())
    site.markUnconnected()
    sendMessage.mockClear()
    site.point(at())
    expect(site.state().kind).toBe('unconnected')
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it('says nothing about a tab it has no origin for', () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at({ origin: '' }))
    site.markUnconnected()
    expect(site.state()).toEqual({ kind: 'blocked' })
  })
})

describe('pressing the controls', () => {
  it('re-checks past the cache, which is what Build does before it refuses', async () => {
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at())
    await flush()
    expect(site.state().kind).toBe('unconnected')
    // The designer has been to Settings in between; the answer is different now.
    sendMessage.mockResolvedValue(OK)
    expect((await site.recheck()).kind).toBe('connected')
  })

  it('no longer opens a tab on Connect — the panel has its own picker now', async () => {
    // THE BEHAVIOUR THIS FILE USED TO ASSERT IS GONE ON PURPOSE. `connect` is claimed by
    // projectAction ahead of this module in panel.ts's chain and opens the in-panel project
    // sheet; only the sheet's own `project:new` / `project:release` rows still leave. This
    // test is what stops the tab quietly coming back.
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at())
    await flush()
    expect(await site.act('connect')).toBe('')
    expect(create).not.toHaveBeenCalled()
  })

  it('copies the exact origin and opens the hand-off page with it', async () => {
    Object.defineProperty(globalThis, 'navigator', {
      value: { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } },
      configurable: true,
      writable: true,
    })
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at())
    await flush()
    const line = await site.act('project:release')
    expect(line).toContain('Site origins for https://acme.com — press Claim there.')
    expect(line).toContain('(Copied it too.)')
    expect(create).toHaveBeenCalledWith({
      url: 'https://app.varic.ai/open?tab=settings&section=siteorigins&origin=https%3A%2F%2Facme.com',
    })
  })

  it('sends the leaving acts through /open, carrying the origin once, encoded', async () => {
    // THE OLD LINK WENT TO /devtools?tab=settings. Since the desktop-only pivot (#591) the cloud
    // web build folds /devtools into /get-varic, so that tab landed on a download page and the
    // Site-origins ask was lost with it. /open is the interstitial that fires varic://open at
    // the desktop app, and the desktop parser lands a no-project link on the projects list
    // carrying tab/section/origin — so the ask survives the hop.
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at({ origin: 'https://shop.example.com' }))
    await flush()
    // BOTH LEAVING ACTS LAND ON THE SAME PAGE. `/open` with no project_id lands on the
    // projects LIST, which is where a project is created — and then carries the origin
    // through to Site origins. That is the journey for `project:new`, and for
    // `project:release` it is the honest destination too: the 409 names the holding project
    // in prose only, so the panel cannot deep-link to it.
    await site.act('project:new')
    const url = create.mock.calls[0][0].url as string
    expect(url).toBe(
      'https://app.varic.ai/open?tab=settings&section=siteorigins&origin=https%3A%2F%2Fshop.example.com',
    )
    expect(url.startsWith(`${APP}/open?`)).toBe(true)
    expect(url.match(/origin=/g)).toHaveLength(1)
    expect(connectUrl(APP, 'https://shop.example.com')).toBe(url)
    await site.act('project:release')
    expect(create.mock.calls[1][0].url).toBe(url)
  })

  it('says it is opening Varic to CREATE, which is not the same errand as releasing', async () => {
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at())
    await flush()
    expect(await site.act('project:new')).toContain('create a project')
  })

  it('carries no origin at all when there is none to carry', () => {
    expect(connectUrl(APP, '')).toBe('https://app.varic.ai/open?tab=settings&section=siteorigins')
  })

  it('still opens Settings when the clipboard refuses', async () => {
    Object.defineProperty(globalThis, 'navigator', {
      value: { clipboard: { writeText: vi.fn().mockRejectedValue(new Error('not focused')) } },
      configurable: true,
      writable: true,
    })
    const site = createSiteLookup(() => undefined, APP)
    sendMessage.mockResolvedValue(NOT_FOUND)
    site.point(at())
    await flush()
    expect(await site.act('project:release')).toContain('Opening varic on Site origins')
    expect(create).toHaveBeenCalled()
  })

  it('goes back in THIS tab, because the marks are in this tab', async () => {
    const site = createSiteLookup(() => undefined, APP)
    site.point(at({ origin: 'https://other.example', marksOrigin: 'https://acme.com', marks: 2 }))
    await site.act('back')
    expect(update).toHaveBeenCalledWith({ url: 'https://acme.com' })
    expect(create).not.toHaveBeenCalled()
  })

  /**
   * THIS TEST USED TO PIN THE OPPOSITE. It asserted that `branch` came back with "choosing a
   * branch is not built yet", which was the honest answer for exactly as long as it was true.
   * The picker landed on 2026-08-26 and claims both `branch` and `branch:<name>` in panel.ts's
   * one delegated handler, before this module is ever asked — so what this module owes now is
   * to stay out of the way rather than to answer.
   */
  it('leaves the branch controls to the picker instead of answering them', async () => {
    const site = createSiteLookup(() => undefined, APP)
    expect(await site.act('branch')).toBe('')
    expect(await site.act('branch:release/2.0')).toBe('')
    expect(create).not.toHaveBeenCalled()
    expect(update).not.toHaveBeenCalled()
  })
})
