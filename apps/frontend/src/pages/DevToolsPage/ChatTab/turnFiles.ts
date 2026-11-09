// A FILE THIS TURN WROTE — the download row under an answer (R412).
//
// A LEAF: it imports nothing, so `turn_files.test.mjs` can transpile it alone (the
// sourcesConsulted.ts arrangement, for the same reason).
//
// TWO STATES, AND THEY ARE NOT THE SAME ROW:
//
//   `{id, kind, media_type, name, size, url}` — the store took it. A download link, the
//                                               file's own name, and its size.
//   `{name, error}`                           — the store REFUSED it. The reason, and no
//                                               href at all.
//
// The second is why this exists as a narrower rather than as a `.map()` in the component.
// `write_output` returns to the model BEFORE the bytes are persisted, so the model has
// already told the person "I've written the CSV" by the time a full disk is discovered.
// A link that 404s, or a row that is merely absent, both turn that into a lie; the reason,
// in the place the link would have been, is the only honest ending.
//
// An entry that is neither — a name with no url and no reason — is DROPPED. There is
// nothing true it could render.

/** One file the store took. The attachment shape the transcript already renders for a file
 *  the PERSON attached, which is why a written one wears the same chip. */
export interface StoredFile {
  id: string
  kind: string
  media_type: string
  name: string
  size: number
  url: string
}

/** One file the store refused, after the model had already promised it. */
export interface FailedFile {
  name: string
  error: string
}

export type TurnFile = StoredFile | FailedFile

export function isStored(file: TurnFile): file is StoredFile {
  return 'url' in file
}

/**
 * Narrow the account's `files` — the done frame's and the stored row's, which are the same
 * bytes read at two different times.
 *
 * Never throws and never invents: an absent key, a malformed payload and a list of junk all
 * come back as `[]`, which renders nothing. A surface whose job is "here is the file" must
 * not offer a chip it cannot honour.
 */
export function toTurnFiles(raw: unknown): TurnFile[] {
  if (!Array.isArray(raw)) return []
  const files: TurnFile[] = []
  for (const entry of raw) {
    const e = entry as Partial<StoredFile & FailedFile> | null | undefined
    const name = text(e?.name)
    if (!name) continue
    const url = text(e?.url)
    if (url) {
      const size = Number(e?.size)
      files.push({
        id: text(e?.id) || url,
        kind: text(e?.kind) || 'file',
        media_type: text(e?.media_type),
        name,
        size: Number.isFinite(size) && size > 0 ? size : 0,
        url,
      })
      continue
    }
    const error = text(e?.error)
    if (error) files.push({ name, error })
  }
  return files
}

/** '2 KB' the way a person writes it. Shared with the file question's row (QuestionsBlock):
 *  one spelling of a size, so two surfaces describing the same file cannot disagree. */
export function sizeText(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${Math.round(bytes / (1024 * 1024))} MB`
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`
}

/** The chip's verb. It names the FORMAT because that is the decision the reader is making
 *  ("is this the CSV or the write-up?") — and says nothing when the name carries no
 *  extension, since 'Download as ' with nothing after it is a worse label than 'Download'. */
export function downloadLabel(name: string): string {
  const ext = /\.([A-Za-z0-9]{1,8})$/.exec(name)?.[1]
  return ext ? `Download as ${ext.toUpperCase()}` : 'Download'
}

/** What a refused file says for itself. The store's own reason, verbatim — it is already
 *  written for this reader (`llm_core.outputs.store_failure` strips our paths out of it). */
export function failedText(file: FailedFile): string {
  return `couldn’t be saved — ${file.error}`
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

/** A file name split so a chip can shorten the stem and keep the extension whole:
 *  'report.final.pdf' -> { stem: 'report.final', ext: '.pdf' }; no extension -> ext ''. */
export function nameParts(name: string): { stem: string; ext: string } {
  const dot = name.lastIndexOf('.')
  return dot > 0 && dot < name.length - 1 ? { stem: name.slice(0, dot), ext: name.slice(dot) } : { stem: name, ext: '' }
}
