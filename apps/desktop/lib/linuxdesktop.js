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

const ENTRY = 'varic.desktop';
const SCHEME_TYPE = 'x-scheme-handler/varic';
const ICON = path.join('icons', 'hicolor', '256x256', 'apps', 'varic.png');

// An Exec argument, quoted as the Desktop Entry Specification asks: inside double quotes,
// with `"`, `` ` ``, `$` and `\` escaped — and `%` doubled, which is otherwise a field code.
function quoteExec(file) {
  return `"${file.replace(/(["`$\\])/g, '\\$1').replace(/%/g, '%%')}"`;
}

function entry(appImage) {
  return [
    '[Desktop Entry]',
    'Type=Application',
    'Name=varic',
    `Exec=${quoteExec(appImage)} %U`,
    'Icon=varic',
    'Terminal=false',
    'Categories=Development;',
    `MimeType=${SCHEME_TYPE};`,
    'StartupWMClass=varic',
    '',
  ].join('\n');
}

// true when the entry is in place. Never throws: a home that cannot be written to costs the
// link and the launcher icon, never the app.
function register({ packaged, iconFrom, env = process.env, platform = process.platform, homedir = os.homedir(), fsImpl = fs, run = execFile } = {}) {
  const appImage = env.APPIMAGE;
  if (platform !== 'linux' || !packaged || !appImage) return false;
  const dataHome = env.XDG_DATA_HOME || path.join(homedir, '.local', 'share');
  try {
    const icon = path.join(dataHome, ICON);
    if (iconFrom && !fsImpl.existsSync(icon) && fsImpl.existsSync(iconFrom)) {
      fsImpl.mkdirSync(path.dirname(icon), { recursive: true });
      fsImpl.copyFileSync(iconFrom, icon);
    }
    const file = path.join(dataHome, 'applications', ENTRY);
    const body = entry(appImage);
    const now = fsImpl.existsSync(file) ? fsImpl.readFileSync(file, 'utf8') : null;
    if (now !== body) {
      fsImpl.mkdirSync(path.dirname(file), { recursive: true });
      fsImpl.writeFileSync(file, body);
    }
    // Which entry answers a varic:// link. No xdg-utils: the callback swallows the ENOENT.
    run('xdg-mime', ['default', ENTRY, SCHEME_TYPE], () => {});
    return true;
  } catch {
    return false;
  }
}

module.exports = { register, entry, quoteExec, ENTRY, SCHEME_TYPE };
