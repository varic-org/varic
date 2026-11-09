// Sealing a secret with the OS keychain. The crypto is Electron's `safeStorage` (Keychain /
// DPAPI / libsecret), injected so this is testable under `node --test` with a fake.
// One user: the install secret (lib/backend/install-secret.js). On disk there is only the
// base64 of an opaque encrypted blob.

// Is there an OS store that will really protect a secret? Linux with no secret service
// running (GNOME Keyring, KWallet) still answers yes to `isEncryptionAvailable`: Electron
// falls back to `basic_text`, a password compiled into Chromium — plaintext by another name.
// `getSelectedStorageBackend` exists on Linux only.
function available(safeStorage) {
  try {
    if (!safeStorage || typeof safeStorage.isEncryptionAvailable !== 'function') return false;
    if (!safeStorage.isEncryptionAvailable()) return false;
    return !(typeof safeStorage.getSelectedStorageBackend === 'function'
      && safeStorage.getSelectedStorageBackend() === 'basic_text');
  } catch {
    return false;
  }
}

function assertAvailable(safeStorage) {
  if (!safeStorage || typeof safeStorage.isEncryptionAvailable !== 'function') {
    throw new Error('secret: safeStorage not provided');
  }
  if (!available(safeStorage)) {
    throw new Error(
      'secret: OS encryption (safeStorage) unavailable — refusing to store the key in plaintext'
    );
  }
}

// Returns base64 of the encrypted blob. Never returns plaintext.
function sealKey(safeStorage, plaintext) {
  assertAvailable(safeStorage);
  if (!plaintext || !plaintext.trim()) throw new Error('secret: empty key');
  return safeStorage.encryptString(plaintext).toString('base64');
}

// Reverses sealKey. Returns the plaintext.
function openKey(safeStorage, b64) {
  assertAvailable(safeStorage);
  if (!b64) throw new Error('secret: empty sealed blob');
  return safeStorage.decryptString(Buffer.from(b64, 'base64'));
}

module.exports = { available, assertAvailable, sealKey, openKey };
