// A Linux AppImage is one file, run from wherever the user saved it. Nothing installs it, so
// the desktop knows nothing about it: no launcher entry, and no handler for varic:// — the
// link the browser is sent to after sign-in (lib/deeplink.js) opens nothing. Electron's
// `setAsDefaultProtocolClient` cannot help: on Linux it names a .desktop entry, and there is
// none. So a running AppImage writes its own, in the user's data folder, pointing at the file
// it was started from, and rewrites it when that file has moved.
//
// An installed package (a .deb) brings its own entry and is left alone: no APPIMAGE variable.
//
// NO ELECTRON — like every other module in lib/. Everything it touches is injected.
const { execFile } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { identityFor } = require('./environments');

// Every name the entry carries is the lane's app's (lib/environments.js `identityFor`), so two
// lanes' AppImages never overwrite each other's entry or take each other's links. `varic` for
// production and a source run.
const ENTRY = 'varic.desktop';
const SCHEME_TYPE = 'x-scheme-handler/varic';
const names = (id = identityFor(null)) => ({
  entry: `${id.artifact}.desktop`,
  schemeType: `x-scheme-handler/${id.scheme}`,
  icon: path.join('icons', 'hicolor', '256x256', 'apps', `${id.artifact}.png`),
});

// An Exec argument, quoted as the Desktop Entry Specification asks: inside double quotes,
// with `"`, `` ` ``, `$` and `\` escaped — and `%` doubled, which is otherwise a field code.
function quoteExec(file) {
  return `"${file.replace(/(["`$\\])/g, '\\$1').replace(/%/g, '%%')}"`;
}

function entry(appImage, id = identityFor(null)) {
  return [
    '[Desktop Entry]',
    'Type=Application',
    `Name=${id.productName}`,
    `Exec=${quoteExec(appImage)} %U`,
    `Icon=${id.artifact}`,
    'Terminal=false',
    'Categories=Development;',
    `MimeType=${names(id).schemeType};`,
    `StartupWMClass=${id.artifact}`,
    '',
  ].join('\n');
}

// true when the entry is in place. Never throws: a home that cannot be written to costs the
// link and the launcher icon, never the app.
function register({ packaged, iconFrom, identity = identityFor(null), env = process.env, platform = process.platform, homedir = os.homedir(), fsImpl = fs, run = execFile } = {}) {
  const appImage = env.APPIMAGE;
  if (platform !== 'linux' || !packaged || !appImage) return false;
  const dataHome = env.XDG_DATA_HOME || path.join(homedir, '.local', 'share');
  try {
    const n = names(identity);
    const icon = path.join(dataHome, n.icon);
    if (iconFrom && !fsImpl.existsSync(icon) && fsImpl.existsSync(iconFrom)) {
      fsImpl.mkdirSync(path.dirname(icon), { recursive: true });
      fsImpl.copyFileSync(iconFrom, icon);
    }
    const file = path.join(dataHome, 'applications', n.entry);
    const body = entry(appImage, identity);
    const now = fsImpl.existsSync(file) ? fsImpl.readFileSync(file, 'utf8') : null;
    if (now !== body) {
      fsImpl.mkdirSync(path.dirname(file), { recursive: true });
      fsImpl.writeFileSync(file, body);
    }
    // Which entry answers the app's links. No xdg-utils: the callback swallows the ENOENT.
    run('xdg-mime', ['default', n.entry, n.schemeType], () => {});
    return true;
  } catch {
    return false;
  }
}

module.exports = { register, entry, quoteExec, ENTRY, SCHEME_TYPE };
