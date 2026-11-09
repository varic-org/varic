// WHERE THE WORD "MCP" IS ALLOWED TO APPEAR, and nowhere else.
//
// TWO PLACES, and the split is by MOMENT. A person deciding what to add is looking for the
// word: without it, browsing connections gives no way to tell which entry is an MCP server
// and which is a plain connection. So the Sources group names it: its line, its empty
// line and its door (`groups.ts`), and the form the door opens (`ByAddressForm.tsx`). A
// person reading a row's status is not looking for it, and a term introduced in a status
// line is a term the reader now has to go and look up before they can act on the sentence
// it is in — so it never reaches a row sentence, a status, or the node inspector.
//
// The design is pulled from Anthropic's own two surfaces: Claude Code says "MCP" constantly,
// the claude.ai connectors directory never does. varic has BOTH audiences on one page, so the
// word splits by moment rather than by user.
//
// A TEST AND NOT A REVIEW CONVENTION. A convention holds for about two months: the word is
// short, it is what the feature is called internally, and every future contributor will have
// read a spec that uses it forty times. This is the only thing that survives.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, dirname, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const SRC = join(here, '../src')

// The two files that MAY say it, and why each is a place the reader is deciding what to add:
//   groups.ts         — the Sources group's line, its empty line and its door, the three
//                       strings the page shows before anything has been added.
//   ByAddressForm.tsx — the form that door opens: its title and its one line of help.
const ALLOWED = new Set([
  'pages/DevToolsPage/IntegrationsTab/groups.ts',
  'pages/DevToolsPage/IntegrationsTab/ByAddressForm.tsx',
])

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name)
    if (statSync(full).isDirectory()) walk(full, out)
    else if (/\.(ts|tsx)$/.test(full)) out.push(full)
  }
  return out
}

const FILES = walk(SRC)

test('the scan actually reads the app — a rotted walk would pass over nothing', () => {
  assert.ok(FILES.length > 100, `walked only ${FILES.length} files`)
})

test('"MCP" appears in exactly the two places it is allowed to', () => {
  const said = FILES
    .filter(f => /\bMCP\b/i.test(readFileSync(f, 'utf8')))
    .map(f => relative(SRC, f))
  const stray = said.filter(f => !ALLOWED.has(f))
  assert.deepEqual(stray, [],
    'the word "MCP" reached a file that is not the Sources door. It belongs where someone is '
    + 'deciding what to add, and in no row sentence, status or inspector form:\n  '
    + stray.join('\n  '))
})

test('the allowlist is not aspirational — every named file really does say it', () => {
  // Otherwise the test degrades into an allowlist of files nobody checks, and the day the
  // copy is reworded the guard silently protects nothing.
  for (const rel of ALLOWED) {
    assert.match(readFileSync(join(SRC, rel), 'utf8'), /\bMCP\b/,
      `${rel} is on the allowlist and no longer says "MCP" — drop it from the list`)
  }
})

test('the Sources door, line and empty line are the three strings, and nothing else in the leaf', () => {
  // The leaf owns every word each group says; only the Sources group's three may carry it.
  // A heading that said it would be read by people who never met the word.
  const leaf = [...ALLOWED].find(f => f.endsWith('/groups.ts'))
  const src = readFileSync(join(SRC, leaf), 'utf8')
  const strings = [...src.matchAll(/'([^'\n]*)'/g)].map(m => m[1]).filter(s => /\bMCP\b/.test(s))
  assert.deepEqual(strings.sort(), [
    'Add MCP server',
    'MCP servers a step can ask while it runs.',
    'No MCP servers yet.',
  ])
  assert.doesNotMatch(src, /heading:\s*'[^']*MCP/, 'a heading says it')
})

test('it never reaches a row sentence, a status, a heading or the node inspector', () => {
  // Asserted against the modules that OWN each surface rather than by grepping for the word
  // again: these are the files a sentence can come out of, and none of them is on the
  // allowlist above, so the previous test already covers them — this one says WHICH files
  // those are, so that a new sentence-producing module has to be added here and the omission
  // is visible in review.
  const owners = [
    'pages/DevToolsPage/IntegrationsTab/credentialState/verdict.ts',  // every row sentence
    'pages/DevToolsPage/IntegrationsTab/credentialState/index.ts',    // the record's states
    'pages/DevToolsPage/IntegrationsTab/catalog/entries.ts',          // every card and slot
    'pages/DevToolsPage/IntegrationsTab/RowLine.tsx',                 // the status line
    'pages/DevToolsPage/IntegrationsTab/ConnectionRow.tsx',           // a row's actions and confirm
    'pages/DevToolsPage/IntegrationsTab/ConnectionsList.tsx',         // a group's rows
    'pages/DevToolsPage/IntegrationsTab/ConnectionGroups.tsx',        // the three sections
    'pages/DevToolsPage/IntegrationsTab/BrowseDialog.tsx',            // the Browse list and its empty state
    'pages/DevToolsPage/IntegrationsTab/browse.ts',                   // its search, Connected and header rules
    'pages/DevToolsPage/IntegrationsTab/IdentityCard.tsx',            // a slot's row
    'pages/DevToolsPage/WorkflowsTab/SourcePicker.tsx',               // the node's Sources field
    'pages/DevToolsPage/WorkflowsTab/sourcesMode.ts',                 // its rows and second lines
    'pages/DevToolsPage/WorkflowsTab/formsAgent.tsx',                 // the agent node's form
  ]
  for (const rel of owners) {
    assert.ok(!ALLOWED.has(rel), `${rel} is allowlisted — it produces user-facing copy`)
    assert.doesNotMatch(readFileSync(join(SRC, rel), 'utf8'), /\bMCP\b/i, rel)
  }
})
