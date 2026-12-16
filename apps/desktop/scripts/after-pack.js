// electron-builder afterPack hook: remove the build-time baked config from the
// SOURCE tree once it's been packed into the app. before-pack.js writes
// lib/build-config.generated.js (the lane and the shared voice token) so it lands in the asar;
// by afterPack the app files are already copied, so the source copy is disposable.
// Leaving it behind is a footgun: a later dev run on this machine would require() it and
// carry the baked token. It's gitignored, but deleting it keeps dev clean regardless.
const fs = require('fs');
const path = require('path');
const { presignMac } = require('./presign-mac');

exports.default = async function afterPack(context) {
  const f = path.join(__dirname, '..', 'lib', 'build-config.generated.js');
  try { fs.rmSync(f, { force: true }); } catch { /* already gone */ }
  await presignMac(context);
};
