import { isAppBackendHost, isCloudWindowHost } from '../utils/runnerStatus'
import type { Where } from '../utils/teamRows'

/** Which page this is: the desktop app's own, the hosted page in the app's window, or the web. */
export function hostWhere(): Where {
  return isAppBackendHost() ? 'app' : isCloudWindowHost() ? 'cloudWindow' : 'web'
}
