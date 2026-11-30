/**
 * THE UI MUST NOT OFFER A CAPABILITY THE SELECTED MODEL CANNOT DELIVER (R257).
 *
 * The composer's attach control had exactly one condition — `showAttach={isLocal}` —
 * which is the SURFACE (cloud has no attachment serve route) and says nothing about the
 * model. Ten models are selectable; four of them declare `images`. So on six, the
 * paperclip, the "+" menu's "Attach file…", paste and drop all accepted a screenshot
 * that the runner's Gemini adapter then dropped inside the runner — after the turn was
 * paid for, reported through a status channel preview hardcodes to None.
 *
 * The fix is a policy, not a hidden button: TEXT rides into the prompt on every dialect
 * (`llm/codex_call.py` folds text blocks into the prompt),
 * so the control keeps doing the half it can genuinely do, and the IMAGE half is refused
 * by name at pick/paste/drop time.
 *
 * ASSERTED AGAINST THE REAL CATALOG, not a fixture — `services/model_catalog.json` is
 * the single source of truth both servers generate from, so a model that gains or loses
 * `images` moves this suite with it and nobody has to remember.
 *
 *     cd apps/frontend && npm test
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import family from '../test-support/chat_family.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const CHAT_DIR = join(here, '../src/pages/DevToolsPage/ChatTab')
const {
  attachPolicy, partitionByPolicy, isImageFile, imagesOffNote, imagesRefusedNote,
  TEXT_ACCEPT, IMAGE_ACCEPT,
} = family

const catalog = JSON.parse(
  readFileSync(join(here, '../../../services/model_catalog.json'), 'utf8'))
const selectable = catalog.models.filter(m => m.selectable)
// A CatalogModel as toCatalogModels() would mint it — the two fields the policy reads.
const asRow = m => ({ ...m, capabilities: m.capabilities ?? [] })

test('the catalog is reachable, and the blind branch keeps real coverage', () => {
  // Guard the guard. A catalog that failed to load would make every case below pass
  // while asserting nothing. This USED to demand the catalog split both ways — that
  // world ended 2026-09-05, when real image runs on both pinned CLIs earned `images`
  // on every selectable row. The refuse branch is a permanent behaviour (a future
  // blind row, an image-less local model), so it is pinned below on a synthetic row
  // instead of demanding the vendors stay partially blind forever.
  assert.ok(selectable.length >= 10, `only ${selectable.length} selectable rows`)
  const withImages = selectable.filter(m => (m.capabilities ?? []).includes('images'))
  assert.ok(withImages.length > 0, 'no row declares images')
})

// The synthetic blind row: every refuse-branch case the per-row loop would have hit
// when the catalog still carried one, exercised with the loop's own assertions.
const BLIND = { id: 'blind-synthetic', name: 'Blind Synthetic', capabilities: [], selectable: true }

test('a blind row: the policy refuses images, offers text, and names the row', () => {
  const p = attachPolicy(asRow(BLIND))
  assert.equal(p.images, false)
  assert.ok(!p.accept.includes(IMAGE_ACCEPT), p.accept)
  assert.ok(p.accept.includes(TEXT_ACCEPT), p.accept)
  assert.equal(p.note, imagesOffNote(BLIND.name))
  assert.ok(p.note.includes(BLIND.name), p.note)
})

test('a blind row: paste and drop are refused by name, never swallowed', () => {
  const p = attachPolicy(asRow(BLIND))
  const files = [
    { name: 'shot.png', type: 'image/png' },
    { name: 'trace.log', type: '' },
    { name: 'notes.md', type: 'text/markdown' },
  ]
  const { accepted, refused } = partitionByPolicy(files, p)
  assert.deepEqual(refused.map(f => f.name), ['shot.png'])
  assert.deepEqual(accepted.map(f => f.name), ['trace.log', 'notes.md'])
  const said = imagesRefusedNote(BLIND.name, refused.length, false)
  assert.ok(said.includes(BLIND.name), said)
  assert.ok(/\b1 image\b/.test(said), said)
})

for (const m of selectable) {
  const declares = (m.capabilities ?? []).includes('images')
  test(`${m.id}: the policy follows the catalog, not the surface`, () => {
    const p = attachPolicy(asRow(m))
    assert.equal(p.images, declares, `${m.name} declares ${m.capabilities}`)
    // The OS picker must not even OFFER an image on a row that cannot read one.
    assert.equal(p.accept.includes(IMAGE_ACCEPT), declares, p.accept)
    // Text is never refused: both non-claude runners fold text blocks into the prompt.
    assert.ok(p.accept.includes(TEXT_ACCEPT), p.accept)
  })

  test(`${m.id}: absence carries a reason, and it names the model`, () => {
    const p = attachPolicy(asRow(m))
    if (declares) {
      assert.equal(p.note, null, 'a model that CAN take images must say nothing')
      return
    }
    // The picker's voice: a fact, naming the row, never a disabled control.
    assert.equal(p.note, imagesOffNote(m.name))
    assert.ok(p.note.includes(m.name), p.note)
  })

  test(`${m.id}: paste and drop are refused by name, never swallowed`, () => {
    const p = attachPolicy(asRow(m))
    const files = [
      { name: 'shot.png', type: 'image/png' },
      { name: 'trace.log', type: '' },
      { name: 'notes.md', type: 'text/markdown' },
    ]
    const { accepted, refused } = partitionByPolicy(files, p)
    if (declares) {
      assert.equal(refused.length, 0)
      assert.equal(accepted.length, 3)
      return
    }
    assert.deepEqual(refused.map(f => f.name), ['shot.png'])
    assert.deepEqual(accepted.map(f => f.name), ['trace.log', 'notes.md'])
    const said = imagesRefusedNote(m.name, refused.length, false)
    assert.ok(said.includes(m.name), said)
    assert.ok(/\b1 image\b/.test(said), said)
  })
}

test('an unknown row stays permissive — we never accuse on an answer we lack', () => {
  // The catalog has not loaded, or it is a BYO id the server passes through on purpose.
  // Same rule chatModes follows for an unknown runtime and missingProviders for an
  // unknown credential status: refusing here would be a guess wearing a fact's clothes.
  const p = attachPolicy(undefined)
  assert.equal(p.images, true)
  assert.equal(p.note, null)
  assert.ok(p.accept.includes(IMAGE_ACCEPT))
})

test('a staged image is named in the plural, and staged reads differently from refused', () => {
  const staged = imagesRefusedNote('Gemini 3.6 Flash', 2, true)
  const refused = imagesRefusedNote('Gemini 3.6 Flash', 2, false)
  assert.ok(staged.includes('2 images'), staged)
  assert.ok(refused.includes('2 images'), refused)
  // Switching model REMOVES what is already staged; a fresh paste is simply not taken.
  assert.notEqual(staged, refused)
  assert.match(staged, /removed/)
})

test('isImageFile is the one predicate — media type, not extension', () => {
  assert.equal(isImageFile({ type: 'image/png' }), true)
  assert.equal(isImageFile({ type: 'image/svg+xml' }), true)
  assert.equal(isImageFile({ type: 'text/plain' }), false)
  // An extension-sniffing predicate would call this an image; the runner would not.
  assert.equal(isImageFile({ type: '', name: 'screenshot.png' }), false)
})

// ─── the seam, so a fifth entry point cannot appear without the gate ──────────
// The four entry points (paperclip, "+" menu item, paste, drop) are only coverable by
// one policy because they all funnel into addFiles. These two guards are what make that
// a property rather than a coincidence — a new path that builds an attachment its own
// way, or a second hardcoded accept list, goes red here.

test('the image accept literal has exactly one home in ChatTab', () => {
  const owners = readdirSync(CHAT_DIR)
    .filter(f => /\.tsx?$/.test(f))
    .filter(f => readFileSync(join(CHAT_DIR, f), 'utf8').includes("'image/*'"))
  assert.deepEqual(owners, ['attachments.ts'])
})

test('File → PendingAttachment happens on exactly one seam', () => {
  const callers = readdirSync(CHAT_DIR)
    .filter(f => /\.tsx?$/.test(f) && f !== 'attachments.ts')
    .filter(f => /\bbuildPendingAttachment\b/.test(readFileSync(join(CHAT_DIR, f), 'utf8')))
  assert.deepEqual(callers, ['sendPipeline.ts'])
  // Spelled out from `here` rather than `join(CHAT_DIR, …)`: `test_source_path_refs`
  // resolves the literal against THIS file's directory, and only that shape is checked.
  const src = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/sendPipeline.ts'), 'utf8')
  // …and that seam runs the policy BEFORE it builds anything.
  const gate = src.indexOf('partitionByPolicy(files')
  const build = src.indexOf('valid.map(f => buildPendingAttachment(f, randomUUID()))')
  assert.ok(gate > 0 && build > 0, 'the seam no longer looks like itself')
  assert.ok(gate < build, 'addFiles builds attachments before applying the policy')
})
