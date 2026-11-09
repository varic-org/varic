// electron-builder afterAllArtifactBuild hook: re-compress every macOS .dmg to ULMO (LZMA).
// electron-builder (24 and 26) rejects `ULMO` in `dmg.format`, so the build writes its default
// and this converts it after: measured 637 MB -> 465 MB on the arm64 app. ULMO opens on
// macOS 10.15+, below anything the app runs on.
//
// The `.blockmap` electron-builder wrote beside each .dmg describes the bytes just replaced,
// so it goes: nothing here consumes it (the release hashes and signs the .dmg itself,
// infra/scripts/release.sh; installs attach it with hdiutil). A failed convert or verify
// throws, which fails the build — a release never ships the uncompressed image silently.
const { execFileSync } = require('child_process');
const fs = require('fs');

function hdiutil(args) {
  execFileSync('hdiutil', args, { stdio: 'inherit' });
}

function compressDmgs(artifactPaths, platform = process.platform, run = hdiutil) {
  if (platform !== 'darwin') return;
  for (const dmg of artifactPaths.filter((p) => p.endsWith('.dmg'))) {
    const tmp = `${dmg}.ulmo.dmg`;
    fs.rmSync(tmp, { force: true });
    try {
      run(['convert', dmg, '-format', 'ULMO', '-o', tmp, '-quiet']);
      run(['verify', tmp, '-quiet']);
      fs.renameSync(tmp, dmg);
    } finally {
      fs.rmSync(tmp, { force: true });
    }
    fs.rmSync(`${dmg}.blockmap`, { force: true });
    const i = artifactPaths.indexOf(`${dmg}.blockmap`);
    if (i !== -1) artifactPaths.splice(i, 1);
  }
}

exports.compressDmgs = compressDmgs;

// The hook's return value is the list of ADDITIONAL files to publish: none, the .dmg keeps
// its path.
exports.default = async function afterAllArtifactBuild(result) {
  compressDmgs(result.artifactPaths);
  return [];
};
