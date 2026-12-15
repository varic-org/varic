#!/usr/bin/env node
// stamp-desktop-version.mjs <x.y.z|x.y.z-uat.N> — sets apps/desktop/package.json's version for
// one build, in a CI checkout (desktop-release.yml), never committed. A uat build is the commit's
// x.y.z plus its build number, so the build may only add `-uat.N` to what the commit says.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const pkgPath = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'apps', 'desktop', 'package.json');
const want = process.argv[2] || '';
const m = /^(\d+\.\d+\.\d+)(-uat\.\d+)?$/.exec(want);
if (!m) {
  console.error(`stamp-desktop-version: '${want}' is not x.y.z or x.y.z-uat.N`);
  process.exit(2);
}
const text = fs.readFileSync(pkgPath, 'utf8');
const pkg = JSON.parse(text);
if (pkg.version !== m[1]) {
  console.error(`stamp-desktop-version: package.json says ${pkg.version}; ${want} is not a build of it`);
  process.exit(1);
}
if (want !== pkg.version) {
  fs.writeFileSync(pkgPath, text.replace(`"version": "${pkg.version}"`, `"version": "${want}"`));
}
console.log(`apps/desktop/package.json: ${want}`);
