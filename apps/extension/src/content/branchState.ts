import { chosenIn, normaliseBranch } from './branchChoice'
import type { SitePointer } from '../types/packet'

/**
 * THE BRANCH THIS BUILD IS AIMED AT, while the designer is still choosing it.
 *
 * PURE, AND THAT IS THE POINT. It touches no chrome API: `contentScript.ts` owns the message
 * hops and hands the answers in. That file registers chrome and window listeners at module
 * scope, so nothing in it can be imported by a test — the guard was a regular expression over
 * its own source text, which is how a cross-origin leak shipped through a green suite. This
 * module is the part with the rules in it, so this is the part worth being able to drive.
 *
 * PER BUILD, NOT PER DOMAIN. Nothing is remembered across a build, so
 * `branch_source` only ever says `user_selected` (see branchChoice.ts, and the backend's
 * `extension_resolve.CHOSEN_BRANCH_SOURCES`).
 */
export type BranchState = {
  /** What `site()` should put on the packet right now. */
  chosen: () => string
  /** Take the panel's press. Returns the normalised name, which is what to persist. */
  choose: (value: unknown) => string
  /** A build was accepted: the choice is spent and the next one starts at the default. */
  spend: () => void
  /** Whether this document has an answer of its own — see `adopt`. */
  answered: () => boolean
  adopt: (pending: string | null, restored: RestoredDraft | null) => void
}

/** Only the two fields the merge rule reads. `reviveDraft` casts storage straight to these. */
type RestoredDraft = { sent_at: string; site: Partial<SitePointer> }

export function createBranchState(): BranchState {
  let chosen = ''
  let answered = false

  return {
    chosen: () => chosen,
    answered: () => answered,

    choose(value: unknown): string {
      chosen = normaliseBranch(value)
      answered = true
      return chosen
    },

    /**
     * THE CHOICE IS SPENT WITH THE DRAFT it was made for. It applies to one build, so the
     * next session starts at the project default again. Marked answered so a `draft-load`
     * reply that was already in flight cannot revive it.
     */
    spend(): void {
      chosen = ''
      answered = true
    },

    /**
     * What the tab was holding, merged in when the `draft-load` reply lands.
     *
     * A LIVE ANSWER OUTRANKS THE REPLY. `hydrate()` is async and the designer can press
     * `change` while it is still out — the same race the draft itself already guards with
     * "a draft that appeared while we were asking WINS". Without this the reply overwrote the
     * fresh choice with the older stored one, so the branch silently reverted to the project
     * default on screen while session storage still held the name the designer picked.
     *
     * THE PER-TAB VALUE OUTRANKS THE DRAFT'S OWN POINTER, because only it can say SPENT:
     * `''` means a build took the choice, and reading a sent draft's pointer instead would
     * re-arm the next build with a branch already spent. `null` — no answer on this tab,
     * which is what a draft older than the branch key leaves behind — is the only case that
     * falls back, and then only while that draft is still OPEN.
     */
    adopt(pending: string | null, restored: RestoredDraft | null): void {
      if (answered) return
      chosen = pending ?? (restored?.sent_at === '' ? chosenIn(restored.site) : '')
    },
  }
}
