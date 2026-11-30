import type { CatalogModel } from '../../../components/modelCatalog'
import type { PendingAttachment, OutgoingAttachment } from './types'

// Caps mirror the backend so the user gets instant feedback before a rejected send.
export const MAX_ATTACHMENTS = 6
export const MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024 // 5 MiB

// ─── what this model may be handed ────────────────────────────────────────────
// THE ATTACH CONTROL CARRIES TWO PAYLOADS AND ONLY ONE OF THEM IS A CAPABILITY.
// Text rides into the prompt on every dialect — `llm/codex_call.py _compose` folds
// text blocks straight into the prompt text. IMAGES are the per-model part, and the
// catalog says which: only rows that declare `images` take them.
//
// So the gate is on the payload, not on the control: an imageless model still
// gets a paperclip that does what it says, and the image half is refused BY NAME
// at pick/paste/drop time rather than dropped inside a runner three planes away.
// The old condition was `showAttach={isLocal}`, which is the SURFACE (cloud has
// no attachment serve route — web_chat.get_attachment is local-only) and says
// nothing at all about the model.

/** Types every runtime can read, because they arrive as prompt text. */
export const TEXT_ACCEPT = 'text/plain,.log,.txt,.md,.csv,.json'
/** Documents that are ALSO text by the time a model sees them — the server extracts the
 *  words (`llm_core/uploads.py`) on every dialect, and hands Anthropic the PDF itself as a
 *  native document block. So this half is offered on every row, exactly like TEXT_ACCEPT:
 *  a model with no `images` capability is not a model that cannot read a spreadsheet. */
export const DOC_ACCEPT =
  'application/pdf,.pdf,'
  + 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,.xlsx,'
  + 'application/vnd.openxmlformats-officedocument.wordprocessingml.document,.docx'
/** The half that is a model capability. */
export const IMAGE_ACCEPT = 'image/*'

export interface AttachPolicy {
  /** The send model may be handed an image. */
  images: boolean
  /** `accept` for the OS picker — the image half is absent when it may not. */
  accept: string
  /** The one-line reason, for near the composer. null when nothing is refused. */
  note: string | null
}

export function imagesOffNote(modelName: string): string {
  return `${modelName} can’t read images — text files only.`
}

export function imagesRefusedNote(modelName: string, count: number, staged: boolean): string {
  const what = `${count} image${count === 1 ? '' : 's'}`
  return staged
    ? `${modelName} can’t read images — ${what} removed from this message.`
    : `${modelName} can’t read images — ${what} not attached.`
}

/** What the composer may offer for the model this chat will ACTUALLY send on.
 *
 *  An UNKNOWN row — the catalog has not loaded, or a BYO id nobody catalogued —
 *  stays permissive, for chatModes' reason: the server passes those through on
 *  purpose, and refusing on an answer we do not have is an accusation rather
 *  than a fact (the same rule `missingProviders` follows for credentials).
 *  Same capability read as sendPipeline's `thinking-toggle` gate; one shape for
 *  "does this model have the seam", not two. */
export function attachPolicy(row: CatalogModel | undefined): AttachPolicy {
  if (!row || row.capabilities.includes('images')) {
    return { images: true, accept: `${IMAGE_ACCEPT},${TEXT_ACCEPT},${DOC_ACCEPT}`, note: null }
  }
  return { images: false, accept: `${TEXT_ACCEPT},${DOC_ACCEPT}`, note: imagesOffNote(row.name) }
}

export function isImageFile(file: { type: string }): boolean {
  return file.type.startsWith('image/')
}

/** Split a batch by what the policy allows. Used by every entry point — the OS
 *  picker, the "+" menu item, paste and drop all land in addFiles, so one seam
 *  covers the four rather than four gates that can disagree. */
export function partitionByPolicy<T extends { type: string }>(
  files: T[], policy: AttachPolicy,
): { accepted: T[]; refused: T[] } {
  if (policy.images) return { accepted: files, refused: [] }
  const accepted: T[] = []
  const refused: T[] = []
  for (const f of files) (isImageFile(f) ? refused : accepted).push(f)
  return { accepted, refused }
}

export function readFileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result as string
      const comma = result.indexOf(',')
      resolve(comma >= 0 ? result.slice(comma + 1) : result)
    }
    reader.onerror = () => reject(reader.error ?? new Error('read failed'))
    reader.readAsDataURL(file)
  })
}

// `id` is minted by the caller (utils/clientId's randomUUID, which also works on a plain-http
// trial server): this leaf stays import-free and touches no global, so tests run it as is.
export async function buildPendingAttachment(file: File, id: string): Promise<PendingAttachment> {
  const kind = isImageFile(file) ? 'image' : 'file'
  const data_b64 = await readFileToBase64(file)
  return {
    id,
    kind,
    media_type: file.type || 'application/octet-stream',
    name: file.name,
    size: file.size,
    data_b64,
    objectUrl: kind === 'image' ? URL.createObjectURL(file) : undefined,
  }
}

export function toOutgoing(p: PendingAttachment): OutgoingAttachment {
  return { kind: p.kind, media_type: p.media_type, name: p.name, data_b64: p.data_b64 }
}
