// Installing a downloaded, verified shell update (lib/shell-update.js staged it) when the user
// presses Update. Electron-free: `openPath`, `spawn` and `quit` arrive injected.
//
// What one press does depends on the platform:
//   windows  the NSIS one-click installer, silently (`/S`), relaunching the app when it is done
//            (`--force-run`); the app quits so its files can be replaced.
//   linux    an AppImage replaces its own file (APPIMAGE names it) and starts the new one. A
//            .deb install has no APPIMAGE and is never touched: the download page.
//   macos    the signed app in the verified .dmg replaces this one in place and reopens
//            (lib/mac-install.js, injected as `inPlace`). When it cannot (run from the disk
//            image, a folder it cannot write, another bundle id), the .dmg opens for the user to
//            drag Varic to Applications, `explain` tells them so, and the app quits so the copy is
//            not refused.
// Anything that cannot install returns { ok: false, reason } and the caller opens the download
// page instead: a press on Update always does something.
const fs = require('fs');
const path = require('path');

function installStaged({ staged, platform, env = process.env, spawn, openPath, relaunch, quit, inPlace, explain, log = () => {}, fsImpl = fs }) {
  if (!staged || !staged.dmgPath) return { ok: false, reason: 'nothing downloaded yet' };
  const file = staged.dmgPath;
  try {
    if (platform === 'windows-x64') {
      const child = spawn(file, ['/S', '--updated', '--force-run'], { detached: true, stdio: 'ignore' });
      child.unref();
      quit();
      return { ok: true, how: 'installer' };
    }
    if (platform === 'linux-x64' || platform === 'linux-arm64') {
      const target = env.APPIMAGE;
      if (!target) return { ok: false, reason: 'not an AppImage install' };
      // Next to the target, then a rename: the running AppImage is never half-written.
      const tmp = path.join(path.dirname(target), `.${path.basename(target)}.update`);
      fsImpl.copyFileSync(file, tmp);
      fsImpl.chmodSync(tmp, 0o755);
      fsImpl.renameSync(tmp, target);
      // Started AFTER this one exits (app.relaunch): a second instance started now would meet
      // the single-instance lock and quit itself.
      relaunch(target);
      quit();
      return { ok: true, how: 'appimage' };
    }
    if (platform === 'macos-arm64' || platform === 'macos-x64') {
      return (async () => {
        if (inPlace) {
          const r = await Promise.resolve().then(() => inPlace(file)).catch((e) => ({ ok: false, reason: e && e.message }));
          if (r.ok) return r;
          log(`shell-update: in-place install not possible (${r.reason}), opening the disk image`);
        }
        // openPath answers '' on success, else the error text.
        const err = await openPath(file);
        if (err) return { ok: false, reason: `could not open the disk image: ${err}` };
        // The app is about to vanish with a Finder window behind it: say what finishes the update.
        if (explain) await Promise.resolve().then(explain).catch(() => {});
        quit();
        return { ok: true, how: 'dmg' };
      })().catch((e) => ({ ok: false, reason: e && e.message ? e.message : 'install failed' }));
    }
    return { ok: false, reason: `no installer for ${platform}` };
  } catch (e) {
    return { ok: false, reason: e && e.message ? e.message : 'install failed' };
  }
}

module.exports = { installStaged };
