import axios from 'axios'

// Relative same-origin URLs; nginx proxies /api to Django (login/me/logout).
// Every mutation here is CSRF-gated: login/logout carry an explicit check (they
// are `auth=None`, so SessionAuth's built-in one never runs), and the staff-gated
// /ops API is StaffSessionAuth, which enforces it too — django-ninja's SessionAuth
// defaults to csrf=True. Hence the xsrf pair below, matching apps/frontend.
const api = axios.create({
  baseURL: '',
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true,
  xsrfCookieName: 'csrftoken',
  xsrfHeaderName: 'X-CSRFToken',
  withXSRFToken: true,
})

export interface MeOut {
  id: number
  username: string
  email: string
  is_staff: boolean
}

export const authClient = {
  me: (): Promise<MeOut> =>
    api.get('/api/devtools/me/').then((r) => r.data as MeOut),

  // Seed a CSRF token first — the login screen has made no authenticated read, so
  // nothing else has handed this browser one yet.
  login: (email: string, password: string): Promise<MeOut> =>
    api
      .get('/api/devtools/csrf/')
      .then(() => api.post('/api/devtools/login/', { email, password }))
      .then((r) => r.data as MeOut),

  /** The release this server is (anonymous `GET /api/version/`). */
  version: (): Promise<{ version: string }> =>
    api.get('/api/version/').then((r) => r.data as { version: string }),

  logout: (): Promise<void> =>
    api
      .get('/api/devtools/csrf/')
      .then(() => api.post('/api/devtools/logout/'))
      .then(() => undefined),
}
