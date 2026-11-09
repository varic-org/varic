// Opening a url in the user's BROWSER, safely. The renderer asks for this by IPC, so the
// url is renderer-supplied and the shell is the last thing standing between it and
// `shell.openExternal` — which will happily launch `file:`, or a registered app scheme.
//
// Lifted out of main.js when that file hit its 500-line ceiling: it was the one IPC handler
// still carrying its body inline, against the rule stated at the top of main.js that handler
// bodies live in a lib/ sibling. Electron-free (`openExternal` is injected), so the refusals
// below are unit-testable under a plain `node --test` — they had no test at all inline.
//
// The inbound direction — `varic://` links arriving FROM a browser — is lib/deeplink.js.
// Deliberately a separate module: that one decides what the app will DO on someone else's
// say-so, this one decides what the app will LAUNCH, and collapsing them would put two
// different trust questions behind one name.

/**
 * Open `url` externally if it is a plain https link.
 *
 * PARSE-VALIDATE, never a prefix regex — but not for the reason main.js used to claim.
 * That comment said `new URL` "rejects embedded CRLF/control chars"; it does not. The WHATWG
 * parser STRIPS them, so `https:/\nfile:///etc/passwd` parses fine and comes back as
 * `https://file///etc/passwd`. What actually makes this safe is that the scheme is parsed
 * FIRST and independently: whatever the rest of the string does, `protocol` is the real
 * scheme, so smuggling a second one past this check is not possible. The parse also
 * normalizes case (`HTTPS://` is accepted) and rejects a bare `https:` outright.
 *
 * Verified, not assumed — see test/externalurl.test.js, which pins the stripping behaviour
 * so a future reader does not re-derive it from the old claim.
 */
async function openExternalUrl(url, openExternal) {
  let parsed = null;
  try {
    parsed = new URL(String(url));
  } catch {
    /* invalid — falls through to the refusal below */
  }
  if (!parsed || parsed.protocol !== 'https:') return { ok: false, error: 'Invalid URL.' };
  await openExternal(parsed.href);
  return { ok: true };
}

module.exports = { openExternalUrl };
