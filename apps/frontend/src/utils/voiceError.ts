// What the mic says when a transcription pass fails — one decision for the two recorders
// (the chat composer's and the feedback box's), which each used to spell it out.

type Failed = { response?: { status?: number; data?: unknown } } | null | undefined

/** The server's own sentence on a 503, or '' — speech-to-text is not there. */
function notThere(err: unknown): string {
  const res = (err as Failed)?.response
  const detail = (res?.data as { detail?: unknown } | undefined)?.detail
  return res?.status === 503 && typeof detail === 'string' ? detail.trim() : ''
}

/** A failure no later pass can heal: the recorder stops instead of re-posting the same
 *  audio every two seconds to a server that has already said why it will not answer. */
export function voiceGivesUp(err: unknown): boolean {
  return notThere(err) !== ''
}

/**
 * The sentence to show, or null to stay quiet. `final` is the pass fired on stop; a failed
 * pass mid-recording is a blip the next one retries, unless it is a failure that cannot heal:
 * signed out, unreachable, or a server that says speech-to-text is not there (503, with its
 * own sentence — shown as sent). `onThisComputer`: the server is the one inside the desktop
 * app, so being offline is not why it did not answer.
 */
export function voiceErrorText(err: unknown, final: boolean, onThisComputer: boolean): string | null {
  const res = (err as Failed)?.response
  if (!res) {
    return onThisComputer
      ? 'Could not reach Varic on this computer. Try again.'
      : 'Lost connection — voice transcription needs internet.'
  }
  if (res.status === 401) return 'Please sign in to use voice transcription.'
  return notThere(err) || (final ? 'Could not transcribe audio. Please try again.' : null)
}
