/**
 * The ONLY module that touches the extension token.
 *
 * It lives under src/background/ and nothing under src/content/ may import it — enforced at
 * build time by src/tooling/bundleGuard.js, which fails the build if any src/background/
 * module ends up in the content-script bundle. The token is held in `chrome.storage.session`
 * (memory-only, cleared when the browser closes) rather than `local`, so it never lands on
 * disk on a shared machine.
 *
 * There is deliberately no getter that returns the raw token to a caller outside this
 * module. `authorize()` takes a request and hands back a request — the secret goes in and
 * never comes out.
 */
const TOKEN_KEY = 'varic_extension_token'
const ACCOUNT_KEY = 'varic_account'

export async function storeToken(token: string, account: string): Promise<void> {
  await chrome.storage.session.set({ [TOKEN_KEY]: token, [ACCOUNT_KEY]: account })
}

export async function clearToken(): Promise<void> {
  await chrome.storage.session.remove([TOKEN_KEY, ACCOUNT_KEY])
}

export async function authStatus(): Promise<{ signed_in: boolean; account?: string }> {
  const got = await chrome.storage.session.get([TOKEN_KEY, ACCOUNT_KEY])
  const account = got[ACCOUNT_KEY]
  return typeof got[TOKEN_KEY] === 'string'
    ? { signed_in: true, account: typeof account === 'string' ? account : undefined }
    : { signed_in: false }
}

/** Add the Authorization header to a header bag. Returns null when signed out. */
export async function authorize(
  headers: Record<string, string>,
): Promise<Record<string, string> | null> {
  const got = await chrome.storage.session.get(TOKEN_KEY)
  const token = got[TOKEN_KEY]
  if (typeof token !== 'string' || token === '') return null
  return { ...headers, Authorization: `Bearer ${token}` }
}
