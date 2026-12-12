// The cloud web build hands out the app; it does not run it.
//
// After the desktop-only pivot the browser deployment keeps exactly four jobs — sign in,
// sign up, verify an email, accept an invitation — plus /extension/connect, which has to
// stay on a web origin for the CSRF reason spelled out in ExtensionConnectPage. Everything
// else lives in the desktop app.
//
// THE POLICY IS THE ROUTER, NOT A LIST HERE. App.tsx nests the product routes under
// RequireDesktopApp; a second copy of "which paths survive on the web" in this module would
// be a spelling that can disagree with the one that actually runs. The host-fact that gate
// asks is `isDistributionOnlyHost` in runnerStatus.ts, beside its sibling host-facts. This
// module owns only the two addresses — where the desktop build and the extension live.
/**
 * Where the desktop build lives, derived from the origin rather than hardcoded.
 *
 * Both public vhosts serve /desktop/ from the same directory (infra/nginx/snippets/desktop-ota.conf), so the
 * origin is always right: the staging host today, the production host the day it is deployed,
 * with no second edit. The previous spelling of this was a literal staging URL in
 * InvitePage — a UAT hostname baked into a page that production would ship.
 */
export function desktopDownloadUrl(): string {
  return `${window.location.origin}/desktop/`
}

/**
 * The Chrome Web Store listing. One public build serves every Varic server (it asks for the
 * server on first run, R730), so this is the same address on every host. The unpacked zip
 * at /desktop/extension.html stays for people who build their own.
 */
export const EXTENSION_STORE_URL = 'https://chromewebstore.google.com/detail/varic/lgamjmbijfooiplaeehjaekhjfcaeiid'

export function extensionInstallUrl(): string {
  return EXTENSION_STORE_URL
}
