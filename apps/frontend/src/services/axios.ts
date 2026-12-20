import axios from 'axios'
import { nextParam } from '../utils/signupHref'
import { HARNESS_SET_HEADER, noteFromHeader } from '../utils/harnessNote'

// Opt-out flag for the global 401 → /login redirect below. Non-critical calls (e.g.
// voice transcription) set this so an expired session surfaces as an inline error
// instead of hard-navigating the user off the page and dropping their unsaved work.
declare module 'axios' {
  export interface AxiosRequestConfig {
    skipAuthRedirect?: boolean
  }
}

const api = axios.create({
  baseURL: (window as unknown as { __VARIC_API_BASE__?: string }).__VARIC_API_BASE__ ?? import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000',
  timeout: 10000,
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true,
  // Django's CSRF pair. The backend seeds `csrftoken` on login and on any safe
  // API read (config.middleware.SeedCsrfCookieMiddleware), so a session that
  // predates enforcement picks one up on the next page load rather than 403ing.
  xsrfCookieName: 'csrftoken',
  xsrfHeaderName: 'X-CSRFToken',
  // axios ≥1.6 only auto-attaches the header same-origin unless this is set; in
  // dev the SPA is on :5173 and the API on :8000 (same host, so the cookie IS
  // readable, but the request counts as cross-origin).
  withXSRFToken: true,
})

/**
 * Django's CSRF token as a fetch-ready header bag.
 *
 * The axios instance above handles this itself. Raw `fetch()` calls do NOT — they
 * never touch axios, so they inherit none of its xsrf handling. Every hand-rolled
 * `fetch()` that mutates (all the POST/SSE streams in devtoolsService) must spread
 * this into its headers or the backend answers 403 and the stream never opens.
 *
 * Empty bag when there's no cookie — a missing token must not become a fabricated one.
 */
export function csrfHeaders(): Record<string, string> {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/)
  return match ? { 'X-CSRFToken': decodeURIComponent(match[1]) } : {}
}

api.interceptors.response.use(
  response => { noteFromHeader(response.headers?.[HARNESS_SET_HEADER]); return response },
  error => {
    const isLoginEndpoint = (error.config?.url as string | undefined)?.includes('/api/devtools/login/')
    const skipRedirect = error.config?.skipAuthRedirect
    // Already on /login: redirecting would nest the whole login URL into its own `next`,
    // growing it on every fire.
    const onLogin = window.location.pathname === '/login'
    if (!isLoginEndpoint && !skipRedirect && !onLogin && error.response?.status === 401) {
      const next = nextParam(window.location.pathname + window.location.search)
      window.location.href = `/login?next=${next}&reason=expired`
    }
    return Promise.reject(error)
  },
)

export default api
