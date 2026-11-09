import { isAppBackendHost, isCloudWindowHost } from './runnerStatus'

/** An ordinary browser: neither the desktop app's own page nor its cloud window. Where "Get the
 *  desktop app" (/download) is worth saying; inside the app there is nothing to get. */
export function isPlainBrowserHost(): boolean {
  return !isAppBackendHost() && !isCloudWindowHost()
}
