// Finishing Connect GitHub on the sign-in this app already holds.
//
// GitHub's consent page opens in the system browser. When that browser is not signed in as the
// account that started, the server sends GitHub's answer on to this app (`varic://github`, shaped
// by lib/deeplink.js `parseGithub`), and it is posted from here with the team page's own session.
// The server is the judge: it completes the connection for the account that started it, and
// refuses everybody else's, so a link fired by a stranger's page connects nothing.
//
// The answer holds a one-time code: it goes to the configured server and is never logged.
//
// Electron-free: the browser, the dialog and the window are handed in.
const { openExternalUrl } = require('./externalurl');

const FINISH_PATH = '/api/agent/workflow/github/oauth/finish/';
// The server asks github.com up to three things before it answers.
const FINISH_TIMEOUT_MS = 45000;
// What the team page listens for to ask at once (frontend hooks/useGitHubRoundTrip.ts).
const FINISHED_EVENT = 'varic-github-finished';

const AGAIN = 'Press Connect GitHub again.';
const REASONS = {
  not_the_initiator: 'This app is signed in to a different Varic account than the one that started the connection. Sign in with that account, then press Connect GitHub again.',
  signed_out: 'This app is signed out of Varic. Sign in, then press Connect GitHub again.',
  expired_state: `The connection took too long and expired. ${AGAIN}`,
  exchange_failed: 'GitHub did not accept the connection: it took too long, or this link was already used. If GitHub does not show as connected, press Connect GitHub again.',
  unreachable: `Your Varic server could not be reached. ${AGAIN}`,
};

/**
 * `finish(answer)` for a `varic://github` link. `server` is the team page's (lib/cloudgate.js
 * `hosted`); `contents()` the team page while it is in front; `warn(message, detail)` a native
 * notice.
 */
function install({ server, contents, openExternal, showWindow, warn, log }) {
  let last = null; // the state being finished or done: the browser's button can fire it again

  async function ask(answer) {
    let res;
    try {
      res = await server.send('POST', FINISH_PATH, answer, FINISH_TIMEOUT_MS);
    } catch {
      return { status: 'refused', reason: 'unreachable' };
    }
    if (res && res.status === 401) return { status: 'refused', reason: 'signed_out' };
    let body = null;
    try { body = res && res.ok ? await res.json() : null; } catch { /* not JSON */ }
    return body && typeof body === 'object' ? body : { status: 'refused', reason: 'unreachable' };
  }

  return async function finish(answer) {
    if (answer.state === last) return showWindow();
    last = answer.state;
    const { status, url, reason } = await ask(answer);
    if (status === 'continue') {
      const opened = await openExternalUrl(url, openExternal).catch(() => ({ ok: false }));
      if (opened.ok) return undefined;
    }
    if (status === 'refused') {
      log({ stream: 'stderr', line: `github connect: refused (${String(reason).slice(0, 40)})` });
      if (reason === 'unreachable') last = null; // nothing was spent: the same link may try again
      // A link whose signature is not the server's was made by neither of us: no notice for it.
      if (reason === 'bad_state') return undefined;
      showWindow();
      return warn('GitHub isn\u2019t connected', REASONS[reason] || AGAIN);
    }
    showWindow();
    const page = contents();
    if (page) await page.executeJavaScript(`dispatchEvent(new Event('${FINISHED_EVENT}'))`).catch(() => {});
    return undefined;
  };
}

module.exports = { install, REASONS, FINISH_PATH, FINISH_TIMEOUT_MS, FINISHED_EVENT };
