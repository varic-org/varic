// Which vendors the room bar's AI chips are about: the ones the project's resolved AI runs on,
// as the server states them (`CredentialStatus.harness_providers`, the run gate's own set).
// A leaf (no imports) so `test/provider_health.test.mjs` runs it alone.
//
// The strip used to draw a Claude chip AND an OpenAI chip on every project, so a Claude-only
// project carried an amber "OpenAI key" for a key it never needed; and it drew Claude for a
// project whose AI said nothing, which is a default vendor by another name.

/** The project's own server: no key to hold, a test to pass. */
const SERVER = 'endpoint'

/** The chips other than Claude's, each with whether its credential is there: a key, or for
 *  the project's own server a passed Test server on the models it uses. */
export function keyChips(vendors: string[], keysSet: string[], serverReady = false): { vendor: string; ok: boolean }[] {
  return vendors
    .filter(v => v !== 'anthropic')
    .map(vendor => ({ vendor, ok: vendor === SERVER ? serverReady : keysSet.includes(vendor) }))
}

/** Claude's chip shows only where the project runs on Claude. */
export function showsClaude(vendors: string[]): boolean {
  return vendors.includes('anthropic')
}

/** A chip's words: the server by its own name, any other vendor by its key. */
export function chipLabel(vendor: string, label: (v: string) => string): string {
  return vendor === SERVER ? 'Your server' : `${label(vendor)} key`
}

/** No provider at all is a project with no AI selected, said as such rather than as Claude. */
export const NO_AI = 'No AI selected'

/** Where a chip's fix lives: no AI → Settings → AI, where one is chosen (connecting a key
 *  chooses none, R577); the project's own server → My model, where it is tested; any vendor →
 *  Settings → AI providers, where its key is held. */
export function chipOpens(vendor: string | null): 'harness' | 'models' | 'providers' {
  return vendor === null ? 'harness' : vendor === SERVER ? 'models' : 'providers'
}
