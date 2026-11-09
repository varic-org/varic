#!/usr/bin/env node
// The app's `Resources/` folder, assembled from package.json's `build.extraResources` — the
// SAME list electron-builder packs — without building, signing or even installing Electron.
//
//   node apps/desktop/scripts/assemble_resources.js --out <dir>
//       [--skip <to>[,<to>…]]      leave an entry out (e.g. claude-cli/bin, pw-browsers)
//       [--source <to>=<dir>]      take an entry from somewhere else (a py-runtime built elsewhere)
//
// What it is for: answering "does the packaged app have everything it imports?" in seconds,
// from the config and nothing else. `scripts/smoke_backend.js` runs the real adapter against
// the result (SMOKE_RESOURCES=<dir>), and test/backend_packaged.test.js holds the list to what
// the backend needs and to what must never ship (tests, `.env`).
//
// The filter is electron-builder's rule for these patterns: a file is packed when a plain
// pattern matches it and no `!` pattern does, dotfiles included.
const fs = require('fs');
const path = require('path');

const DESKTOP = path.resolve(__dirname, '..');

// minimatch's subset that the config uses: `**`, `*`, `?`, `[…]` / `[!…]`.
function globToRegExp(glob) {
  let out = '';
  for (let i = 0; i < glob.length; i++) {
    const c = glob[i];
    if (glob.startsWith('**/', i)) { out += '(?:.*/)?'; i += 2; }
    else if (glob.startsWith('**', i)) { out += '.*'; i += 1; }
    else if (c === '*') out += '[^/]*';
    else if (c === '?') out += '[^/]';
    else if (c === '[') {
      const end = glob.indexOf(']', i);
      out += `[${glob.slice(i + 1, end).replace(/^!/, '^')}]`;
      i = end;
    } else out += c.replace(/[.+^${}()|\\]/g, '\\$&');
  }
  return new RegExp(`^${out}$`);
}

// (path relative to the entry's `from`, `/`-separated) -> packed or not.
function matcher(filter = ['**/*']) {
  const yes = filter.filter((p) => !p.startsWith('!')).map(globToRegExp);
  const no = filter.filter((p) => p.startsWith('!')).map((p) => globToRegExp(p.slice(1)));
  return (rel) => yes.some((re) => re.test(rel)) && !no.some((re) => re.test(rel));
}

function entries({ pkg = require('../package.json'), skip = [], sources = {} } = {}) {
  return pkg.build.extraResources
    .filter((e) => !skip.includes(e.to))
    .map((e) => ({ to: e.to, from: sources[e.to] || path.resolve(DESKTOP, e.from), packs: matcher(e.filter) }));
}

function* walk(dir, rel = '') {
  for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
    const next = rel ? `${rel}/${item.name}` : item.name;
    if (item.isDirectory()) yield* walk(path.join(dir, item.name), next);
    else yield next;
  }
}

// Every file the config packs from one entry, relative to its `from` ('' when `from` is a file).
function packed(entry) {
  if (fs.statSync(entry.from).isFile()) return [''];
  return [...walk(entry.from)].filter(entry.packs);
}

function assemble(out, opts) {
  const report = [];
  for (const entry of entries(opts)) {
    if (!fs.existsSync(entry.from)) throw new Error(`assemble: ${entry.to} has no source at ${entry.from} (build it, --source it or --skip it).`);
    let bytes = 0;
    const files = packed(entry);
    for (const rel of files) {
      const src = path.join(entry.from, rel);
      const dst = path.join(out, entry.to, rel);
      fs.mkdirSync(path.dirname(dst), { recursive: true });
      const stat = fs.lstatSync(src);
      if (stat.isSymbolicLink()) fs.symlinkSync(fs.readlinkSync(src), dst);
      else { fs.copyFileSync(src, dst); bytes += stat.size; }
    }
    report.push({ to: entry.to, files: files.length, bytes });
  }
  return report;
}

module.exports = { globToRegExp, matcher, entries, packed, assemble };

if (require.main === module) {
  const arg = (name) => { const i = process.argv.indexOf(name); return i > 0 ? process.argv[i + 1] : ''; };
  const out = arg('--out');
  if (!out) { console.error('usage: assemble_resources.js --out <dir> [--skip a,b] [--source to=dir]'); process.exit(2); }
  if (fs.existsSync(out) && fs.readdirSync(out).length) { console.error(`assemble: ${out} is not empty.`); process.exit(2); }
  const sources = Object.fromEntries(process.argv.flatMap((a, i) => (a === '--source' ? [process.argv[i + 1].split('=')] : [])).map(([to, dir]) => [to, path.resolve(dir)]));
  const report = assemble(path.resolve(out), { skip: arg('--skip').split(',').filter(Boolean), sources });
  for (const r of report) console.log(`${(r.bytes / 1048576).toFixed(1).padStart(8)} MB ${String(r.files).padStart(6)} files  ${r.to}`);
  console.log(`${(report.reduce((n, r) => n + r.bytes, 0) / 1048576).toFixed(1).padStart(8)} MB total`);
}
