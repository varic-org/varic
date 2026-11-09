import { createOpsClient } from '@varic/shared'

export const client = createOpsClient('/ops')
export const POLL_MS = 4000

// A 401 from /ops means the staff session lapsed — drop back to the login gate.
client.http.interceptors.response.use(
  (r) => r,
  (error) => {
    if (error.response?.status === 401) {
      window.dispatchEvent(new Event('control-panel:unauthorized'))
    }
    return Promise.reject(error)
  },
)
