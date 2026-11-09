// The sentences the conflict card says — the product finally answering a question it
// could not answer for a month.
//
// A REACT-FREE LEAF, for the same reason credentialState.ts is one: a wrong sentence here
// is invisible. Naming the wrong record as the one that acts reads perfectly and tells the
// user to destroy the secret that was working. Nothing about that is caught by a
// screenshot, so it is caught by a test instead.
//
// SHORT ON PURPOSE. The card used to open with a generated history — "Before this change,
// X ran your workflows and Y ran your coding runs" — built from the `was_effective`
// record. The record is still written server-side; the paragraph is not rendered. What the
// user needs in front of two live secrets is which one acts, what the vendor says about
// each, and the two buttons.
//
// Nothing per-vendor is hardcoded: the vendor's NAME arrives as a parameter.
//
// Run: npm test -w apps/frontend  (test/conflict_copy.test.mjs)
import type { ValidationState } from './credentialState'

export interface ConflictParty {
  id: number
  name: string
  state: ValidationState
  error: string
}

/** Which one acts NOW — the question the old shadowing banner could never answer for the
 *  surface the user was standing on, and the one sentence this card opens with. */
export function nowSentence(winnerName: string): string {
  return `Right now ${winnerName} is the one that acts.`
}

/** The vendor's OWN verdict on this row, which is the answer the user actually needs and
 *  the thing two records made unanswerable. */
export function verdictSentence(vendor: string, state: ValidationState, error = ''): string {
  switch (state) {
    case 'valid':
      return `${vendor} accepts it.`
    case 'invalid':
      return `${vendor} rejected it: ${error || 'no reason given'}.`
    case 'checking':
      return `Checking with ${vendor}…`
    case 'unset':
      return 'No secret on this record.'
    case 'unchecked':
    default:
      return 'Not checked yet.'
  }
}

export function keepLabel(winnerName: string): string {
  return `Keep ${winnerName}`
}

export function useInsteadLabel(loserName: string): string {
  return `Use ${loserName} instead`
}

/** The confirm, and it is not ceremony: the losing secret is destroyed and the user
 *  pasted it months ago with no copy anywhere. */
export function confirmSentence(loserName: string, keptName: string): string {
  return `${keptName} keeps acting. The secret on ${loserName} is deleted — you would have `
    + 'to paste it again.'
}

/**
 * What `acts` does NOT cover, said where the product claims a row is acting.
 *
 * `ConnectionRow.acts` answers "which ROW acts, among rows". The shared varic-bot has no
 * row at all, so a project whose `review_identity` is `bot` posts its reviews with the
 * bot's token while a GitHub row here still answers true. Rendering "this one is acting"
 * unqualified in that state is a smaller version of exactly the defect this phase deletes:
 * a surface confidently naming a credential that is not the one being spent.
 *
 * Deliberately narrow. `review_identity` governs REVIEW posting; the runner still opens
 * pull requests with the project's own credential, so this says what is true and stops.
 * Empty for every other combination — a caveat on a state it does not apply to is noise
 * that teaches people to skip the one that matters.
 */
export function actsCaveat(integration: string, reviewIdentity: string | null): string {
  if (integration !== 'github' || reviewIdentity !== 'bot') return ''
  return 'Reviews are posted as varic-bot, which has no record here.'
}
