import { describe, expect, it } from 'vitest'
import { privilegedLeaks } from '../bundleGuard.js'

const CONTENT = 'src/content/contentScript.ts'

type Outputs = Record<string, { entryPoint?: string; inputs: Record<string, unknown> }>

function metafile(inputs: string[], extra: Outputs = {}) {
  const outputs: Outputs = {
    'dist/content/contentScript.js': {
      entryPoint: CONTENT,
      inputs: Object.fromEntries(inputs.map((i) => [i, {}])),
    },
    'dist/background/serviceWorker.js': {
      entryPoint: 'src/background/serviceWorker.ts',
      inputs: { 'src/background/auth.ts': {}, 'src/background/serviceWorker.ts': {} },
    },
    ...extra,
  }
  return { outputs }
}

describe('token boundary', () => {
  it('passes a content bundle built only from unprivileged modules', () => {
    const leaks = privilegedLeaks(
      metafile([CONTENT, 'src/packet/packetDraft.ts', 'src/types/messages.ts']),
      [CONTENT],
    )
    expect(leaks).toEqual([])
  })

  it('fails the build when the content bundle pulls in the token module', () => {
    const leaks = privilegedLeaks(metafile([CONTENT, 'src/background/auth.ts']), [CONTENT])
    expect(leaks).toEqual([
      { output: 'dist/content/contentScript.js', input: 'src/background/auth.ts' },
    ])
  })

  it('does not flag the service worker, which is allowed to hold the token', () => {
    expect(privilegedLeaks(metafile([CONTENT]), [CONTENT])).toEqual([])
  })

  // ── the guard's OWN failure mode ────────────────────────────────────────
  // PROVEN 2026-08-21: spelling the entry point './src/content/contentScript.ts' — a bare
  // './' prefix — while a real leak was present gave BUILD EXIT=0 with the token shipped
  // into the page bundle. Silent pass is the worst failure available to the one structural
  // control protecting the credential, so these three assert that it cannot happen quietly.
  it('accepts a ./-prefixed spelling of the same entry point', () => {
    const leaks = privilegedLeaks(metafile([CONTENT, 'src/background/auth.ts']), [`./${CONTENT}`])
    expect(leaks).toEqual([
      { output: 'dist/content/contentScript.js', input: 'src/background/auth.ts' },
    ])
  })

  it('throws rather than passing when an entry point matches no emitted bundle', () => {
    expect(() =>
      privilegedLeaks(metafile([CONTENT, 'src/background/auth.ts']), ['src/content/typo.ts']),
    ).toThrow(/checked nothing/)
  })

  it('throws when asked to guard nothing at all', () => {
    expect(() => privilegedLeaks(metafile([CONTENT]), [])).toThrow(/nothing was guarded/)
  })

  // The other half of B: a SECOND content script must be checked too. Deriving the list
  // from manifest.json (build.mjs) is what makes it appear here at all; this asserts the
  // guard then actually looks at it rather than stopping at the first match.
  it('checks every page-injected entry, not just the first', () => {
    const two = metafile([CONTENT], {
      'dist/content/second.js': {
        entryPoint: 'src/content/second.ts',
        inputs: { 'src/content/second.ts': {}, 'src/background/auth.ts': {} },
      },
    })
    expect(privilegedLeaks(two, [CONTENT, 'src/content/second.ts'])).toEqual([
      { output: 'dist/content/second.js', input: 'src/background/auth.ts' },
    ])
  })
})

describe('which bundles are guarded', () => {
  /**
   * THE PANEL IS GUARDED TOO, and it was not.
   *
   * The guard ran against the page-injected entry points alone, so `dist/panel/panel.js`
   * was never checked — and the panel was importing `src/background/tabSessions` the whole
   * time. Nothing leaked (that module reaches only `chrome.storage.session`), which is
   * exactly why it survived: the control exists so that safety is not re-argued per import,
   * and an unchecked bundle turns every future import into an argument.
   *
   * Asserted against the guard's own behaviour rather than against a list in build.mjs: a
   * test that restated the list would pass whatever the list said.
   */
  const panelPullingBackground = {
    outputs: {
      'dist/panel/panel.js': {
        entryPoint: 'src/panel/panel.ts',
        inputs: { 'src/panel/sessionController.ts': {}, 'src/background/tabSessions.ts': {} },
      },
      'dist/content/contentScript.js': {
        entryPoint: 'src/content/contentScript.ts',
        inputs: { 'src/content/contentScript.ts': {} },
      },
    },
  }

  it('reports the panel when it reaches into src/background/', () => {
    const leaks = privilegedLeaks(panelPullingBackground, [
      'src/content/contentScript.ts',
      'src/panel/panel.ts',
    ])
    expect(leaks.map((l) => l.input)).toEqual(['src/background/tabSessions.ts'])
  })

  it('MISSES it when the panel is not named — the defect this pins', () => {
    const leaks = privilegedLeaks(panelPullingBackground, ['src/content/contentScript.ts'])
    expect(leaks).toEqual([])
  })

  it('refuses to pass silently when an entry point it was told to check is not built', () => {
    expect(() =>
      privilegedLeaks(panelPullingBackground, ['src/panel/panel.ts', 'src/nope/missing.ts']),
    ).toThrow(/missing\.ts/)
  })
})
