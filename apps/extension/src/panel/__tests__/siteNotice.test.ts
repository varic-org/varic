import { describe, expect, it } from 'vitest'
import { buildIntent, connectStatus, destCard, stillUnconnected, whereLine } from '../siteNotice'
import type { SiteState } from '../siteNotice'

/**
 * The copy that says where a designer's marks are about to go.
 *
 * Tested here rather than through the panel because the panel cannot be tested at all — the
 * suite runs in Node with no renderer — and this is the module whose wrong answer is the most
 * expensive one the extension can give: a pull request opened in a repository the designer
 * did not mean to touch, on the strength of a line they read and believed.
 */
const CONNECTED: SiteState = {
  kind: 'connected',
  repo: 'acme/web-app',
  project: 'Acme Marketing',
  branch: 'develop',
  host: 'acme.com',
}
const UNCONNECTED: SiteState = { kind: 'unconnected', host: 'acme.com', origin: 'https://acme.com' }
const MOVED: SiteState = {
  kind: 'moved',
  from: 'acme.com',
  fromUrl: 'https://acme.com',
  to: 'other.example',
  marks: 3,
  dest: null,
}

describe('the header line — where you ARE', () => {
  const ROUTE = 'acme.com/pricing'

  /**
   * THIS BLOCK USED TO ASSERT THE OPPOSITE. It pinned the repository into the header, on the
   * reasoning that the destination is the fact a designer most needs. In use the URL turned
   * out to be the one wanted here, and nothing is lost by it: the card directly under this
   * line says `Opens a PR in <repo> against
   * <branch>` and is now the only place the project is named, so the two lines answer two
   * different questions instead of both answering the same one.
   */
  it('ticks a connected site, keeps the page, and leaves the repo to the card', () => {
    // "if project is connect .. it should say so" — the unconnected line has said its half in
    // words since he asked for it, so a connected site answering with a bare URL could not be
    // told apart from one nobody had checked. The tick is the affirmative; the URL stays
    // because he asked for the page here first, and the repo stays on the card because naming
    // it in both places puts it on screen twice in a 352px column.
    expect(whereLine(CONNECTED, ROUTE).text).toBe(`✓ ${ROUTE}`)
    expect(whereLine(CONNECTED, ROUTE).text).not.toContain('acme/web-app')
    expect(whereLine(CONNECTED, ROUTE).label).toContain('connected')
    expect(destCard(CONNECTED)).toContain('acme/web-app')
    // No other state claims it — a tick is a promise about the server's answer.
    expect(whereLine(UNCONNECTED, ROUTE).text).not.toContain('✓')
    expect(whereLine({ kind: 'checking' }, ROUTE).text).not.toContain('✓')
  })

  /**
   * BOTH ASSERTIONS IN THIS BLOCK ARE INVERTED, and they were written one day ago. They
   * pinned the URL into the header on a site with no project, reasoning that the red card
   * below was already doing the shouting. Open the panel on an unclaimed origin like
   * github.com and `github.com` just sits there quietly, where it should say project not
   * connected with a Connect button. The URL is the least useful thing on screen at the
   * moment the panel has bad news, because Chrome's address
   * bar is already showing it, and this row is the only element visible from BOTH screens.
   *
   * `moved` KEEPS ITS OLD ANSWER. It is not the same failure — the marks are real, the way
   * out is two controls wide, and the question is which two sites — so it stays in the card.
   */
  it('says the site has no project instead of the URL, and offers the fix', () => {
    expect(whereLine(UNCONNECTED, ROUTE).text).toBe('Project not connected')
    expect(whereLine(UNCONNECTED, ROUTE).text).not.toContain(ROUTE)
    expect(whereLine(MOVED, ROUTE).text).toBe(ROUTE)
  })

  it('carries a Connect control on the line itself, not just in the card', () => {
    const html = whereLine(UNCONNECTED, ROUTE).html
    expect(html).toContain('data-site-act="connect"')
    expect(html).toContain('>Connect</button>')
    // The sentence is the part allowed to shrink — the button is last and is `flex:none` in
    // panelChromeStyles, so an overrun eats the copy and can never eat the control.
    expect(html.endsWith('</button>')).toBe(true)
    expect(html.indexOf('Project not connected')).toBeLessThan(html.indexOf('<button'))
  })

  /**
   * THE REPAINT GUARD, asserted where it is decided rather than in the view that enforces it.
   * `panelView.site` writes `#project` only when the markup changed, and `#project` is an
   * `aria-live` region — so a line that still varied with the URL would rewrite this button
   * on every navigation of the tab, re-announcing it to a screen reader and tearing it out
   * from under a cursor that was mid-press. The state is what it varies with, and nothing else.
   */
  it('renders the same line whatever the URL does, so the button survives a repaint', () => {
    expect(whereLine(UNCONNECTED, 'acme.com/pricing')).toEqual(whereLine(UNCONNECTED, 'acme.com/a/b'))
    expect(whereLine(UNCONNECTED, ROUTE)).toEqual(whereLine(UNCONNECTED))
  })

  it('falls back to the origin host until the page has said where it is', () => {
    expect(whereLine(CONNECTED).text).toBe('✓ acme.com')
    // `moved` reports the TAB, which is `to`. `from` is where the marks came from, and the
    // card is what says so — this line is never anywhere but the page in front of you.
    expect(whereLine(MOVED).text).toBe('other.example')
  })

  /**
   * NEW SURFACE, not a new rule. The slot was written with `textContent` until the line grew
   * a control; it is `innerHTML` now, and the route in it came out of the customer's page.
   */
  it('escapes the route, which now reaches innerHTML rather than textContent', () => {
    const line = whereLine(CONNECTED, '<img onerror=alert(1)>')
    expect(line.html).not.toContain('<img')
    expect(line.html).toContain('&lt;img')
  })

  it('keeps the two states that have no URL to stand for', () => {
    // A route we never read would be the same fabrication `fernway / web-app` was: on a
    // chrome:// tab there is no page, and signed out there is nothing to say about one.
    expect(whereLine({ kind: 'signed-out' }, ROUTE).text).toBe('Not signed in')
    expect(whereLine({ kind: 'blocked' }, ROUTE).text).toBe("Varic can't run here")
  })

  it('tells a failed check from one still running, in the frames before a route lands', () => {
    // Both end in no URL; only one of them is worth waiting on.
    expect(whereLine({ kind: 'unknown' }).text).toBe("Couldn't check this site")
    expect(whereLine({ kind: 'checking' }).text).toBe('Checking this site…')
  })

  it('never leaves the whole URL to a line that is 28 characters wide', () => {
    const long = 'a-very-long-host.example.com/deeply/nested/route'
    const line = whereLine(CONNECTED, long)
    // The tick costs two of the 28, so the URL is truncated to 26 and the whole line still
    // fits the slot the header budget was measured for.
    expect(line.text.length).toBeLessThanOrEqual(28)
    expect(line.text.startsWith('✓ ')).toBe(true)
    expect(line.text.endsWith('…')).toBe(true)
    // The label is what `title` and `aria-label` get, and it is never truncated — but for a
    // connected site it is the SENTENCE, not the bare URL, because the tick is a claim and a
    // screen reader must hear the claim rather than a hostname.
    // For a connected site the label is the CLAIM, built from the state's own host and repo —
    // not the route. The route is what the visible line truncates; the label is what the tick
    // means, and a screen reader must hear the claim rather than a hostname.
    expect(line.label).toContain('acme.com')
    expect(line.label).toContain('acme/web-app')
    expect(line.label).toContain('connected')
  })
})

describe('the destination card', () => {
  it('names the project AND the branch once the site resolves', () => {
    const html = destCard(CONNECTED)
    expect(html).toContain('PR into acme/web-app')
    expect(html).toMatch(/<code id="branchName"[^>]*>develop<\/code>/)
    // The card is rewritten on every repaint, so the control has to be reachable by
    // delegation — bound by id, it would be dead one poll tick later.
    expect(html).toContain('id="chBranch" data-site-act="branch"')
  })

  it('never tells a designer a site is unclaimed — only that THEY cannot build to it', () => {
    // The 404 conflates "nobody has claimed this origin" with "a project you cannot see has",
    // deliberately: distinguishing them would leak the existence of other people's projects.
    // So the copy states the half that is true for the reader and no more.
    // The card is gone (see below), so the header's own sentence carries this now — it is
    // what `aria-label`/`title` announce, and the only place the host is named.
    const line = whereLine(UNCONNECTED)
    expect(line.label).toContain('a project you can build to')
    expect(line.label).not.toMatch(/nobody|no one|unclaimed|not claimed/i)
    expect(line.html).toContain('data-site-act="connect"')
  })

  it('draws NOTHING for a site with no project — the header already says it', () => {
    // The card went entirely. It said the same thing the header says, twelve pixels lower
    // and louder, for a state that blocks nothing: marking
    // works unconnected and only Build needs a claimed origin. `#dest` answers "where does
    // this go", and when the answer is "nowhere yet" the honest render is nothing.
    expect(destCard(UNCONNECTED)).toBe('')
    // And the states that DO have a destination still draw one — this is a removal, not a
    // silencing of the card.
    expect(destCard(CONNECTED)).toContain('acme/web-app')
    expect(destCard(MOVED)).not.toBe('')
  })

  it('presses the same act from the header line as from the card', () => {
    const acts = (html: string): string[] =>
      [...html.matchAll(/data-site-act="([^"]+)"/g)].map((m) => m[1])
    // ONE affordance now, not two. The header is the only thing offering it, so this is the
    // assertion that stops the offer disappearing entirely with the card.
    expect(acts(whereLine(UNCONNECTED).html)).toEqual(['connect'])
    expect(acts(destCard(UNCONNECTED))).toEqual([])
    expect(whereLine(UNCONNECTED).html).toContain('>Connect</button>')
    // IT OPENS A MENU NOW, NOT A TAB, and the markup has to say so for a screen reader.
    // `listbox` rather than `dialog`: it is a dropdown of projects anchored to this button,
    // and calling it a dialog would tell a screen-reader user the panel behind it is inert.
    expect(whereLine(UNCONNECTED).html).toContain('aria-haspopup="listbox"')
    // The id is what focus returns to when the sheet closes.
    expect(whereLine(UNCONNECTED).html).toContain('id="cxConnect"')
    // NO ARROW ANYWHERE HERE. In this panel `↗` means "this leaves", and Connect no longer
    // does — only the sheet's own Create row still opens a tab.
    expect(whereLine(UNCONNECTED).html).not.toContain('↗')
    // Build routes to the same place, so its label names the same next step.
    expect(buildIntent(UNCONNECTED, 2).label).toBe('Pick a project')
  })

  it('promises a retry when the check failed, and says Build still works', () => {
    expect(destCard({ kind: 'unknown' })).toContain('It will try again — Build still works.')
  })

  it('names both sites and the mark count when the marks are from somewhere else', () => {
    const html = destCard(MOVED)
    expect(html).toContain('3 marks made on acme.com')
    expect(html).toContain('this tab is on other.example')
    expect(html).toContain('data-site-act="back"')
    expect(html).toContain('Back to acme.com')
    expect(html).toContain('data-site-act="clear"')
    // NO ↗ ON THE WAY BACK: it navigates this tab, because the marks live in this tab's
    // draft and a second tab would show the right site with none of the work in it.
    expect(html).not.toContain('Back to acme.com ↗')
  })

  it('names the repository the wrong PR would land in, when it knows it', () => {
    expect(destCard({ ...MOVED, dest: { repo: 'acme/web-app' } })).toContain(
      'would open the pull request in acme/web-app',
    )
  })

  it('escapes what the page and the server sent', () => {
    // The host reaches `aria-label`/`title` on the header line — still page-controlled, and
    // `title` is set as an attribute, so it still has to be escaped.
    const line = whereLine({ ...UNCONNECTED, host: '<img onerror=alert(1)>' })
    expect(line.html).not.toContain('<img')
    expect(line.label).toContain('<img onerror=alert(1)>')
    const connected = destCard({ ...CONNECTED, repo: '<img onerror=alert(1)>' })
    expect(connected).not.toContain('<img')
    expect(connected).toContain('&lt;img')
  })
})

describe('what the Build button does about the site', () => {
  it('keeps the button live on a site with no project, and says what pressing it does', () => {
    // panel.ts's own rule: a dead button with marks behind it is the moment a designer
    // decides the tool is broken. Pressing this one re-checks and then routes them to the fix.
    // IT NAMES WHAT THE PRESS DOES NEXT, which is open the picker — not "Connect project",
    // which promised a connection the press cannot make on its own.
    expect(buildIntent(UNCONNECTED, 2)).toEqual({ label: 'Pick a project', enabled: true, reason: '' })
  })

  it('is the ONE case that refuses: marks from another site', () => {
    const intent = buildIntent(MOVED, 3)
    expect(intent.enabled).toBe(false)
    // Not a dead end: the reason is on screen and the card carries both ways out.
    expect(intent.reason).toContain('acme.com')
    expect(intent.reason).not.toBe('')
  })

  it('offers the way in rather than failing when signed out', () => {
    expect(buildIntent({ kind: 'signed-out' }, 2).label).toBe('Sign in to build')
    expect(buildIntent({ kind: 'signed-out' }, 2).enabled).toBe(true)
  })

  it('lets the count speak while a check is in flight, or after one failed', () => {
    for (const state of [{ kind: 'checking' }, { kind: 'unknown' }, CONNECTED] as SiteState[]) {
      expect(buildIntent(state, 2)).toEqual({ label: '', enabled: true, reason: '' })
    }
  })

  it('ranks blocked above moved, and moved above signed out', () => {
    // Precedence is a property of the union, not of the caller: only one state exists at a
    // time, so the ordering is asserted where it is decided — the panel never sees two.
    expect(buildIntent({ kind: 'blocked' }, 3).enabled).toBe(false)
    expect(buildIntent(MOVED, 3).enabled).toBe(false)
    expect(buildIntent({ kind: 'signed-out' }, 3).enabled).toBe(true)
  })
})

describe('claiming the site', () => {
  it('names the exact origin, because Site origins matches on the exact origin', () => {
    // "press Claim there", never "is filled in there": the panel cannot see the field, and
    // without the app the tab ends on Download.
    expect(connectStatus('https://acme.com', true)).toBe(
      'Opening varic on Site origins for https://acme.com — press Claim there. (Copied it too.)',
    )
  })

  it('still names it when the clipboard refused, so it can be read off the screen', () => {
    expect(connectStatus('https://acme.com', false)).toBe(
      'Opening varic on Site origins for https://acme.com — press Claim there.',
    )
  })

  it('says what to do next when Build found the site still unconnected', () => {
    // IT NO LONGER PROMISES A TAB. The press opens the picker in the panel, so the old line
    // would have sent the designer somewhere while a sheet was already in front of them.
    expect(stillUnconnected('acme.com')).toBe(
      "acme.com still isn't connected — pick the project it should build into.",
    )
  })
})
