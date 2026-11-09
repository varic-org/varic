/**
 * Uploads like any chat LLM (Phase 5, DECIDED 2026-09-23): the composer's picker offers a
 * PDF, a workbook and a Word document on EVERY model.
 *
 * The image half stays a per-model capability (attach_capability.test.mjs). The document
 * half is like text: it rides into the prompt on every dialect — natively on Anthropic,
 * as extracted text on the rest — so no row may refuse it and no policy may drop it.
 *
 * ASSUMED: `attachments.ts` exports `DOC_ACCEPT` (a comma list carrying `.pdf`, `.xlsx`,
 * `.docx`) and `attachPolicy(row).accept` contains it whatever the row.
 *
 *     cd apps/frontend && node --test test/chat_attachments_accept.test.mjs
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import family from '../test-support/chat_family.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const { attachPolicy, partitionByPolicy, DOC_ACCEPT, TEXT_ACCEPT } = family

const catalog = JSON.parse(
  readFileSync(join(here, '../../../services/model_catalog.json'), 'utf8'))
const selectable = catalog.models.filter(m => m.selectable)
const asRow = m => ({ ...m, capabilities: m.capabilities ?? [] })

const DOC_EXTS = ['.pdf', '.xlsx', '.docx']
const accepts = (accept, ext) => accept.split(',').map(s => s.trim()).includes(ext)

test('DOC_ACCEPT names the three document kinds, and keeps the text kinds', () => {
  assert.equal(typeof DOC_ACCEPT, 'string', 'attachments.ts exports no DOC_ACCEPT')
  for (const ext of DOC_EXTS) assert.ok(accepts(DOC_ACCEPT, ext), `${ext} missing from ${DOC_ACCEPT}`)
  // Adding documents must not cost the CSV/JSON/TXT/MD that already ride as text.
  for (const ext of ['.csv', '.json', '.txt', '.md']) assert.ok(accepts(TEXT_ACCEPT, ext), TEXT_ACCEPT)
})

test('an unknown row (catalog not loaded, BYO id) offers documents', () => {
  const p = attachPolicy(undefined)
  for (const ext of DOC_EXTS) assert.ok(accepts(p.accept, ext), `${ext} not offered: ${p.accept}`)
})

test('a blind row (no images) still offers documents — they are text to it', () => {
  const p = attachPolicy(asRow({ id: 'blind', name: 'Blind', capabilities: [], selectable: true }))
  assert.equal(p.images, false)
  for (const ext of DOC_EXTS) assert.ok(accepts(p.accept, ext), `${ext} not offered: ${p.accept}`)
  // And the gate that splits a batch never refuses one.
  const files = [
    { name: 'q3.pdf', type: 'application/pdf' },
    { name: 'sales.xlsx', type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' },
    { name: 'brief.docx', type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' },
  ]
  const { accepted, refused } = partitionByPolicy(files, p)
  assert.deepEqual(refused, [])
  assert.deepEqual(accepted.map(f => f.name), ['q3.pdf', 'sales.xlsx', 'brief.docx'])
})

for (const m of selectable) {
  test(`${m.id}: the picker offers .pdf/.xlsx/.docx`, () => {
    const p = attachPolicy(asRow(m))
    for (const ext of DOC_EXTS) assert.ok(accepts(p.accept, ext), `${m.name}: ${ext} not in ${p.accept}`)
  })
}
