import api from '../axios'
import type { Minted, MeOut, SignupResult } from './projectTypes'

/**
 * Django's CSRF pair, seeded by a safe read. Nothing else — the caller does the mutation.
 *
 * Every mutation here is CSRF-gated, and a browser that lands COLD on a page (the login
 * screen, an emailed verification or invitation link) can hold a valid session and no
 * csrftoken at all. Skipping
 * this is a 403 on the first POST that would otherwise have worked.
 */
export const seedCsrf = (): Promise<void> =>
  api.get('/api/devtools/csrf/').then(() => undefined)

export const authApi = {
  seedCsrf,
  // Email is the only identity: the server resolves it case-insensitively, so the
  // caller owns nothing but sending the address the human typed.
  login: (email: string, password: string): Promise<{ id: number; username: string; email: string }> =>
    seedCsrf()
      .then(() => api.post('/api/devtools/login/', { email, password }))
      .then(r => r.data as { id: number; username: string; email: string }),
  // Seeded too, and not redundantly: Django rotates the token on login, so the copy this
  // browser holds from before the session started is the wrong one.
  logout: (): Promise<void> =>
    seedCsrf()
      .then(() => api.post('/api/devtools/logout/'))
      .then(() => undefined),
  // Unauthenticated but still CSRF-gated, and a browser landing straight on /signup
  // has no token yet — seed one first, exactly like login.
  signup: (email: string, password: string, inviteToken?: string, workspaceName?: string): Promise<SignupResult> =>
    seedCsrf()
      .then(() => api.post('/api/devtools/signup/', {
        email,
        password,
        ...(inviteToken ? { invite_token: inviteToken } : {}),
        ...(workspaceName ? { workspace_name: workspaceName } : {}),
      }))
      .then(r => r.data as SignupResult),
  // Either half verifies: the code the user types or the token from the emailed
  // link. Attempts are capped server-side, so surface `detail` rather than retrying.
  verifyEmail: (payload: { code?: string; token?: string }): Promise<void> =>
    api.post('/api/devtools/verify-email/', payload).then(() => undefined),
  // Wrong current password is a 400, not a 401, so the interceptor never bounces to /login.
  changePassword: (currentPassword: string, newPassword: string): Promise<void> =>
    api.post('/api/devtools/change-password/', { current_password: currentPassword, new_password: newPassword }).then(() => undefined),
  resendVerification: (): Promise<SignupResult> =>
    api.post('/api/devtools/verify-email/resend/').then(r => r.data as SignupResult),
  // Always 200, cookie-free. skipAuthRedirect keeps the route gate off the global
  // 401 interceptor so the two can never issue competing redirects.
  cloudSession: (signal?: AbortSignal): Promise<{ connected: boolean }> =>
    api.get('/api/devtools/cloud-session/', { signal, skipAuthRedirect: true }).then(r => r.data as { connected: boolean }),
  // Who the session belongs to. Callers treat a failure as cosmetic — this labels a rail
  // and identifies the viewer's own row; a 401 is already handled by the interceptor.
  me: (): Promise<MeOut> => api.get('/api/devtools/me/').then(r => r.data as MeOut),
  // WHY THIS IS A BROWSER CALL AT ALL: the extension cannot mint its own token. This POST
  // is session-authenticated and Django's CSRF origin check refuses `chrome-extension://<id>`
  // no matter what header it sends — an unpacked build gets a different id per profile, so
  // that origin can never be trusted. The mint happens on the app's own origin and the token
  // is handed across by postMessage (pages/ExtensionConnectPage).
  //
  // Every call mints a NEW 90-day credential and nothing revokes the loser, so the caller
  // MUST NOT retry blind — see `mintFor` in utils/extensionConnect.
  mintExtensionToken: (label: string): Promise<Minted> =>
    api.post('/api/devtools/extension/token/', { label }).then(r => (r.data ?? {}) as Minted),
}
