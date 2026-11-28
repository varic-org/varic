// Load a TS module for a node test WITH its imports: esbuild bundles it to one ESM file. For a
// leaf that imports the provider registry (`src/providers/registry.ts`), whose data is generated.
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { build } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'ts-bundle-'))
let n = 0

/** `rel`: a path from apps/frontend/test-support (`../src/…`). */
export async function loadTs(rel) {
  const file = join(out, `m${n++}.mjs`)
  await build({ entryPoints: [join(here, rel)], bundle: true, format: 'esm', platform: 'node', outfile: file,
    logLevel: 'silent', packages: 'external' })
  return import(pathToFileURL(file).href)
}

/** Bundle `src` (an absolute path) to `outfile`, for a test that imports it by that path. */
export function bundleTo(src, outfile) {
  createRequire(import.meta.url)('esbuild').buildSync({ entryPoints: [src], bundle: true, format: 'esm', platform: 'node', outfile,
    logLevel: 'silent', packages: 'external' })
  return outfile
}
