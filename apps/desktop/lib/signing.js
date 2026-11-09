// Shared Ed25519 manifest-signature verification. ONE impl used by both update
// channels (lib/ota.js for the UI bundle, lib/shell-update.js for the shell .dmg)
// so the two can never drift to subtly different verify semantics. Each channel
// owns its OWN canonical signed-payload byte layout (signedPayload there) and
// passes the resulting string in here — this module only knows how to verify a
// raw Ed25519 signature (algorithm null) of a payload string against a pinned
// SPKI public key, returning a boolean and never throwing.
const crypto = require('crypto');

function verifyManifestSig(payloadStr, sigB64, pubKeyPem) {
  try {
    if (typeof sigB64 !== 'string' || sigB64.trim() === '') return false;
    const sigBuf = Buffer.from(sigB64, 'base64');
    const keyObject = crypto.createPublicKey(pubKeyPem);
    // Ed25519 → algorithm must be null.
    return crypto.verify(null, Buffer.from(payloadStr), keyObject, sigBuf);
  } catch {
    return false;
  }
}

// Does this Ed25519 PRIVATE key correspond to the pinned SPKI public key? The
// release tooling asks BEFORE it signs anything: a manifest signed with a retired
// key verifies nowhere, and because verifyManifestSig returns false rather than
// throwing, every installed app rejects the update in silence. Compares the DER
// encodings so PEM whitespace can never make two identical keys look different.
// Never throws — a malformed key on either side is simply "does not match".
function keyMatchesPin(privKeyPem, pinnedPubPem) {
  try {
    const derived = crypto.createPublicKey(crypto.createPrivateKey(privKeyPem));
    const pinned = crypto.createPublicKey(pinnedPubPem);
    return derived
      .export({ type: 'spki', format: 'der' })
      .equals(pinned.export({ type: 'spki', format: 'der' }));
  } catch {
    return false;
  }
}

module.exports = { verifyManifestSig, keyMatchesPin };
