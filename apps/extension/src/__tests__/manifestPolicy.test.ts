import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import manifest from '../../manifest.json'
import { EXTENSION_CONTRACT } from '../server'

/**
 * MV3 permissions are the extension's blast radius and the thing a Chrome Web Store review
 * reads first. They were wider than the code, and a permission that nothing uses is a
 * permission nobody will remember to remove later.
 */
describe('manifest permissions', () => {
  it('requests only what the code actually uses', () => {
    expect(manifest.permissions).toEqual(['activeTab', 'scripting', 'sidePanel', 'storage'])
  })

  /**
   * `scripting` arrived on 2026-08-22, and it earns its place rather than being convenient.
   * MV3 injects a manifest content script only into pages loaded AFTER the extension was
   * installed or reloaded, so every already-open tab is inert — during development that is
   * EVERY tab, every reload, and the symptom is identical to the feature being broken. The
   * panel injects on demand instead of asking the designer to remember a rule.
   *
   * It must stay used for exactly that. If `chrome.scripting` ever appears somewhere other
   * than the injection helper, this fails — a permission that spreads is a permission whose
   * blast radius nobody is tracking any more.
   */
  it('uses chrome.scripting in exactly one module, and only to inject the content script', () => {
    const root = dirname(dirname(fileURLToPath(import.meta.url)))
    const users = execFileSync('grep', ['-rl', 'chrome.scripting', root], { encoding: 'utf8' })
      .trim()
      .split('\n')
      .map((f) => f.slice(root.length + 1))
      .filter((f) => !f.endsWith('.test.ts') && !f.endsWith('chrome.d.ts'))
    expect(users).toEqual(['panel/ensureContentScript.ts'])
  })

  /**
   * The UI is a DOCKED PANEL, not a popup — the mock's `aside.panel`, and the only shape that
   * can show an armed mode and a change list while the designer works in the page. `sidePanel`
   * buys exactly that. The two are mutually exclusive in Chrome: an action with a
   * `default_popup` never fires `openPanelOnActionClick`, so a popup creeping back in would
   * silently take the toolbar button away from the panel.
   */
  it('ships a side panel and no popup', () => {
    expect(manifest.permissions).toContain('sidePanel')
    expect(manifest.side_panel.default_path).toBe('panel/panel.html')
    expect(manifest.action).not.toHaveProperty('default_popup')
  })

  /**
   * `activeTab` arrived on 2026-08-22 with the pixel path: crops, the loupe and the
   * Start/Capture pixel witness all need `chrome.tabs.captureVisibleTab`, which is gated on
   * it. `tabs` would also unlock it and is refused — it is standing read access to every tab
   * in the browser, where `activeTab` is granted by the designer's own click on our toolbar
   * action, covers that one tab, and lapses. This test is the thing that keeps the narrower
   * one narrow: reaching for `tabs` the next time a bitmap is inconvenient fails here.
   */
  it('requests activeTab and refuses the standing tabs grant', () => {
    expect(manifest.permissions).toContain('activeTab')
    expect(manifest.permissions).not.toContain('tabs')
  })

  // NO SERVER IS NAMED (R730): no build points anywhere, so no single server's origin is
  // granted — only the any-server grant below, plus loopback for development builds.
  it('names no server in host_permissions', () => {
    expect(manifest.host_permissions).toEqual(['https://*/*', 'http://localhost/*', 'http://127.0.0.1/*'])
  })

  // Guarded, not asserted-away: the all-sites injection model is deliberate. This test
  // exists so narrowing host_permissions is never mistaken for narrowing injection.
  // Choosing another server must not stop on Chrome's "Allow access?" dialog, so every https
  // site is granted at install (build.mjs explains why that adds no install warning). Plain
  // http stays out of host_permissions: a remote server must be https.
  it('can reach any https Varic server without a prompt (R730)', () => {
    expect(manifest.host_permissions).toContain('https://*/*')
    expect(manifest.host_permissions).not.toContain('http://*/*')
    expect('optional_host_permissions' in manifest).toBe(false)
  })

  it('lets an organisation set the server through Chrome policy, and ships that schema', () => {
    expect(manifest.storage.managed_schema).toBe('managed_schema.json')
    const schema = JSON.parse(
      readFileSync(join(dirname(dirname(fileURLToPath(import.meta.url))), '..', 'managed_schema.json'), 'utf8'),
    )
    expect(schema.properties.server.type).toBe('string')
  })

  it('still injects on all sites — that is a separate, deliberate decision', () => {
    expect(manifest.content_scripts[0].matches).toEqual(['http://*/*', 'https://*/*'])
  })
})

/**
 * A MANIFEST CAN NAME A FILE THAT IS NOT THERE, and Chrome will not say so — it silently
 * falls back to the grey puzzle piece, which is exactly the state this extension shipped in
 * until 2026-09-05: no `icons`, no `action.default_icon`, and therefore no way for anyone to
 * find Varic in a toolbar of twenty extensions. The failure is invisible from inside the code,
 * so it is asserted from outside it: the file exists, and the PNG's own header says it is the
 * size the key claims.
 */
describe('the toolbar icon', () => {
  const ICONS = join(dirname(dirname(fileURLToPath(import.meta.url))), '..', 'icons')
  // Chrome asks for exactly these: 16 is the toolbar at 1x, 32 the same at 2x, 48 the
  // extensions manager, 128 the Web Store listing. Anything it wants and cannot find it
  // scales itself, badly.
  const SIZES = ['16', '32', '48', '128']

  /** A PNG's width and height, read straight out of the IHDR chunk. */
  function pngSize(file: string): { width: number; height: number } {
    const buf = readFileSync(file)
    expect(buf.subarray(1, 4).toString('ascii'), `${file} is not a PNG`).toBe('PNG')
    return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) }
  }

  it('is declared for the browser action AND for the extension itself', () => {
    // Two different surfaces read two different keys. `icons` is the manager, the Web Store
    // and the puzzle-piece menu; `action.default_icon` is the toolbar button. Declaring one
    // and not the other leaves the extension unbranded in half the places it appears.
    expect(Object.keys(manifest.icons).sort()).toEqual([...SIZES].sort())
    expect(manifest.action.default_icon).toEqual(manifest.icons)
  })

  it.each(SIZES)('ships a real %spx PNG at the path the manifest names', (size) => {
    const declared = (manifest.icons as Record<string, string>)[size]
    expect(declared).toBe(`icons/icon-${size}.png`)
    const onDisk = join(ICONS, `icon-${size}.png`)
    expect(existsSync(onDisk), `${declared} is missing`).toBe(true)
    // A 48px file behind the "128" key is the failure nobody sees until the store listing is
    // a blur, so the bytes are asked rather than the filename trusted.
    expect(pngSize(onDisk)).toEqual({ width: Number(size), height: Number(size) })
  })
})

describe('the wire vocabulary matches the backend', () => {
  it('EXTENSION_CONTRACT equals core/release.py EXTENSION_CONTRACT (R730)', () => {
    const repoRoot = join(dirname(dirname(dirname(fileURLToPath(import.meta.url)))), '..', '..')
    const py = readFileSync(join(repoRoot, 'services/backend/core/release.py'), 'utf8')
    const served = /^EXTENSION_CONTRACT = (\d+)$/m.exec(py)?.[1]
    expect(Number(served)).toBe(EXTENSION_CONTRACT)
  })

  /**
   * These two lists drifted once and only 'region' overlapped, so every other entry the
   * extension sent took the backend's unknown-mode warning path — silently, because open
   * payloads never 400. A comment saying "keep these in sync" did not prevent it; this does.
   */
  it('CaptureMode equals devtools/extension/ingest.py KNOWN_MODES', () => {
    const repoRoot = join(dirname(dirname(dirname(fileURLToPath(import.meta.url)))), '..', '..')
    const ts = readFileSync(
      join(dirname(dirname(fileURLToPath(import.meta.url))), 'types/packet.ts'),
      'utf8',
    )
    const py = readFileSync(
      join(repoRoot, 'services/backend/devtools/extension/ingest.py'),
      'utf8',
    )
    const block = /export type CaptureMode =([\s\S]*?)\n\n/.exec(ts)
    expect(block, 'CaptureMode union not found').not.toBeNull()
    const client = new Set([...(block as RegExpExecArray)[1].matchAll(/'([a-z_]+)'/g)].map((m) => m[1]))

    const modes = /KNOWN_MODES = frozenset\(\{([^}]*)\}\)/.exec(py)
    expect(modes, 'KNOWN_MODES not found').not.toBeNull()
    const server = new Set([...(modes as RegExpExecArray)[1].matchAll(/'([a-z_]+)'/g)].map((m) => m[1]))

    expect([...client].sort()).toEqual([...server].sort())
  })
})
