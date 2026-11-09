// A fenced ```chart block renders a CHART, and tables keep rendering (GENERAL_CHAT_SPLIT_PLAN
// Phase 4, D3a — R411 proposal).
//
// SOURCE-TEXT assertions, said plainly: AnswerMarkdown is a React component over
// react-markdown, this app has no component runner (rulebook: vitest is apps/extension only),
// and the routing decision — which renderer a `language-chart` code block reaches — is a
// literal in the components map. So the cheapest honest check is that the map names the
// chart language, hands it to ChartBlock, that ChartBlock exists and draws with recharts
// (installed, unused until now), and that the table renderers did not go with the change.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const MD = readFileSync(join(CHAT, 'AnswerMarkdown.tsx'), 'utf8')
const CHART = join(CHAT, 'ChartBlock.tsx')

test('a ```chart fence is routed to ChartBlock, and tables still render through the same map', () => {
  // LAZY, deliberately: chat is the landing page and recharts is ~97 kB gzipped, which
  // every person would otherwise pay on every load for a block most answers do not carry.
  // So this asserts the dynamic import, not a static one — a static import here is the
  // regression, and it is invisible to every other test in this repo.
  assert.match(MD, /lazy\(\(\) => import\('\.\/ChartBlock'\)/, 'ChartBlock is not lazily imported')
  assert.doesNotMatch(MD, /^import \{[^}]*ChartBlock[^}]*\} from/m, 'ChartBlock is imported eagerly')
  assert.match(MD, /<Suspense\b/, 'a lazily imported chart has no fallback while it arrives')
  assert.match(MD, /language-chart/, 'the chart language is not recognised')
  assert.match(MD, /<ChartBlock\b/, 'a chart fence is never rendered as a ChartBlock')
  // The table treatment (remark-gfm) is the other rich output and must survive.
  for (const key of ['table', 'th', 'td']) {
    assert.match(MD, new RegExp(`\\b${key}: \\(`), `the ${key} renderer left the map`)
  }
})

test('ChartBlock exists and draws with recharts', () => {
  assert.ok(existsSync(CHART), 'ChatTab/ChartBlock.tsx does not exist')
  const src = readFileSync(CHART, 'utf8')
  assert.match(src, /from 'recharts'/, 'ChartBlock does not draw with recharts')
})
