// A link in rendered markdown (a chat answer, the setup runbook and thread, a rulebook).
// The text is model output, so where its links go is not ours to trust: one that leaves the
// app opens OUTSIDE it (`target="_blank"`, which the desktop shell turns into the user's
// browser and a browser into a new tab) and never takes the app's own window; one inside the
// app stays a plain link.
//
// The leaf (utils/externalLink.ts) is import-free and EXECUTED here. The wiring claims are
// source assertions — this app has no component test runner.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'markdown-link-test-')), 'externalLink.mjs')
writeFileSync(file, transformSync(read('../src/utils/externalLink.ts'), { loader: 'ts', format: 'esm' }).code)
const { leavesApp } = await import(file)

const APP = 'http://127.0.0.1:5000'

test('a link to another site leaves the app', () => {
  const out = [
    'https://evil.example/steal', 'http://evil.example/', 'https://github.com/acme/app/pull/7', '//evil.example/x',
    'http://127.0.0.1:5001/', 'http://localhost:5000/', 'https://127.0.0.1:5000/', 'http://127.0.0.1:5000@evil.example/',
    'mailto:a@example.com', 'varic://open?project_id=3', 'HTTPS://EVIL.EXAMPLE/',
  ]
  for (const href of out) assert.equal(leavesApp(href, APP), true, href)
})

test('a link inside the app does not', () => {
  for (const href of ['/devtools?project_id=3', '#heading', '?tab=chat', 'docs/readme', `${APP}/devtools`, '', undefined]) {
    assert.equal(leavesApp(href, APP), false, String(href))
  }
})

test('the same rule on the hosted site: its own origin is inside, everything else is out', () => {
  assert.equal(leavesApp('https://app.varic.ai/devtools', 'https://app.varic.ai'), false)
  assert.equal(leavesApp(`${APP}/devtools`, 'https://app.varic.ai'), true)
})

test('a link that leaves opens outside the window; one that stays is a plain link', () => {
  const link = read('../src/design-system/components/MarkdownLink.tsx')
  assert.match(link, /leavesApp\(href, window\.location\.origin\)/)
  assert.match(link, /\? \{ target: '_blank', rel: 'noopener noreferrer' \} : \{\}/)
})

test('every markdown surface that draws model or repository text uses it', () => {
  const maps = [
    '../src/pages/DevToolsPage/ChatTab/AnswerMarkdown.tsx', // chat answers, the setup runbook and thread, the plan pane
    '../src/pages/DevToolsPage/ChatTab/MessageBubble.tsx',
    '../src/pages/DevToolsPage/ChatTab/CompactDivider.tsx',
    '../src/pages/DevToolsPage/RulebookTab.tsx',
  ]
  for (const rel of maps) assert.match(read(rel), /\ba: MarkdownLink,/, rel)
  for (const rel of ['../src/pages/DevToolsPage/HowToRunTab/SetupThreadView.tsx', '../src/pages/DevToolsPage/HowToRunTab/SetupRunbookCard.tsx']) {
    assert.match(read(rel), /import \{ AnswerMarkdown \} from '\.\.\/ChatTab\/AnswerMarkdown'/, rel)
  }
})
