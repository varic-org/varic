// The install secret: the one value every key of the local backend derives from
// (config/settings_desktop.py — Django's SECRET_KEY, and the key that encrypts the
// credentials stored in the database).
//
// It is sealed with the OS keychain (lib/secret-seal.js) into `<appDir>/backend-install.enc`.
// The database is only readable with the secret it was written under, so the rules are
// about never separating the two:
//
//   1. A secret is GENERATED only when there is no database file.
//   2. A database with no readable secret is a REFUSAL, in one sentence. A new secret
//      would start cleanly and leave every stored credential undecryptable for good.
//   3. No OS encryption, no start. The secret is never written in plaintext.
//   4. The file is owner-only (0600), written whole and fsynced under a temp name, and
//      given its name by an exclusive link: a second first start never replaces it.
//
// Every refusal is an Error whose message is the sentence the window shows.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { available, sealKey, openKey } = require('../secret-seal');

const FILE = 'backend-install.enc';
const SHAPE = /^[0-9a-f]{64}$/;

function secretPath(appDir) {
  return path.join(appDir, FILE);
}

function _read(file, safeStorage) {
  const value = openKey(safeStorage, fs.readFileSync(file, 'utf8').trim());
  if (!SHAPE.test(value)) throw new Error('not an install secret');
  return value;
}

// A name that is taken, by anything: a dangling link is in the way as much as a file is.
function _present(file) {
  try {
    fs.lstatSync(file);
    return true;
  } catch {
    return false;
  }
}

// A whole file at `tmp`, on the disk before it gets its name.
function _writeWhole(tmp, sealed) {
  const fd = fs.openSync(tmp, 'wx', 0o600);
  try {
    fs.writeSync(fd, sealed);
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
}

function _syncDir(dir) {
  if (process.platform === 'win32') return;  // Windows refuses a folder fsync; NTFS journals the rename
  const fd = fs.openSync(dir, 'r');
  try { fs.fsyncSync(fd); } finally { fs.closeSync(fd); }
}

// Take an unreadable file out of the way BY RENAME, then look at what was taken: another
// first start may have replaced it with a good secret between our read and this, and that
// one goes back (never over a newer one) instead of being thrown away.
function _setAside(file, safeStorage) {
  const stat = fs.lstatSync(file);
  if (!stat.isFile() && !stat.isSymbolicLink()) throw new Error(`${file} is not a file`);
  const aside = `${file}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.bad`;
  fs.renameSync(file, aside);
  try {
    _read(aside, safeStorage);
  } catch {
    return void fs.unlinkSync(aside);
  }
  try {
    fs.linkSync(aside, file);
  } catch (e) {
    if (e.code !== 'EEXIST') throw e;
  }
  fs.unlinkSync(aside);
}

// The install secret for the database at `dbPath`, creating one only for an install that
// has no database yet. Throws with a plain sentence when the app must not start.
//
// CREATION IS EXCLUSIVE. Two first starts at the same instant each generated a secret and
// the last rename won: the other process then ran a server whose stored credentials no
// later launch could decrypt. The file gets its name by `link`, which fails if the name is
// taken; whoever loses reads the winner's secret. It and its folder are fsynced before
// this returns, which is before anything can create the database.
function loadInstallSecret({ appDir, dbPath, safeStorage, randomBytes = crypto.randomBytes, platform = process.platform }) {
  if (!available(safeStorage)) {
    throw new Error(
      'Varic cannot start: this computer\'s keychain is unavailable, and the key that protects your local data is never stored without it.'
      + (platform === 'linux' ? ' Install GNOME Keyring or KWallet, sign in so it is unlocked, and start Varic again.' : '')
    );
  }
  const file = secretPath(appDir);
  const dbExists = fs.existsSync(dbPath);
  const unreadable = () => new Error(
    `Varic cannot start: the key for your local data (${file}) could not be read from the keychain, and the data in ${dbPath} cannot be opened without it.`
  );
  const present = _present(file);
  if (present) {
    try {
      return _read(file, safeStorage);
    } catch {
      if (dbExists) throw unreadable();
      // No database was ever written under it, so nothing is lost by replacing it.
    }
  } else if (dbExists) {
    throw new Error(
      `Varic cannot start: the key for your local data (${file}) is missing, and the data in ${dbPath} cannot be opened without it.`
    );
  }
  const value = randomBytes(32).toString('hex');
  let sealed;
  try {
    sealed = sealKey(safeStorage, value);
  } catch {
    throw new Error(
      'Varic cannot start: this computer\'s keychain could not protect the key for your local data, and that key is never stored without it.'
    );
  }
  // Its own name every time: a temp file a crashed start left behind is not in the way.
  const tmp = `${file}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.tmp`;
  let lost = false;
  try {
    fs.mkdirSync(appDir, { recursive: true });
    _writeWhole(tmp, sealed);
    if (present) _setAside(file, safeStorage);
    try {
      fs.linkSync(tmp, file);
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      lost = true;
    }
    _syncDir(appDir);
  } catch (e) {
    throw new Error(`Varic cannot start: the key for your local data could not be saved to ${file} (${e.message}).`);
  } finally {
    try { fs.rmSync(tmp, { force: true }); } catch { /* nothing was written */ }
  }
  if (!lost) return value;
  try {
    return _read(file, safeStorage);
  } catch {
    throw unreadable();
  }
}

module.exports = { FILE, secretPath, loadInstallSecret };
