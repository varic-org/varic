import { EMPTY_GLYPH } from './panelIcons'
import { esc, trunc } from './escape'
import type { ChangeRow } from '../packet/draftSummary'

/**
 * The mock's `.listwrap` — the change list, and the empty state under it.
 *
 * A string builder, not DOM calls, because the whole list is replaced on every draft change
 * (there is nothing in a row to preserve — no focus, no scroll, no input) and because a
 * string is what a Node test can assert on. Delete buttons are bound by the caller via
 * event delegation on the container.
 */

export const EMPTY_HTML =
  '<div class="empty"><div class="big">' +
  EMPTY_GLYPH +
  '</div><p>Nothing picked yet.<br>Click anything on the page.</p></div>'

/** The mock's only status pill we can honestly draw: the resolver does not report back to
 *  the extension yet, so `resolving` / `done` / `needs you` have no source. A note is a fact
 *  the packet already carries, so it gets its pill and the other three stay unbuilt. */
function pill(row: ChangeRow): string {
  return row.isNote ? '<span class="st-pill st-note">note</span>' : ''
}

function tags(row: ChangeRow): string {
  const scope = row.scope === null ? '' : `<span class="scopetag">${esc(row.scope)}</span>`
  const meas = row.meas === null ? '' : `<span class="meastag">${esc(row.meas)}</span>`
  return scope + meas
}

export function renderRow(row: ChangeRow): string {
  // OPTIONAL, not `row.details.length`. The panel and the content script are separately
  // loaded bundles: a designer can be on a page injected before the extension updated,
  // whose rows have no `details` at all. Reading `.length` off that threw and took the
  // whole list with it — the same trap `assetId` sprang, one field later.
  const details = row.details ?? []
  const note =
    row.note.trim() === '' ? '' : `<div class="t3">&ldquo;${esc(trunc(row.note, 44))}&rdquo;</div>`
  return (
    `<div class="item" data-entry="${esc(row.entry_id)}">` +
    // A REAL PICTURE when the mark has one. `src` is left empty and filled in by the panel
    // from the worker's shelf — the row cannot carry bytes, and an <img> with a src the
    // renderer cannot resolve would flash a broken-image icon over the designer's work.
    // FALSY, not `=== null`. A row from an older content script has no such field at all —
    // the panel and the page are separately loaded bundles and a designer can be running a
    // page injected before the extension updated. `esc(undefined)` threw here.
    (!row.assetId
      ? `<div class="thumb">${esc(row.glyph)}</div>`
      : `<button class="thumb shot" data-shot="${esc(row.assetId)}" ` +
        `title="Click to see it bigger"><img alt="" /></button>`) +
    '<div class="bd">' +
    `<div class="t1">${esc(row.kind)}${pill(row)}${tags(row)}</div>` +
    `<div class="t2">${esc(trunc(row.from, 26))} <span class="arrow">&rarr;</span> ${esc(trunc(row.to, 26))}</div>` +
    note +
    '</div>' +
    // The chevron sits next to the ×, and only when there is something under it. A control
    // that opens an empty drawer teaches the designer not to press it.
    (details.length === 0 && !row.assetId
      ? ''
      : `<button class="disc" data-disc="${esc(row.entry_id)}" aria-label="Show details" ` +
        `title="Show what this mark changes">&#9662;</button>`) +
    `<button class="del" data-entry="${esc(row.entry_id)}" aria-label="Remove">&times;</button>` +
    // The accordion. Part of the ROW, not a modal over the panel: the designer is checking
    // "is that the thing I meant" against the row's own words, and a modal hides the words
    // it is meant to be compared with.
    (details.length === 0 && !row.assetId
      ? ''
      : `<div class="shotPanel" data-panel="${esc(row.entry_id)}" hidden>` +
        (details.length === 0
          ? ''
          : `<ul class="decls">${details.map((d) => `<li>${esc(d)}</li>`).join('')}</ul>`) +
        (row.assetId ? `<img alt="" data-shot-img="${esc(row.assetId)}" />` : '') +
        '</div>') +
    '</div>'
  )
}

/**
 * `route` is the mock's section label over the list — the page these marks were made on.
 * The mock hard-codes `app.fernway.io/pricing`; we pass the real tab's host + path, because
 * a designer with two tabs open needs to know which one the list belongs to.
 */
export function renderChangeList(rows: ChangeRow[], route: string): string {
  if (rows.length === 0) return EMPTY_HTML
  const label = route === '' ? '' : `<p class="secl">${esc(route)}</p>`
  return label + rows.map(renderRow).join('')
}
