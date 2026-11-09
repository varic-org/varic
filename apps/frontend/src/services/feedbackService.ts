import api from './axios'

export type FeedbackType = 'issue' | 'idea' | 'improvement'

export interface FeedbackSubmit {
  type: FeedbackType
  body: string
  source: string        // 'web' | 'desktop'
  page: string          // route / context the user was on
  app_version?: string
  logs?: string         // base64(gzip) app-log bundle (desktop "Attach app logs")
}

export const feedbackService = {
  // POST accepts a session (web) OR the shared X-Voice-Token (desktop, via the orchestrator).
  // skipAuthRedirect: a 401 must not navigate the user away mid-feedback.
  submit: (data: FeedbackSubmit): Promise<{ id: number }> =>
    api.post('/api/devtools/feedback/', data, { skipAuthRedirect: true }).then(r => r.data),
}
