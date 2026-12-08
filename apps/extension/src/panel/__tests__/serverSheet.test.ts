import { describe, expect, it } from 'vitest'
import { choiceFor } from '../../server'
import { SHELL_HTML } from '../panelShell'
import { serverControlHtml, serverControlLabel, serverSheetHtml } from '../serverSheet'
import { serverSetupHtml } from '../serverSetup'

/** R730: the header always names the server by its host and says, in words, whether it can change. */
describe('the server row', () => {
  const open = choiceFor('https://varic.acme.example')
  const locked = choiceFor('https://varic.corp.example', true)

  it('sits under the header, outside .ph, so it spans the panel', () => {
    const ph = SHELL_HTML.indexOf('<div class="ph">')
    const row = SHELL_HTML.indexOf('<button class="srv" id="serverBtn" aria-haspopup="dialog">')
    expect(row).toBeGreaterThan(SHELL_HTML.indexOf('</div>', SHELL_HTML.indexOf('id="authBtn"')))
    expect(row).toBeLessThan(SHELL_HTML.indexOf('id="listScreen"'))
    expect(ph).toBeLessThan(row)
  })

  it('names the host and offers Change', () => {
    const html = serverControlHtml(open)
    expect(html).toContain('<span class="h" id="serverHost">varic.acme.example</span>')
    expect(html).toContain('>Change<')
    expect(serverControlLabel(open)).toBe('Server: varic.acme.example, change server')
  })

  it('locked: names the host and who set it, and offers no Change', () => {
    const html = serverControlHtml(locked)
    expect(html).toContain('<span class="h" id="serverHost">varic.corp.example</span>')
    expect(html).toContain('Set by your organisation')
    expect(html).not.toContain('Change')
    expect(serverControlLabel(locked)).toBe('Server: varic.corp.example, set by your organisation')
  })

  it('escapes the host', () => {
    const html = serverControlHtml({ ...open, label: '<img onerror=x>' })
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img onerror=x&gt;')
  })
})

/** R730: no build has a default server, so the sheet's way out is Disconnect, not "Back to …". */
describe('the server sheet', () => {
  it('offers Disconnect and no way back to a default', () => {
    const html = serverSheetHtml(choiceFor('https://varic.acme.example'))
    expect(html).toContain('id="svOff"')
    expect(html).toContain('>Disconnect<')
    expect(html).not.toContain('Back to')
  })

  it('locked: offers neither a field nor Disconnect', () => {
    const html = serverSheetHtml(choiceFor('https://varic.corp.example', true))
    expect(html).not.toContain('id="svIn"')
    expect(html).not.toContain('id="svOff"')
  })
})

/** R730: a fresh install's whole panel is one step — name your server. */
describe('the first-run screen', () => {
  const html = serverSetupHtml()

  it('asks for the server and nothing else', () => {
    expect(html).toContain('Connect to your Varic server')
    expect(html).toContain('<label class="sv-lbl" for="svIn">Server address</label>')
    expect(html).toContain('id="svGo" type="submit">Connect<')
    expect(html).not.toContain('authBtn')
    expect(html).not.toContain('serverBtn')
  })

  it('suggests no server — the field starts empty', () => {
    expect(html).not.toMatch(/id="svIn"[^>]*value=/)
  })
})
